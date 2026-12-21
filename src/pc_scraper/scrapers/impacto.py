import logging
import re
from typing import List, Dict, Optional, Any
from urllib.parse import urljoin, urlparse, parse_qs, urlencode, urlunparse
from bs4 import BeautifulSoup, Tag
from playwright.async_api import async_playwright

# Configuración básica de logging (puedes ajustarla según tu proyecto)
logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')

_RE_PRECIO_USD = re.compile(r"^o\s*\$\s*\d")


class ImpactoScraper:
    """Scraper para la tienda Impacto utilizando Playwright."""

    def __init__(self) -> None:
        self.base_url = "https://www.impacto.com.pe"
        self.user_agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        self.selector_tarjetas = "a.block.h-full"

    @staticmethod
    def _text_safe(element: Tag, selector: str, default: str = "Sin dato") -> str:
        """Extrae texto de un sub-elemento de forma segura."""
        node = element.select_one(selector)
        if node:
            text = node.get_text()
            return text.strip() if text and text.strip() else default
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

    def _extract_product_data(self, tarjeta: Tag) -> Dict[str, Any]:
        """Encapsula la lógica de extracción de una sola tarjeta de producto."""
        href = tarjeta.get("href")
        link = urljoin(self.base_url, str(href)) if href else "Sin link"
        marca = self._text_safe(tarjeta, "span.uppercase")
        cod_el = tarjeta.find("span", string=re.compile("CÓD:"))
        id_producto = cod_el.get_text().replace("CÓD:", "").strip() if cod_el else "Sin código"
        nombre = self._text_safe(tarjeta, "h3")
        precio_raw = self._text_safe(tarjeta, "span.text-2xl")
        precio = precio_raw.replace("\n", "").strip() if precio_raw != "Sin dato" else "Sin precio"
        # US$ publicado aparte (`o $ 231.00`): no se debe perder (spec moneda-usd E3).
        precio_usd = "Sin precio"
        for div in tarjeta.find_all("div"):
            texto = div.get_text(" ", strip=True)
            if _RE_PRECIO_USD.match(texto):
                precio_usd = texto
                break
        img_el = tarjeta.find("img")
        imagen_src = img_el.get("src") if img_el else None
        imagen = urljoin(self.base_url, str(imagen_src)) if imagen_src else "Sin imagen"
        return {
            'nombre': nombre,
            'marca': marca,
            'id_producto': id_producto,
            'precio': precio,
            'precio_usd': precio_usd,
            'link': link,
            'imagen': imagen
        }

    def extract_products_from_html(self, html: str) -> List[Dict[str, Any]]:
        """Extrae todas las tarjetas de un HTML de listado (sin red; lo usan los tests)."""
        soup = BeautifulSoup(html, "html.parser")
        return [self._extract_product_data(t) for t in soup.select(self.selector_tarjetas)]

    async def scrape_category(self, category_url: str) -> List[Dict[str, Any]]:
        """Recorre todas las páginas de una categoría y extrae los productos."""
        productos_extraidos: List[Dict[str, Any]] = []
        
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(user_agent=self.user_agent)
            page = await context.new_page()

            num_page = 1
            vistos: set = set()
            while True:
                url_actual = self._build_page_url(category_url, num_page)
                logging.info(f"Navegando a: {url_actual}")
                
                await page.goto(url_actual, wait_until="networkidle")

                try:
                    await page.wait_for_selector(self.selector_tarjetas, timeout=10000)
                except Exception:
                    logging.info(f"No se encontraron más productos en la página {num_page}. Fin de paginación.")
                    break  # Rompe el bucle, pero conserva los datos recopilados

                # Se extrae del HTML renderizado (igual que los tests); `_extract_product_data` es síncrono.
                productos = self.extract_products_from_html(await page.content())
                logging.info(f"Página {num_page}: {len(productos)} productos detectados.")
                nuevos = [p for p in productos if p["id_producto"] not in vistos]
                if not nuevos:  # sin tarjetas, o una página que repite las anteriores: fin de paginación
                    break
                vistos.update(p["id_producto"] for p in nuevos)
                productos_extraidos.extend(nuevos)

                num_page += 1

            await browser.close()

        return productos_extraidos
