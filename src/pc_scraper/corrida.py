"""Corrida completa (spec despliegue-beta R6, carga-scraper R2–R11; SC-030).

Orden: TC vigente -> por tienda: scrape -> normalizar -> cargar (una transacción por tienda) -> estado de la corrida en
`products_scraperun` -> cierre del pipeline y revalidación. Este módulo solo orquesta; no hay red ni base propias:
la conexión, los scrapers, la fuente del TC y el cliente HTTP se inyectan (los tests usan dobles y fixtures).
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

from pc_scraper.aviso import Canal, avisar, componer
from pc_scraper.carga import Carga, CorridaEnCurso, ResultadoCorrida, ejecutar_carga, utcnow
from pc_scraper.cierre import CierreFallido, ConfigCierre, ResultadoCierre, cerrar_pipeline
from pc_scraper.copias import Capturas, SubidorS3, purgar
from pc_scraper.homologacion import homologar
from pc_scraper.registro import RegistroDescartado, normalizar_tienda
from pc_scraper.salud import DEGRADED, ERROR, ConfigSalud, TiendaEnError, evaluar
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
    salud: Optional[ConfigSalud] = None,
    capturas: Optional[Capturas] = None,
    dir_copias: Optional[Path] = None,
    canal: Optional[Canal] = None,
    subidor: Optional[SubidorS3] = None,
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
    salud = salud or ConfigSalud.desde_archivo()
    carga = Carga(conn, ahora=ahora)
    evaluaciones: dict[str, dict[str, Any]] = {}
    if dir_copias is not None:
        purgar(dir_copias, hoy)

    def productor(codigo: str):
        def _productor():
            crudos = [(item, crudo) for item in items_por_tienda[codigo] for crudo in scrapers[codigo](item)]
            logger.info("Tienda %s: %d registros crudos", codigo, len(crudos))
            try:
                res, sin_productos = normalizar_tienda(
                    crudos, store_code=codigo, scraped_at=started_at, tc=tc, hoy=hoy,
                    dominios=salud.dominios_link[codigo],
                ), None
            except RegistroDescartado as e:  # R7 / H1: se evalúan igual los contadores
                res, sin_productos = e.resultado, e
            referencia = carga.referencia(codigo, [r.code for r in res.registros])
            evaluacion = evaluar(res, referencia, salud.umbrales)
            evaluaciones[codigo] = {
                "estado": evaluacion.estado, "checks": evaluacion.checks, "products": len(res.registros),
                "products_prev": referencia.productos if referencia else None,
            }
            if sin_productos:
                raise sin_productos
            if evaluacion.estado == ERROR:  # R2: no se carga
                raise TiendaEnError(codigo)
            return res.registros

        return _productor

    def completar(codigo: str, entrada: dict) -> dict:
        info = evaluaciones.get(codigo, {})
        entrada.setdefault("products", info.get("products", 0))
        entrada["products_prev"] = info.get("products_prev")
        entrada["checks"] = info.get("checks", [])
        if entrada["status"] == "ok" and info.get("estado") == DEGRADED:
            entrada["status"] = DEGRADED
        entrada["snapshot"] = None
        if capturas is not None and dir_copias is not None:  # R3
            sana = entrada["status"] == "ok"
            if not sana or capturas.hay_fallos(codigo):  # SC-045: de una tienda sana, solo las páginas que fallaron
                entrada["snapshot"] = capturas.escribir(
                    codigo, dir_copias, hoy, solo_fallidas=sana, subidor=subidor, marca=_marca(started_at))
        return entrada

    try:
        resultado = ejecutar_carga(
            carga, started_at, {c: productor(c) for c in esperadas}, esperadas, completar=completar
        )
    except CorridaEnCurso as e:  # B6
        logger.error("No se inicia la corrida: %s", e)
        return EXIT_FALLO
    _resumen(resultado)
    if resultado.status != "failed":
        _homologar(conn, carga, resultado, ahora())
    avisar(canal, componer(resultado.run_id, hoy, resultado.stores))  # R4
    try:
        cierre = cerrar_pipeline(resultado.run_id, resultado.status, cfg_cierre, http=http, espera=espera_revalidate)
    except CierreFallido as e:  # B5: finished_at queda nulo; la corrida siguiente reintenta
        logger.error("%s", e)
        return EXIT_FALLO
    _log_cierre(cierre)
    return EXIT_FALLO if resultado.status == "failed" else EXIT_OK


def _marca(momento: datetime) -> str:
    return momento.astimezone(timezone.utc).strftime("%H%M%SZ")


def ejecutar_diagnostico(
    items_por_tienda: Mapping[str, Sequence[dict]],
    scrapers: Mapping[str, Scraper],
    capturas: Capturas,
    dir_copias: Path,
    *,
    subidor: Optional[SubidorS3] = None,
    ahora: Callable[[], datetime] = utcnow,
) -> int:
    """SC-045: descarga y guarda copias, sin base, TC, cierre, revalidación ni correo.

    Una categoría que lanza no corta las demás: interesa ver todas.
    """
    started_at = ahora()
    hoy = hoy_lima(started_at)
    purgar(dir_copias, hoy)
    for codigo, items in items_por_tienda.items():
        if codigo not in scrapers:
            continue
        total = 0
        for item in items:
            try:
                n = len(scrapers[codigo](item))
            except Exception as e:
                logger.error("Diagnóstico tienda %s: %s falló (%s)", codigo, item["url"], type(e).__name__)
                continue
            total += n
            logger.info("Diagnóstico tienda %s: %s -> %d registros", codigo, item["url"], n)
        ruta = capturas.escribir(codigo, dir_copias, hoy, subidor=subidor, marca=_marca(started_at))
        logger.info("Diagnóstico tienda %s: %d registros crudos; copia: %s", codigo, total, ruta)
    return EXIT_OK


def _homologar(conn, carga: Carga, resultado: ResultadoCorrida, momento: datetime) -> None:
    """homologacion-productos R1: si falla, los precios quedan, la corrida pasa a `partial` y sale en el aviso."""
    try:
        metricas = homologar(conn, momento)
    except Exception as e:
        logger.error("La homologación falló: %s", type(e).__name__)
        resultado.stores["homologar"] = {"status": "error", "error": type(e).__name__}
        resultado.status = "partial"
        carga.marcar_parcial(resultado.run_id, resultado.stores)
        return
    logger.info("Homologación: %s", metricas)
    resultado.stores["homologar"] = {"status": "ok", **metricas}
    carga.guardar_stores(resultado.run_id, resultado.stores)


def _resumen(r: ResultadoCorrida) -> None:
    logger.info("Corrida %s: %s", r.run_id, r.status)
    for codigo, s in r.stores.items():
        if s.get("status") == "ok":
            logger.info("  tienda %s: ok, %s productos", codigo, s.get("products"))
        elif s.get("status") == DEGRADED:
            logger.warning("  tienda %s: degraded, %s productos, chequeos %s", codigo, s.get("products"),
                           [c["id"] for c in s["checks"]])
        else:
            logger.error("  tienda %s: error (%s)", codigo, s.get("error"))


def _log_cierre(c: ResultadoCierre) -> None:
    if c.cerrado:
        logger.info("Pipeline cerrado; revalidación: %s", "ok" if c.revalidado else "fallida (la caché expira sola)")
