import logging
from typing import List, Dict, Optional
from urllib.parse import urljoin

# Importar Playwright y su error específico de Timeout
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

    async def _extract_products_from_page(self, page: Page, current_page_num: int) -> List[Dict[str, str]]:
        """
        Método privado para extraer la información de todas las tarjetas de producto en la página actual.
        """
        productos = []
        tarjetas = page.locator("div.product-inner")
        total_productos = await tarjetas.count()

        for i in range(total_productos):
            tarjeta = tarjetas.nth(i)
            
            # Selectores
            nombre_el = tarjeta.locator("div.product-name a").first
            precio_el = tarjeta.locator("div.product-price.text-center").first
            imagen_el = tarjeta.locator("img").first
            produc_el = tarjeta.locator("div.product-links a").first
            
            # Extracción segura de texto
            nombre = await nombre_el.text_content() if await nombre_el.count() > 0 else "Sin nombre"
            precio = await precio_el.text_content() if await precio_el.count() > 0 else "Sin precio"
            data_id_product = await produc_el.get_attribute("data-id-product") if await produc_el.count() > 0 else "Sin ID"

            # Extracción segura de atributos
            href = await nombre_el.get_attribute("href") if await nombre_el.count() > 0 else None
            url_producto = urljoin(self.base_domain, href) if href else "Sin link"

            src_img = await imagen_el.get_attribute("src") if await imagen_el.count() > 0 else None
            url_img_completa = urljoin(self.base_domain, src_img) if src_img else "Sin imagen"

            # Validación de integridad de la tarjeta
            if (nombre == "Sin nombre" and url_producto == "Sin link") or data_id_product == "Sin ID":
                continue

            productos.append({
                "pagina": current_page_num,
                "nombre": nombre.strip(), # type: ignore
                "precio": precio.strip(), # type: ignore
                "link": url_producto,
                "imagen": url_img_completa,
                "id_producto": data_id_product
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
            browser = await p.chromium.launch(headless=False)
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
                    break

                # 4. Extraer datos y acumularlos
                productos_de_pagina = await self._extract_products_from_page(page, num_pagina)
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
