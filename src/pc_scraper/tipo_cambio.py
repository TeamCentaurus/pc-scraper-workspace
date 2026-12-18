"""TC venta SBS (fuente BCRP, el mismo TC que publica SUNAT): caché diaria en `products_exchangerate` y TC vigente para el parser (spec SC-007).

Fuente: API de series del BCRP, TC sistema bancario SBS (`FuenteBCRP`, spec D1). Los tests no usan la red; no hay DDL.
El repositorio Postgres recibe una conexión DB-API ya abierta (la carga la crea, spec `carga-scraper`).
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Optional, Protocol, Sequence

from pc_scraper.parsers.precios import TipoCambio

logger = logging.getLogger(__name__)


class FuenteTCError(RuntimeError):
    """La fuente falló, cambió de formato o devolvió vacío (B1)."""


@dataclass(frozen=True)
class FilaTC:
    fecha: date
    venta: Decimal
    compra: Optional[Decimal] = None
    source: str = "bcrp"


class FuenteTC(Protocol):
    def obtener_rango(self, desde: date, hasta: date) -> Sequence[FilaTC]:
        """TC con dato entre `desde` y `hasta` (inclusive). Lanza `FuenteTCError` si falla o viene vacío."""


class RepositorioTC(Protocol):
    def existe_desde(self, fecha: date) -> bool:
        """¿Hay alguna fila con `date >= fecha`?"""
        ...
    def ultimo_hasta(self, fecha: date) -> Optional[TipoCambio]: ...
    def insertar_faltantes(self, filas: Sequence[FilaTC]) -> int: ...


class RepositorioPostgres:
    """`products_exchangerate` por una conexión DB-API (psycopg, placeholders `%s`). Solo INSERT/SELECT."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def existe_desde(self, fecha: date) -> bool:
        with self._conn.cursor() as cur:
            cur.execute("SELECT 1 FROM products_exchangerate WHERE date >= %s LIMIT 1", (fecha,))
            return cur.fetchone() is not None

    def ultimo_hasta(self, fecha: date) -> Optional[TipoCambio]:
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT date, sell_rate FROM products_exchangerate WHERE date <= %s ORDER BY date DESC LIMIT 1",
                (fecha,),
            )
            fila = cur.fetchone()
        return TipoCambio(Decimal(fila[1]), fila[0]) if fila else None

    def insertar_faltantes(self, filas: Sequence[FilaTC]) -> int:
        """Inserta las fechas que falten; una sola transacción (rollback si algo falla)."""
        n = 0
        try:
            with self._conn.cursor() as cur:
                for f in filas:
                    cur.execute(
                        "INSERT INTO products_exchangerate (date, sell_rate, buy_rate, source) "
                        "VALUES (%s, %s, %s, %s) ON CONFLICT (date) DO NOTHING",
                        (f.fecha, f.venta, f.compra, f.source),
                    )
                    n += max(cur.rowcount or 0, 0)
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        return n


