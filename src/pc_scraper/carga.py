"""Carga a PostgreSQL (spec carga-scraper R1–R3, R6–R9; SC-020, SC-021, SC-022). Solo INSERT/UPDATE/SELECT: sin DDL,
sin DELETE, sin tocar `group_id` (lo escribe `homologacion.py`) ni `group_locked` de `products_product` ni el `slug` de los catálogos (lo pone un trigger). Recibe una conexión psycopg 3 ya abierta (la crea quien
orquesta con `DB_*` del entorno, R12).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping, Optional, Sequence

from pc_scraper.registro import TIENDAS, RegistroNormalizado
from pc_scraper.salud import ESTADOS_REFERENCIA, Referencia

logger = logging.getLogger(__name__)

CORRIDA_RUNNING_MAX = timedelta(hours=3)  # B6
LOCK_CORRIDA = 7_431_001  # clave del advisory lock que serializa `iniciar_corrida` (B6 con concurrencia real)


class CorridaEnCurso(RuntimeError):
    """B6: hay una corrida `running` de hace menos de 3 h; esta no arranca."""


class TiendaNoSembrada(RuntimeError):
    """La tienda no existe en `products_company` (la crea `manage.py sembrar_tiendas`, con su moneda base)."""


# Columnas de §3 del contrato. NO incluye group_id ni group_locked (`products_product` no tiene slug: está en los catálogos).
_COLS_PRODUCTO = (
    "company_id", "brand_id", "category_id", "name", "link", "image", "price_usd", "price_pen", "price_usd_source",
    "fx_rate", "fx_date", "discount_status", "discount", "stock", "mpn", "datetime_scraper",
)
SQL_UPSERT_PRODUCTO = (
    "INSERT INTO products_product (code, " + ", ".join(_COLS_PRODUCTO) + ") VALUES ("
    + ", ".join(["%s"] * (len(_COLS_PRODUCTO) + 1)) + ") ON CONFLICT (code) DO UPDATE SET "
    + ", ".join(
        # La imagen no se borra si un día no viene; el resto (name, link, precios...) siempre viene.
        "image = COALESCE(EXCLUDED.image, products_product.image)" if c == "image" else f"{c} = EXCLUDED.{c}"
        for c in _COLS_PRODUCTO
    )
)
SQL_INSERT_PRICE = (
    "INSERT INTO products_price (code, price_usd, price_pen, price_usd_source, fx_rate, fx_date, discount, "
    "datetime_scraper) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
)
SQL_INSERT_STOCK = "INSERT INTO products_stock (code, stock, datetime_scraper) VALUES (%s, %s, %s)"
SQL_ULTIMA_CARGA = (
    "SELECT started_at, stores -> %s::text ->> 'products' FROM products_scraperun "
    "WHERE stores -> %s::text ->> 'status' = ANY(%s) ORDER BY started_at DESC LIMIT 1"
)
SQL_PRECIOS_DE_CORRIDA = "SELECT code, price_usd FROM products_price WHERE datetime_scraper = %s AND code = ANY(%s)"
_TABLAS_CATALOGO = {"brand": "products_brand", "category": "products_category"}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class ResultadoCorrida:
    run_id: int
    status: str  # ok | partial | failed (R9)
    stores: dict[str, dict[str, Any]]


class Carga:
    def __init__(self, conn, *, ahora: Callable[[], datetime] = utcnow) -> None:
        self._conn = conn
        self._ahora = ahora

    # ---------------------------------------------------------------- corrida (products_scraperun)
    def iniciar_corrida(self, started_at: datetime) -> int:
        """Crea la fila `running`. B6: si hay una `running` de hace < 3 h no arranca; si es más vieja, la marca `failed`."""
        if started_at.tzinfo is None:
            raise ValueError("started_at debe llevar zona horaria (UTC)")
        ahora = self._ahora()
        with self._conn.transaction():
            with self._conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_CORRIDA,))  # se libera al terminar la transacción
                cur.execute("SELECT id, started_at FROM products_scraperun WHERE status = 'running'")
                for run_id, inicio in cur.fetchall():
                    if ahora - inicio < CORRIDA_RUNNING_MAX:
                        raise CorridaEnCurso(f"la corrida {run_id} sigue `running` (inicio {inicio.isoformat()})")
                    logger.warning("Corrida %s `running` desde %s: se marca `failed`", run_id, inicio.isoformat())
                    cur.execute("UPDATE products_scraperun SET status = 'failed' WHERE id = %s", (run_id,))
                cur.execute(
                    "INSERT INTO products_scraperun (started_at, status) VALUES (%s, 'running') RETURNING id",
                    (started_at,),
                )
                return cur.fetchone()[0]

    def guardar_stores(self, run_id: int, stores: Mapping[str, Any]) -> None:
        from psycopg.types.json import Jsonb

        with self._conn.transaction():
            with self._conn.cursor() as cur:
                cur.execute("UPDATE products_scraperun SET stores = %s WHERE id = %s", (Jsonb(dict(stores)), run_id))

    def marcar_fallida(self, run_id: int, stores: Mapping[str, Any]) -> None:
        """Best effort: deja la corrida en `failed` con lo que se alcanzó a cargar (`loaded_at` queda nulo)."""
        from psycopg.types.json import Jsonb

        with self._conn.transaction():
            with self._conn.cursor() as cur:
                cur.execute("UPDATE products_scraperun SET status = 'failed', stores = %s WHERE id = %s",
                            (Jsonb(dict(stores)), run_id))

    def marcar_parcial(self, run_id: int, stores: Mapping[str, Any]) -> None:
        """La carga terminó bien pero un paso posterior (`homologar`) falló."""
        from psycopg.types.json import Jsonb

        with self._conn.transaction():
            with self._conn.cursor() as cur:
                cur.execute("UPDATE products_scraperun SET status = 'partial', stores = %s WHERE id = %s",
                            (Jsonb(dict(stores)), run_id))

    def cerrar_estado(self, run_id: int, stores: Mapping[str, Any], esperadas: Sequence[str]) -> str:
        """R9: `ok` si cargaron todas, `partial` si al menos 1, `failed` si ninguna. Escribe `status`, `stores`, `loaded_at`."""
        from psycopg.types.json import Jsonb

        ok = sum(1 for c in esperadas if stores.get(c, {}).get("status") in ("ok", "degraded"))  # degraded carga
        status = "ok" if ok == len(esperadas) else "partial" if ok else "failed"
        with self._conn.transaction():
            with self._conn.cursor() as cur:
                cur.execute(
                    "UPDATE products_scraperun SET status = %s, stores = %s, loaded_at = %s WHERE id = %s",
                    (status, Jsonb(dict(stores)), self._ahora(), run_id),
                )
        return status

    # ---------------------------------------------------------------- referencia de salud (H2, H6)
    def referencia(self, codigo: str, codes: Sequence[str]) -> Optional[Referencia]:
        """Última carga de la tienda que sirve de comparación, con los precios US$ de `codes` en ella. None = primera (B1)."""
        with self._conn.transaction():
            with self._conn.cursor() as cur:
                cur.execute(SQL_ULTIMA_CARGA, (codigo, codigo, list(ESTADOS_REFERENCIA)))
                fila = cur.fetchone()
                if fila is None or fila[1] is None:
                    return None
                cur.execute(SQL_PRECIOS_DE_CORRIDA, (fila[0], list(codes)))
                return Referencia(int(fila[1]), dict(cur.fetchall()))

    # ---------------------------------------------------------------- una tienda (R3)
    def cargar_tienda(self, started_at: datetime, registros: Sequence[RegistroNormalizado]) -> int:
        """Catálogos -> upsert de productos -> una fila de price y de stock por producto, en UNA transacción.

        Si algo falla (incluido el CHECK `fx` de la base, B3) se hace rollback de la tienda y se re-lanza.
        """
        if not registros:
            raise ValueError("tienda sin registros (R7)")
        store_codes = {r.store_code for r in registros}
        if len(store_codes) != 1:
            raise ValueError(f"los registros mezclan tiendas: {sorted(store_codes)}")
        if any(r.scraped_at != started_at for r in registros):  # R2: una sola hora por corrida
            raise ValueError("scraped_at distinto de started_at (R2)")
        with self._conn.transaction():
            with self._conn.cursor() as cur:
                company_id = self._id_tienda(cur, registros[0].store_name)
                brand_ids = self._catalogo(cur, "brand", {r.brand for r in registros})
                cat_ids = self._catalogo(cur, "category", {r.category for r in registros})
                cur.executemany(
                    SQL_UPSERT_PRODUCTO,
                    [
                        (r.code, company_id, brand_ids[r.brand], cat_ids[r.category], r.name, r.link, r.image,
                         r.price_usd, r.price_pen, r.price_usd_source, r.fx_rate, r.fx_date, r.discount_status,
                         r.discount, r.stock, r.mpn, r.scraped_at)
                        for r in registros
                    ],
                )
                cur.executemany(
                    SQL_INSERT_PRICE,
                    [(r.code, r.price_usd, r.price_pen, r.price_usd_source, r.fx_rate, r.fx_date, r.discount,
                      r.scraped_at) for r in registros],
                )
                cur.executemany(SQL_INSERT_STOCK, [(r.code, r.stock, r.scraped_at) for r in registros])
        return len(registros)

    @staticmethod
    def _id_tienda(cur, nombre: str) -> int:
        cur.execute("SELECT id FROM products_company WHERE name = %s", (nombre,))
        fila = cur.fetchone()
        if fila is None:
            raise TiendaNoSembrada(f"{nombre!r} no existe en products_company: falta `manage.py sembrar_tiendas`")
        return fila[0]

    @staticmethod
    def _catalogo(cur, tipo: str, nombres: set[str]) -> dict[str, int]:
        tabla = _TABLAS_CATALOGO[tipo]  # nombres de tabla fijos, nunca del dato
        ordenados = sorted(nombres)
        cur.executemany(f"INSERT INTO {tabla} (name) VALUES (%s) ON CONFLICT (name) DO NOTHING",
                        [(n,) for n in ordenados])
        cur.execute(f"SELECT name, id FROM {tabla} WHERE name = ANY(%s)", (ordenados,))
        return dict(cur.fetchall())


Productor = Callable[[], Sequence[RegistroNormalizado]]


def ejecutar_carga(
    carga: Carga,
    started_at: datetime,
    tiendas: Mapping[str, Productor],
    esperadas: Sequence[str] = tuple(TIENDAS),
    completar: Optional[Callable[[str, dict], dict]] = None,
) -> ResultadoCorrida:
    """Una corrida: crea la fila, carga cada tienda con su transacción y fija el estado (R3, R7–R9).

    `tiendas[codigo]()` devuelve los registros ya normalizados o lanza (R7, TC vencido R8...): esa tienda queda
    `error` y se sigue con las demás (E4). No se llama al cierre del pipeline aquí (lo decide el estado, R9/R10).
    `completar(codigo, entrada)` puede añadir a `stores[codigo]` (salud) antes de guardarlo.
    """
    if not esperadas:
        raise ValueError("`esperadas` no puede estar vacío")
    run_id = carga.iniciar_corrida(started_at)
    stores: dict[str, dict[str, Any]] = {}
    cerrada = False
    try:
        for codigo in esperadas:
            productor = tiendas.get(codigo)
            try:
                if productor is None:
                    raise LookupError("tienda no ejecutada")
                n = carga.cargar_tienda(started_at, productor())
                stores[codigo] = {"status": "ok", "products": n}
            except Exception as e:  # una tienda no tumba a las demás
                logger.error("Tienda %s con error: %s", codigo, type(e).__name__)
                stores[codigo] = {"status": "error", "error": type(e).__name__}
            if completar is not None:
                stores[codigo] = completar(codigo, stores[codigo])
            carga.guardar_stores(run_id, stores)
        status = carga.cerrar_estado(run_id, stores, esperadas)
        cerrada = True
        return ResultadoCorrida(run_id, status, stores)
    finally:
        if not cerrada:  # error de BD, SIGTERM...: que la corrida no quede `running` hasta B6
            try:
                carga.marcar_fallida(run_id, stores)
            except Exception as e:
                logger.error("No se pudo marcar la corrida %s como failed: %s", run_id, type(e).__name__)
