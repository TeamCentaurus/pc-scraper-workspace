import logging
import requests
import re
import time
from typing import Callable, Iterator, Dict, Optional
from urllib.parse import urljoin
from bs4 import BeautifulSoup, Tag

from pc_scraper.diagnostico import de_respuesta, diagnosticar
from pc_scraper.parsers.stock import parsear_stock

# Configuración estándar de logging
logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')

PAUSA_SEGUNDOS = 2.0  # cortesía entre peticiones, como Impacto y CompuVision

class MemoryKingsScraper:
    """
    Clase encargada de extraer datos del catálogo de Memory Kings.
    Implementa manejo persistente de sesiones HTTP y extracción segura con validación de tipos.
    """
    
    HEADERS = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
        'Accept-Language': 'es-ES,es;q=0.8'
    }

    def __init__(self, base_domain: str = "https://www.memorykings.pe", dormir: Callable[[float], None] = time.sleep):
        self.base_domain = base_domain
        self._dormir = dormir
        self._peticiones = 0
        self.session = requests.Session()
        self.session.headers.update(self.HEADERS)
        self.al_descargar = lambda contenido, extension: None  # copia de salud (R3)
        self.al_fallar = lambda contenido, extension, info: None  # página con error o sin productos (SC-045)
        self._ultima = None  # última respuesta leída, para diagnosticar una página sin productos

    def _fetch_page(self, url: str) -> Optional[BeautifulSoup]:
        """Realiza la petición HTTP y devuelve un objeto BeautifulSoup."""
        self._ultima = response = None
        if self._peticiones:
            self._dormir(PAUSA_SEGUNDOS)
        self._peticiones += 1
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
                self.al_fallar(None, "html", diagnosticar("003", url, type(e).__name__))
            else:  # el cuerpo del error (p. ej. un 403) también se guarda
                self.al_fallar(response.text, "html", de_respuesta("003", url, "error_http", response))
            return None

    @staticmethod
    def _safe_get_text(element: Tag, selector: str, default: str = "Sin dato") -> str:
        """Extrae texto de manera segura usando selectores CSS (PEP 8 type safe)."""
        node = element.select_one(selector)
        return node.get_text(strip=True) if node else default

    @staticmethod
    def _safe_get_attr(element: Tag, selector: str, attr: str, default: str = "Sin dato") -> str:
        """Extrae un atributo de manera segura (ej: href o src)."""
        node = element.select_one(selector)
        return node.get(attr) if node and node.has_attr(attr) else default # type: ignore

    def _extract_subcategories(self, soup: BeautifulSoup, category_name: str) -> Iterator[Dict[str, str]]:
        """Extrae las subcategorías de la página principal de manera segura."""
        container = soup.find('ul', class_='products flex grid-1-4 grid-1-3-m grid-1-2-s grid-1-1-xs pt-2')
        
        # Validación de tipo: asegura que encontramos la lista antes de hacer find_all
        if not isinstance(container, Tag):
            logging.warning("No se encontró el contenedor de subcategorías.")
            return

        for subcategory in container.find_all('li'):
            link_tag = subcategory.find('a')
            title_tag = subcategory.find('h4', class_='text-center')
            
            if not isinstance(link_tag, Tag) or not isinstance(title_tag, Tag):
                continue
                
            href = link_tag.get('href')
            if not href:
                continue
                
            url = urljoin(self.base_domain, str(href))
            title = title_tag.get_text(strip=True)
            
            # Condición basada en el primer término de la categoría
            primer_termino = category_name.split()[0].lower() if category_name else ""
            if primer_termino in title.lower() and not title.lower().startswith("vario"):
                yield {
                    'name': category_name,
                    'link': url
                }

    def _extract_products(self, soup: BeautifulSoup) -> Iterator[Dict[str, str]]:
        """Extrae los productos individualmente validando posibles elementos inexistentes (None)."""
        container = soup.find('ul', class_='products flex grid-1-4 grid-1-2-m grid-1-1-s pt-2')
        
        if not isinstance(container, Tag):
            return
            
        products = container.find_all('div', recursive=True)
        
        for product in products:
            href_relative = self._safe_get_attr(product, 'a', 'href')
            link = urljoin(self.base_domain, href_relative) if href_relative != "Sin dato" else "Sin link"
            
            name = self._safe_get_text(product, 'div.title')
            price = self._safe_get_text(product, 'div.price')
            code = self._safe_get_text(product, 'div.code')
            if code == "Sin dato" or link == "Sin link" or name == "Sin dato":
                continue  # Saltar productos sin código válido
            
            # Manejo seguro de Expresiones Regulares
            product_id = "Sin ID"
            if code != "Sin dato":
                match = re.search(r'(\d+)', code)
                if match:
                    product_id = match.group(1)
                    
            image = self._safe_get_attr(product, 'img', 'src')
            if image != "Sin dato":
                image = urljoin(self.base_domain, image)

            stock_el = product.select_one('div.stock')  # `Stock: 2`, `Stock: > 10` (spec stock R1)
            yield {
                'stock': parsear_stock(stock_el.get_text(" ", strip=True)) if stock_el else None,
                'nombre': name,
                'precio': price,
                'link': link,
                'imagen': image,
                'id_producto': product_id,
            }

    def scrape_listing(self, url: str) -> Iterator[Dict[str, str]]:
        """Productos de UNA página de listado (`/listados/<n>/<slug>`), como las lista `de_urls.json`.

        Las `/subcategorias/` son índices que solo enlazan a listados: no traen productos (SC-047).
        Una sola página: ❓ si los listados paginan (SC-013).
        """
        soup = self._fetch_page(url)
        if not soup:
            return
        productos = list(self._extract_products(soup))
        if not productos:
            info = de_respuesta("003", url, "sin_productos", self._ultima)
            self.al_fallar(getattr(self._ultima, "text", None), "html", info)
        yield from productos

    def scrape_category(self, category: dict) -> Iterator[Dict[str, str]]:
        """
        Método principal corregido. 
        En lugar de un loop infinito o __next__ inseguro, iteramos directamente
        sobre las subcategorías encontradas.
        """
        url_principal = category.get('url')
        name_category = category.get('name', 'Sin nombre')
        
        if not url_principal:
            logging.error("No se proporcionó una URL para la categoría.")
            return

        logging.info(f"Visitando página principal de la categoría: {name_category}")
        soup_principal = self._fetch_page(url_principal)
        
        if not soup_principal:
            return

        # 1. Obtener todas las subcategorías disponibles
        subcategorias = list(self._extract_subcategories(soup_principal, name_category))
        
        if not subcategorias:
            logging.info(f"No se detectaron subcategorías válidas para {name_category}.")
            return

        # 2. Iterar sobre cada subcategoría extraída de forma segura
        for subcat in subcategorias:
            sub_url = subcat['link']
            
            logging.info(f"Procesando subcategoría -> {sub_url}")
            soup_sub = self._fetch_page(sub_url)
            
            if not soup_sub:
                continue
                
            # 3. Extraer y devolver los productos de esa subcategoría
            productos = list(self._extract_products(soup_sub))
            
            if not productos:
                logging.info(f"No se encontraron productos en la subcategoría: {sub_url}")
                continue
                
            for producto in productos:
                yield producto



