"""Scraper de CompuVision (005): API interna de listados, sin Playwright (spec tienda-compuvision R1–R7).

Una instancia = una corrida: guarda la tasa de la tienda y la respuesta de cada categoría para no repetir peticiones.
Los errores (red, HTTP, HTML en vez de JSON, sin tasa) se propagan: son error de la tienda (B4, E4).
"""

from __future__ import annotations

import json
import logging
import time
from decimal import Decimal
from typing import Any, Callable, Optional

import requests

from pc_scraper.parsers.compuvision import (URL_API, ErrorCompuVision, a_crudo, ctg_y_sub, filtrar_sub, leer_tasa)

logger = logging.getLogger(__name__)

PAUSA_SEGUNDOS = 2.0  # R1
TIMEOUT = 30
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept-Language": "es-ES,es;q=0.8",
}


class CompuVisionScraper:
    def __init__(self, session: Optional[Any] = None, dormir: Callable[[float], None] = time.sleep) -> None:
        if session is None:
            session = requests.Session()
            session.headers.update(HEADERS)
        self.session = session
        self.al_descargar = lambda contenido, extension: None  # copia de salud (R3)
        self._dormir = dormir
        self._peticiones = 0
        self._tasa: Optional[Decimal] = None
        self._error_tasa: Optional[Exception] = None
        self._categorias: dict[str, list[dict]] = {}

    def _pedir(self, metodo: str, url: str, **kwargs) -> Any:
        if self._peticiones:
            self._dormir(PAUSA_SEGUNDOS)
        self._peticiones += 1
        respuesta = getattr(self.session, metodo)(url, timeout=TIMEOUT, **kwargs)
        respuesta.raise_for_status()
        return respuesta

    def _tasa_de_la_tienda(self, url_listado: str) -> Decimal:
        """R4: una vez por corrida, desde la página del primer listado. Si falla, no se reintenta."""
        if self._error_tasa is not None:
            raise self._error_tasa
        if self._tasa is None:
            try:
                self._tasa = leer_tasa(self._pedir("get", url_listado).text)
            except Exception as e:
                self._error_tasa = e
                raise
        return self._tasa

    def _categoria(self, ctg: str, url_listado: str) -> list[dict]:
        """R1: una llamada por categoría, aunque varias URL difieran solo en `sub`."""
        if ctg not in self._categorias:
            respuesta = self._pedir(
                "post", URL_API, data={"tipo": "pag-ctg", "ctg": ctg},
                headers={"Referer": url_listado, "X-Requested-With": "XMLHttpRequest"},
            )
            self.al_descargar(respuesta.content.decode("utf-8-sig", errors="replace"), "json")
            try:
                datos = json.loads(respuesta.content.decode("utf-8-sig"))
            except ValueError as e:  # B4 (incluye UnicodeDecodeError)
                raise ErrorCompuVision(f"la API no devolvió JSON para ctg={ctg}") from e
            if not isinstance(datos, list) or not all(isinstance(p, dict) for p in datos):
                raise ErrorCompuVision(f"la API no devolvió una lista de productos para ctg={ctg}")
            if not datos:
                logger.warning("CompuVision: la categoría ctg=%s vino vacía", ctg)
            self._categorias[ctg] = datos
        return self._categorias[ctg]

    def scrape_category(self, item: dict) -> list[dict]:
        """Ítem de `de_urls.json` -> registros crudos."""
        url = item["url"]
        ctg, sub = ctg_y_sub(url)
        tasa = self._tasa_de_la_tienda(url)
        return [a_crudo(p, tasa) for p in filtrar_sub(self._categoria(ctg, url), sub)]
