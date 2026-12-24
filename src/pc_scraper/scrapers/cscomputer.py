import logging
import requests
from typing import Iterator, Dict, Optional
from bs4 import BeautifulSoup, Tag

from pc_scraper.diagnostico import de_respuesta, diagnosticar
from pc_scraper.parsers.stock import parsear_stock

# Configuración estándar de logging (PEP 8 recomienda evitar print)
logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')

class ComputerShopperScraper:
    """
    Clase encargada de extraer datos del catálogo de Computer Shopper Perú.
    Implementa manejo persistente de sesiones HTTP y extracción segura.
    """
    
    HEADERS = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
        'Accept-Language': 'es-ES,es;q=0.8'
    }

    def __init__(self, base_domain: str = "https://computershopperu.com"):
        self.base_domain = base_domain
        self.session = requests.Session()
        self.session.headers.update(self.HEADERS)
        self.al_descargar = lambda contenido, extension: None  # copia de salud (R3)
        self.al_fallar = lambda contenido, extension, info: None  # página con error o sin productos (SC-045)
        self._ultima = None  # última respuesta leída, para diagnosticar una página sin productos

    def _fetch_page(self, url: str) -> Optional[BeautifulSoup]:
        """Realiza la petición HTTP y devuelve un objeto BeautifulSoup."""
        self._ultima = response = None
        try:
            response = self.session.get(url, timeout=15)
            response.encoding = 'utf-8'
            response.raise_for_status()  # Verifica si hay errores 404, 500, etc.
            self._ultima = response
            self.al_descargar(response.text, "html")
            return BeautifulSoup(response.text, 'html.parser')
        except requests.RequestException as e:
            logging.error(f"Error de red al intentar acceder a {url}: {type(e).__name__}")  # sin la URL final
            if response is None:  # no llegó respuesta (timeout, conexión)
                self.al_fallar(None, "html", diagnosticar("002", url, type(e).__name__))
            else:  # el cuerpo del error (p. ej. un 403) también se guarda
                self.al_fallar(response.text, "html", de_respuesta("002", url, "error_http", response))
            return None

    @staticmethod
    def _safe_get_text(element: Tag, selector: str, default: str = "Sin dato") -> str:
        """Extrae texto de manera segura, evitando errores si el elemento no existe."""
        node = element.select_one(selector)
        return node.get_text(strip=True) if node else default

    @staticmethod
    def _safe_get_attr(element: Tag, selector: str, attr: str, default: str = "Sin dato") -> str:
        """Extrae un atributo (como href o src) de manera segura."""
        node = element.select_one(selector)
        return node.get(attr) if node else default # type: ignore

    def _extract_products(self, soup: BeautifulSoup, page_num: int) -> Iterator[Dict[str, str]]:
        """Procesa el HTML y usa 'yield' para devolver los productos uno por uno."""
        articles = soup.find_all('article', class_='product-miniature js-product-miniature')
        
        for article in articles:
            data_id_product = article.get('data-id-product')
            block = article.find('div', class_ = "product-container product-style")
            # Uso de selectores CSS directos para mayor limpieza y velocidad
            link = self._safe_get_attr(block, "div.product-thumbnail a", "href") # type: ignore
            image = self._safe_get_attr(block, "div.product-thumbnail img", "src") # type: ignore
            name = self._safe_get_text(block, "h5.product-name") # type: ignore
            
            # El precio se encuentra en un span específico
            price = self._safe_get_text(block, "div.product-price-and-shipping span.price.product-price") # type: ignore
            
            # Limpieza del texto de la marca
            # Marca y stock comparten la clase `stock-mini`: se distinguen por el prefijo del texto (stock R5).
            marca, stock = "Sin marca", None
            for span in block.select("span.stock-mini"):  # type: ignore
                texto = span.get_text(" ", strip=True)
                if texto.startswith("Marca:"):
                    marca = texto.replace("Marca:", "", 1).strip() or "Sin marca"
                elif texto.startswith("Stock:") or stock is None:
                    stock = parsear_stock(texto)

            yield {
                'pagina': page_num, # type: ignore
                'nombre': name,
                'precio': price,
                'link': link,
                'imagen': image,
                'marca': marca,
                'id_producto': data_id_product,
                'stock': stock,
            }

    def scrape_category(self, category: dict) -> Iterator[Dict[str, str]]:
        """
        Método principal. Utiliza un bucle 'while' moderno para la paginación.
        Se detiene automáticamente cuando no encuentra productos.
        """
        url_categoria = category.get('url', 'Sin URL')

        page = 1
        while True:
            # Construcción de la URL dinámica
            url = f"{url_categoria}" if page == 1 else f"{url_categoria}?page={page}"
            logging.info(f"Procesando página {page} -> {url}")
            
            soup = self._fetch_page(url)
            if not soup:
                break  # Si la página falla, rompemos el bucle
                
            # Extraemos los productos de la página actual
            # List() fuerza al generador a evaluar si hay elementos reales
            productos_en_pagina = list(self._extract_products(soup, page))
            
            if not productos_en_pagina:
                # Después de la página 1 es el fin normal de la paginación: solo se anota en el log.
                if page == 1:
                    info = de_respuesta("002", url, "sin_productos", self._ultima)
                    self.al_fallar(getattr(self._ultima, "text", None), "html", info)
                else:
                    de_respuesta("002", url, "fin_de_paginacion", self._ultima, nivel=logging.INFO)
                logging.info(f"No se encontraron más productos en la página {page}. Fin de la categoría.")
                break  # Condición de salida: ya no hay contenedores de producto
                
            # Devolvemos los productos recolectados
            for producto in productos_en_pagina:
                yield producto
                
            page += 1


