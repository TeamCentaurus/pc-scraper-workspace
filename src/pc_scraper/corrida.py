"""Corrida completa (spec despliegue-beta R6, carga-scraper R2–R11; SC-030).

Orden: TC vigente -> por tienda: scrape -> normalizar -> cargar (una transacción por tienda) -> estado de la corrida en
`products_scraperun` -> cierre del pipeline y revalidación. Este módulo solo orquesta; no hay red ni base propias:
la conexión, los scrapers, la fuente del TC y el cliente HTTP se inyectan (los tests usan dobles y fixtures).
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Mapping, Optional, Sequence

from pc_scraper.carga import Carga, CorridaEnCurso, ResultadoCorrida, ejecutar_carga, utcnow
from pc_scraper.cierre import CierreFallido, ConfigCierre, ResultadoCierre, cerrar_pipeline
from pc_scraper.registro import normalizar_tienda
from pc_scraper.tipo_cambio import FuenteTC, RepositorioPostgres, RepositorioTC, obtener_tc_vigente

logger = logging.getLogger(__name__)

LIMA = timezone(timedelta(hours=-5), "America/Lima")  # sin horario de verano: evita depender de tzdata en la imagen
Scraper = Callable[[dict], Sequence[dict]]  # ítem de de_urls -> registros crudos de esa categoría

EXIT_OK, EXIT_FALLO = 0, 1


def hoy_lima(ahora: datetime) -> date:
    return ahora.astimezone(LIMA).date()


def ejecutar_corrida(
    conn,
    items_por_tienda: Mapping[str, Sequence[dict]],
    scrapers: Mapping[str, Scraper],
    fuente_tc: FuenteTC,
    cfg_cierre: ConfigCierre,
    *,
    http: Any = None,
    ahora: Callable[[], datetime] = utcnow,
    espera_revalidate: float = 2.0,
    repo_tc: Optional[RepositorioTC] = None,
) -> int:
    """Una corrida diaria. Devuelve el código de salida del proceso (0 = ok o parcial, 1 = falló).

    - `failed` (ninguna tienda cargó) o cierre del backend fallido: 1 (la tarea de Fargate termina con error, R6).
    - `partial`: 0, pero con un `ERROR` en el log por cada tienda caída (❓ decisión del dueño: ¿alarma también?).
    - Corrida solapada (B6): 1, sin tocar nada.
    """
    started_at = ahora()
    hoy = hoy_lima(started_at)
    tc = obtener_tc_vigente(hoy, repo_tc or RepositorioPostgres(conn), fuente_tc)  # None/vencido: solo fallan las tiendas `fx`
    esperadas = [c for c in items_por_tienda if c in scrapers]

    def productor(codigo: str):
        def _productor():
            crudos = [(item, crudo) for item in items_por_tienda[codigo] for crudo in scrapers[codigo](item)]
            logger.info("Tienda %s: %d registros crudos", codigo, len(crudos))
            return normalizar_tienda(crudos, store_code=codigo, scraped_at=started_at, tc=tc, hoy=hoy).registros

        return _productor

    carga = Carga(conn, ahora=ahora)
    try:
        resultado = ejecutar_carga(carga, started_at, {c: productor(c) for c in esperadas}, esperadas)
    except CorridaEnCurso as e:  # B6
        logger.error("No se inicia la corrida: %s", e)
        return EXIT_FALLO
    _resumen(resultado)
    try:
        cierre = cerrar_pipeline(resultado.run_id, resultado.status, cfg_cierre, http=http, espera=espera_revalidate)
    except CierreFallido as e:  # B5: finished_at queda nulo; la corrida siguiente reintenta
        logger.error("%s", e)
        return EXIT_FALLO
    _log_cierre(cierre)
    return EXIT_FALLO if resultado.status == "failed" else EXIT_OK


def _resumen(r: ResultadoCorrida) -> None:
    logger.info("Corrida %s: %s", r.run_id, r.status)
    for codigo, s in r.stores.items():
        if s.get("status") == "ok":
            logger.info("  tienda %s: ok, %s productos", codigo, s.get("products"))
        else:
            logger.error("  tienda %s: error (%s)", codigo, s.get("error"))


def _log_cierre(c: ResultadoCierre) -> None:
    if c.cerrado:
        logger.info("Pipeline cerrado; revalidación: %s", "ok" if c.revalidado else "fallida (la caché expira sola)")
