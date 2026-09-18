import asyncio
import logging
from typing import List, Dict, Optional, Any
from urllib.parse import urljoin, urlparse, parse_qs, urlencode, urlunparse
from playwright.async_api import async_playwright, ElementHandle, Page

# Configuración básica de logging (puedes ajustarla según tu proyecto)
logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')

class ImpactoScraper:
    """Scraper para la tienda Impacto utilizando Playwright."""

    def __init__(self) -> None:
        self.base_url = "https://www.impacto.com.pe"
        self.user_agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        self.selector_tarjetas = "a.block.h-full"

    @staticmethod
    async def _get_text_safe(element: ElementHandle, selector: str, default: str = "Sin dato") -> str:
        """Extrae texto de un sub-elemento de forma segura."""
        try:
            sub_el = await element.query_selector(selector)
            if sub_el:
                text = await sub_el.text_content()
                return text.strip() if text else default
        except Exception as e:
            logging.debug(f"Error extrayendo {selector}: {e}")
        return default

    def _build_page_url(self, base_category_url: str, page_num: int) -> str:
        """Construye la URL de paginación de forma segura parseando los parámetros."""
        if page_num == 1:
            return base_category_url
            
        parsed_url = urlparse(base_category_url)
        query_params = parse_qs(parsed_url.query)
        
        # Actualizamos o añadimos el parámetro 'page'
        query_params['page'] = [str(page_num)]
        
        # Reconstruimos la URL de manera segura
        new_query = urlencode(query_params, doseq=True)
        return urlunparse(parsed_url._replace(query=new_query))

    async def _extract_product_data(self, tarjeta: ElementHandle) -> Dict[str, Any]:
        """Encapsula la lógica de extracción de una sola tarjeta de producto."""
        href = await tarjeta.get_attribute("href")
        link = urljoin(self.base_url, href) if href else "Sin link"

        marca = await self._get_text_safe(tarjeta, "span.uppercase")

        id_producto_raw = await self._get_text_safe(tarjeta, "span:has-text('CÓD:')")
        id_producto = "Sin código" if id_producto_raw == "Sin dato" else id_producto_raw.replace("CÓD:", "").strip()

        nombre = await self._get_text_safe(tarjeta, "h3")

        precio_raw = await self._get_text_safe(tarjeta, "span.text-2xl")
        precio = precio_raw.replace("\n", "").strip() if precio_raw != "Sin dato" else "Sin precio"

        img_el = await tarjeta.query_selector("img")
        imagen_src = await img_el.get_attribute("src") if img_el else "Sin imagen"
        imagen = urljoin(self.base_url, imagen_src) if imagen_src != "Sin imagen" else imagen_src

        return {
            'nombre': nombre,
            'marca': marca,
            'id_producto': id_producto,
            'precio': precio,
            'link': link,
            'imagen': imagen
        }

    async def scrape_category(self, category_url: str) -> List[Dict[str, Any]]:
        """Recorre todas las páginas de una categoría y extrae los productos."""
        productos_extraidos: List[Dict[str, Any]] = []
        
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(user_agent=self.user_agent)
            page = await context.new_page()

            num_page = 1
            while True:
                url_actual = self._build_page_url(category_url, num_page)
                logging.info(f"Navegando a: {url_actual}")
                
                await page.goto(url_actual, wait_until="networkidle")

                try:
                    await page.wait_for_selector(self.selector_tarjetas, timeout=10000)
                except Exception:
                    logging.info(f"No se encontraron más productos en la página {num_page}. Fin de paginación.")
                    break  # Rompe el bucle, pero conserva los datos recopilados

                tarjetas = await page.query_selector_all(self.selector_tarjetas)
                logging.info(f"Página {num_page}: {len(tarjetas)} productos detectados.")

                if not tarjetas:
                    break

                for tarjeta in tarjetas:
                    producto = await self._extract_product_data(tarjeta)
                    productos_extraidos.append(producto)

                num_page += 1

            await browser.close()

        return productos_extraidos
