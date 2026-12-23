"""Scraper de Impacto (004) con requests: el mismo buscador que llena su listado (spec scraper/stock D1, SC-010b).

Una instancia = una corrida: la configuración del buscador y la tasa se piden una sola vez. Los errores se propagan:
son error de la tienda. La clave de búsqueda va en un encabezado, nunca en la URL ni en los logs.
"""

from __future__ import annotations

import json
import logging
import time
from decimal import Decimal
from typing import Any, Callable, Optional

import requests

from pc_scraper.parsers.impacto import (BASE_URL, ConfigBuscador, ErrorImpacto, a_crudo, leer_config_buscador,
                                        leer_tasa, parametros_busqueda, url_chunk_busqueda)
from pc_scraper.parsers.typesense import documentos

logger = logging.getLogger(__name__)

URL_CONFIGURACION = f"{BASE_URL}/api/backend/ecommerce/Configuration"
PAUSA_SEGUNDOS = 2.0
TIMEOUT = 30
POR_PAGINA = 250  # máximo de Typesense
MAX_PAGINAS = 40
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/120.0.0.0 Safari/537.36"),
}


def obtener_config_buscador(pedir: Callable[..., Any], url_listado: str) -> ConfigBuscador:
    """ÚNICO punto que decide de dónde salen host y clave del buscador: hoy, del propio sitio en cada corrida."""
    html = pedir(url_listado).text
    return leer_config_buscador(pedir(url_chunk_busqueda(html)).text)


class ImpactoScraper:
    def __init__(self, session: Optional[Any] = None, dormir: Callable[[float], None] = time.sleep,
                 reloj: Callable[[], float] = time.time) -> None:
        if session is None:
            session = requests.Session()
            session.headers.update(HEADERS)
        self.session = session
        self.al_descargar = lambda contenido, extension: None  # copia de salud (R3)
        self._dormir, self._reloj = dormir, reloj
        self._peticiones = 0
        self._preparado: Optional[tuple[ConfigBuscador, Decimal]] = None
        self._error: Optional[Exception] = None

    def _pedir(self, url: str, **kwargs) -> Any:
        if self._peticiones:
            self._dormir(PAUSA_SEGUNDOS)
        self._peticiones += 1
        respuesta = self.session.get(url, timeout=TIMEOUT, **kwargs)
        respuesta.raise_for_status()
        return respuesta

    def _preparar(self, url_listado: str) -> tuple[ConfigBuscador, Decimal]:
        if self._error is not None:  # no se reintenta en cada categoría
            raise self._error
        if self._preparado is None:
            try:
                config = obtener_config_buscador(self._pedir, url_listado)
                tasa = leer_tasa(self._pedir(URL_CONFIGURACION).json())
            except Exception as e:
                self._error = e
                raise
            self._preparado = (config, tasa)
        return self._preparado

    def scrape_category(self, category_url: str) -> list[dict]:
        """URL de `de_urls.json` -> registros crudos de todas sus páginas."""
        config, tasa = self._preparar(category_url)
        ahora = int(self._reloj())
        url = f"https://{config.host}/collections/{config.coleccion}/documents/search"
        productos: list[dict] = []
        leidos = 0
        for pagina in range(1, MAX_PAGINAS + 1):
            datos = self._pedir(url, params=parametros_busqueda(category_url, pagina, POR_PAGINA),
                                headers={"X-TYPESENSE-API-KEY": config.clave}).json()
            # solo la respuesta (campos de la lista blanca, sin `price_purchase` ni la clave de búsqueda)
            self.al_descargar(json.dumps(datos, ensure_ascii=False), "json")
            if not isinstance(datos, dict) or not isinstance(datos.get("hits"), list):
                raise ErrorImpacto("el buscador no devolvió una lista de resultados")
            docs = list(documentos(datos))
            productos.extend(a_crudo(d, tasa, ahora) for d in docs)
            leidos += len(datos["hits"])
            if not datos["hits"] or leidos >= int(datos.get("found") or 0):
                break
        else:
            raise ErrorImpacto(f"más de {MAX_PAGINAS} páginas de resultados")
        if not productos:
            logger.warning("Impacto: sin resultados para %s", category_url)
        return productos