DIAS_RANGO = 15  # R1
SERIES_SBS = "PD04639PD-PD04640PD"  # compra - venta, TC sistema bancario SBS
URL_BCRP = "https://estadisticas.bcrp.gob.pe/estadisticas/series/api/{series}/json/{desde}/{hasta}"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
_MESES = {m: i for i, m in enumerate(
    ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Set", "Oct", "Nov", "Dic"], start=1)}
_MESES["Sep"] = 9
_RE_PERIODO = re.compile(r"^(\d{1,2})\.([A-Za-zñ]{3})\.(\d{2})$")
_CUATRO = Decimal("0.0001")


def _monto(texto: Any) -> Decimal:
    try:
        d = Decimal(str(texto).strip())
    except InvalidOperation as e:
        raise FuenteTCError(f"monto no numérico: {texto!r}") from e
    if not d.is_finite() or d <= 0:
        raise FuenteTCError(f"monto no válido: {texto!r}")
    if d.as_tuple().exponent < -4:  # R3: se redondea solo si trae más de 4 decimales
        d = d.quantize(_CUATRO, rounding=ROUND_HALF_UP)
    return d


def _fecha(nombre: str) -> date:
    m = _RE_PERIODO.match(nombre.strip())
    if not m or m.group(2).capitalize() not in _MESES:
        raise FuenteTCError(f"fecha no reconocida: {nombre!r}")
    return date(2000 + int(m.group(3)), _MESES[m.group(2).capitalize()], int(m.group(1)))


def parsear_respuesta_bcrp(texto: str) -> list[FilaTC]:
    """JSON de la API del BCRP (series compra, venta SBS) -> filas con dato. Días `n.d.` se saltan (B2).

    Lanza `FuenteTCError` si cambia el formato, las series no son "Sistema bancario SBS" compra/venta o viene vacío (B1).
    """
    try:
        data = json.loads(texto)
        nombres = [s["name"] for s in data["config"]["series"]]
        periodos = data["periods"]
    except (ValueError, KeyError, TypeError) as e:
        raise FuenteTCError(f"respuesta del BCRP con formato inesperado: {e!r}") from e
    norm = [re.sub(r"[\s()]+", " ", n.lower()).strip() for n in nombres]
    if (
        len(norm) != 2
        or not all("sistema bancario" in n and "sbs" in n for n in norm)
        or "compra" not in norm[0]
        or "venta" not in norm[1]
    ):
        raise FuenteTCError(f"series inesperadas (se esperaba SBS compra/venta): {nombres!r}")
    filas = []
    for p in periodos:
        try:
            compra, venta = p["values"]
            nombre = p["name"]
        except (KeyError, ValueError, TypeError) as e:
            raise FuenteTCError(f"periodo con formato inesperado: {p!r}") from e
        if str(venta).strip() == "n.d.":
            continue
        filas.append(FilaTC(_fecha(nombre), _monto(venta), None if str(compra).strip() == "n.d." else _monto(compra)))
    if not filas:
        raise FuenteTCError("el BCRP no devolvió ningún tipo de cambio con dato")
    return filas


class FuenteBCRP:
    """API pública de series del BCRP (sin clave). Timeout, reintentos con espera y UA genérico (R4)."""

    def __init__(self, session=None, timeout: int = 15, reintentos: int = 3, espera: float = 2.0) -> None:
        if session is None:
            import requests

            session = requests.Session()
        self._s = session
        self._s.headers.update({"User-Agent": USER_AGENT})
        self._timeout, self._reintentos, self._espera = timeout, reintentos, espera

    def obtener_rango(self, desde: date, hasta: date) -> list[FilaTC]:
        url = URL_BCRP.format(series=SERIES_SBS, desde=desde.isoformat(), hasta=hasta.isoformat())
        ultimo: Optional[Exception] = None
        for intento in range(self._reintentos):
            try:
                resp = self._s.get(url, timeout=self._timeout)
                resp.raise_for_status()
                return parsear_respuesta_bcrp(resp.text)
            except FuenteTCError:
                raise  # formato distinto: reintentar no ayuda
            except Exception as e:  # red, HTTP
                ultimo = e
                if intento < self._reintentos - 1:
                    time.sleep(self._espera * (intento + 1))
        raise FuenteTCError(f"no se pudo consultar el BCRP: {ultimo!r}")


def _validas(filas: Sequence[FilaTC]) -> list[FilaTC]:
    return [f for f in filas if f.venta > 0 and (f.compra is None or f.compra > 0)]


def obtener_tc_vigente(hoy: date, repo: RepositorioTC, fuente: FuenteTC) -> Optional[TipoCambio]:
    """TC para la corrida (`hoy` = día de Lima): la fila con mayor `date` <= hoy.

    - R1/E3/B3: si ya hay fila con fecha >= ayer (el BCRP publica el cierre) no se consulta; si no, una sola consulta de los últimos 15 días e inserta
      las fechas que falten (B2: el rango siempre incluye el último día hábil).
    - R5/E4/B1: si la fuente falla se sigue con el último guardado y se avisa; no se inserta nada.
    - La antigüedad (>7 días, E5) la valida `normalizar_precio` (TipoCambioVencido / TipoCambioAusente si `None`),
      para que fallen solo las tiendas `fx`.
    """
    if not repo.existe_desde(hoy - timedelta(days=1)):
        try:
            filas = _validas(fuente.obtener_rango(hoy - timedelta(days=DIAS_RANGO), hoy))
            if not filas:
                raise FuenteTCError("la fuente no devolvió tipos de cambio válidos")
            repo.insertar_faltantes(filas)
        except FuenteTCError as e:
            logger.warning("No se pudo consultar el TC; se usa el último guardado: %s", e)
    return repo.ultimo_hasta(hoy)
