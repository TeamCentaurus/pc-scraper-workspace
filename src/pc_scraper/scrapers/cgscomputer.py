import logging
from typing import List, Dict, Optional
from urllib.parse import urljoin

# Importar Playwright y su error específico de Timeout
from bs4 import BeautifulSoup

from pc_scraper.parsers.stock import parsear_stock
from playwright.async_api import async_playwright, Page, TimeoutError as PlaywrightTimeoutError

# Configurar logging (Reemplaza a los print tradicionales por estándar PEP 8)
logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')


class CGSComputerScraper:
    """
    Clase encargada de raspar (scrape) el catálogo de productos de CGS Computer.
    Implementa paginación automática y extracción de detalles básicos.
    """

    def __init__(self, base_domain: str = "https://cgs-computer.pe/categorias/"):
        self.base_domain = base_domain
        self.al_descargar = lambda contenido, extension: None  # copia de salud (R3)

    def extract_products_from_html(self, html: str, current_page_num: int = 1) -> List[Dict[str, str]]:
        """
        Extrae la información de todas las tarjetas de producto de un HTML de listado
        (sin red; lo usan los tests).
        """
        soup = BeautifulSoup(html, "html.parser")
        productos = []

        for tarjeta in soup.select("div.product-inner"):
            nombre_el = tarjeta.select_one("div.product-name a")
            precio_el = tarjeta.select_one("div.product-price.text-center")
            imagen_el = tarjeta.select_one("img")
            produc_el = tarjeta.select_one("div.product-links a")
            stock_el = tarjeta.select_one("div.product-card")  # `Stock: 2 Und` (spec stock R1)

            nombre = nombre_el.get_text() if nombre_el else "Sin nombre"
            precio = precio_el.get_text() if precio_el else "Sin precio"
            data_id_product = produc_el.get("data-id-product") if produc_el else None
            data_id_product = str(data_id_product) if data_id_product else "Sin ID"

            href = nombre_el.get("href") if nombre_el else None
            url_producto = urljoin(self.base_domain, str(href)) if href else "Sin link"
            src_img = imagen_el.get("src") if imagen_el else None
            url_img_completa = urljoin(self.base_domain, str(src_img)) if src_img else "Sin imagen"

            # Validación de integridad de la tarjeta
            if (nombre == "Sin nombre" and url_producto == "Sin link") or data_id_product == "Sin ID":
                continue

            productos.append({
                "pagina": current_page_num,
                "nombre": nombre.strip(),
                "precio": precio.strip(),
                "link": url_producto,
                "imagen": url_img_completa,
                "id_producto": data_id_product,
                "stock": parsear_stock(stock_el.get_text(" ", strip=True)) if stock_el else None,
            })
        return productos

    async def _get_next_page_url(self, page: Page) -> Optional[str]:
        """
        Método privado para localizar el botón de paginación y retornar la siguiente URL.
        """
        boton_siguiente = page.locator("li.next a").first
        
        if await boton_siguiente.count() > 0 and await boton_siguiente.is_visible():
            siguiente_href = await boton_siguiente.get_attribute("href")
            if siguiente_href and "javascript:void" not in siguiente_href:
                return urljoin(self.base_domain, siguiente_href)
                
        return None

    async def scrape_category(self, category: dict) -> List[Dict[str, str]]:
        """
        Método principal que inicia el navegador, gestiona el bucle de páginas
        y devuelve la lista completa de productos estructurados.
        """
        todos_los_productos = []
        urls_visitadas = set()
        url_actual = category.get('url', 'Sin URL')
        num_pagina = 1

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)  # Fargate no tiene pantalla (spec despliegue-beta R6)
            context = await browser.new_context()
            page = await context.new_page()

            while url_actual:
                # 1. Prevenir loops infinitos
                if url_actual in urls_visitadas:
                    logging.warning("URL duplicada detectada. Deteniendo bucle de seguridad.")
                    break
                    
                urls_visitadas.add(url_actual)
                logging.info(f"=== Procesando Página {num_pagina} ===")
                logging.info(f"URL: {url_actual}")

                # 2. Navegar
                await page.goto(url_actual, wait_until="domcontentloaded")

                # 3. Validar existencia de productos
                try:
                    await page.locator("div.product-inner").first.wait_for(state="visible", timeout=5000)
                except PlaywrightTimeoutError:
                    logging.info("No se detectaron tarjetas de productos. Finalizando recorrido.")
                    self.al_descargar(await page.content(), "html")
                    break

                # 4. Extraer datos y acumularlos
                html = await page.content()
                self.al_descargar(html, "html")
                productos_de_pagina = self.extract_products_from_html(html, num_pagina)
                todos_los_productos.extend(productos_de_pagina)
                logging.info(f"Productos extraídos en la página {num_pagina}: {len(productos_de_pagina)}")

                # 5. Calcular la siguiente iteración
                url_actual = await self._get_next_page_url(page)
                if url_actual:
                    num_pagina += 1
                    await page.wait_for_timeout(1000)  # Pausa de cortesía para el servidor
                else:
                    logging.info("No hay más páginas disponibles. ¡Scraping finalizado!")

            await context.close()
            await browser.close()

        logging.info(f"Total final de productos recolectados: {len(todos_los_productos)}")
        return todos_los_productos
