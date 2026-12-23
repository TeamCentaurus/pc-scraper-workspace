"""Carga contra un Postgres REAL con el esquema del backend (spec carga-scraper E1, E2, E3, B3, B6).

Se salta sin `TEST_DATABASE_URL`. Debe apuntar a una base EFÍMERA cuyo nombre contenga "test" (si no, el test falla
antes de escribir nada): estos tests hacen DELETE de las tablas `products_*` al empezar y al terminar. Nunca la base
de desarrollo. Cómo prepararla: README, "Tests de integración con Postgres".
"""

import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from pc_scraper.carga import Carga, CorridaEnCurso
from pc_scraper.homologacion import homologar
from pc_scraper.registro import TIENDAS, RegistroNormalizado

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="sin TEST_DATABASE_URL"),
]

T0 = datetime(2026, 12, 18, 11, 0, tzinfo=timezone.utc)
T1 = T0 + timedelta(days=1)
_BORRAR = ("products_price", "products_stock", "products_product", "products_productgroup", "products_scraperun",
           "products_brand", "products_category")


def _limpiar(conn):
    with conn.cursor() as cur:
        for tabla in _BORRAR:
            cur.execute(f"DELETE FROM {tabla}")
    conn.commit()


@pytest.fixture
def conn():
    import psycopg

    c = psycopg.connect(os.environ["TEST_DATABASE_URL"])
    if "test" not in (c.info.dbname or "").lower():
        c.close()
        pytest.fail("TEST_DATABASE_URL debe apuntar a una base cuyo nombre contenga 'test' (efímera)")
    _limpiar(c)
    with c.cursor() as cur:
        for nombre in TIENDAS.values():  # lo que hace `manage.py sembrar_tiendas` (sin tocar la moneda base)
            cur.execute("INSERT INTO products_company (name) VALUES (%s) ON CONFLICT (name) DO NOTHING", (nombre,))
    c.commit()
    yield c
    c.rollback()
    _limpiar(c)
    c.close()


def r(pid="12345", store="004", pen="808.50", usd="231.00", at=T0, **kw):
    base = dict(store_code=store, store_product_id=pid, code=f"{store}-{pid}", store_name=TIENDAS[store], name="P",
                brand="ASUS", category="Laptops", link="https://x/p", price_pen=Decimal(pen), price_usd=Decimal(usd),
                price_usd_source="store", scraped_at=at)
    base.update(kw)
    return RegistroNormalizado(**base)


def _uno(conn, sql, params=()):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()


def test_e1_producto_nuevo_con_fk_y_una_fila_de_historial(conn):
    Carga(conn).cargar_tienda(T0, [r()])
    code, company, dt = _uno(conn, "SELECT code, company_id, datetime_scraper FROM products_product")
    assert code == "004-12345" and dt == T0
    assert _uno(conn, "SELECT count(*) FROM products_price")[0] == 1
    assert _uno(conn, "SELECT count(*) FROM products_stock")[0] == 1
    assert _uno(conn, "SELECT slug FROM products_brand WHERE name = 'ASUS'")[0] is not None  # lo pone el trigger


def test_e2_dia_siguiente_actualiza_y_suma_historial(conn):
    c = Carga(conn)
    c.cargar_tienda(T0, [r()])
    c.cargar_tienda(T1, [r(pen="770.00", usd="220.00", at=T1)])
    assert _uno(conn, "SELECT count(*), max(price_pen) FROM products_product") == (1, Decimal("770.00"))
    assert _uno(conn, "SELECT count(*) FROM products_price")[0] == 2


def test_e3_group_id_y_group_locked_no_cambian_y_el_slug_del_catalogo_tampoco(conn):
    # `products_product` no tiene `slug`: está en company/brand/category (lo pone un trigger y el upsert de catálogos no lo pisa).
    c = Carga(conn)
    c.cargar_tienda(T0, [r()])
    with conn.cursor() as cur:
        cur.execute("SELECT brand_id, category_id FROM products_product")
        brand_id, cat_id = cur.fetchone()
        cur.execute("INSERT INTO products_productgroup (mpn, brand_id, category_id, created_at) "
                    "VALUES ('MPN-1', %s, %s, now()) RETURNING id", (brand_id, cat_id))
        gid = cur.fetchone()[0]
        cur.execute("UPDATE products_product SET group_id = %s, group_locked = true", (gid,))
        cur.execute("UPDATE products_brand SET slug = 'mi-slug' WHERE id = %s", (brand_id,))
    conn.commit()
    c.cargar_tienda(T1, [r(pen="700.00", at=T1)])
    assert _uno(conn, "SELECT group_id, group_locked, price_pen FROM products_product") == (
        gid, True, Decimal("700.00"))
    assert _uno(conn, "SELECT slug FROM products_brand WHERE id = %s", (brand_id,))[0] == "mi-slug"


def test_b3_check_fx_rechaza_la_fila_y_no_queda_nada_de_la_tienda(conn):
    import psycopg

    malo = r(pid="2", store="001", price_usd_source="fx")  # fx sin fx_rate ni fx_date
    with pytest.raises(psycopg.errors.CheckViolation):
        Carga(conn).cargar_tienda(T0, [r(pid="1", store="001"), malo])
    conn.rollback()
    for tabla in ("products_product", "products_price", "products_stock"):
        assert _uno(conn, f"SELECT count(*) FROM {tabla}")[0] == 0


def test_b6_segunda_corrida_con_otra_running_reciente_no_arranca(conn):
    c = Carga(conn, ahora=lambda: T0 + timedelta(hours=1))
    c.iniciar_corrida(T0)
    with pytest.raises(CorridaEnCurso):
        c.iniciar_corrida(T0 + timedelta(hours=1))
    assert _uno(conn, "SELECT count(*) FROM products_scraperun")[0] == 1


def test_compuvision_e5_code_005_y_company_compuvision(conn):
    from test_compuvision import T0 as hora, _registros  # la fixture real de la API, sin red

    Carga(conn).cargar_tienda(hora, _registros().registros)
    assert _uno(conn, "SELECT count(*), count(*) FILTER (WHERE p.code LIKE '005-%%') FROM products_product p "
                      "JOIN products_company c ON c.id = p.company_id WHERE c.name = 'CompuVision'") == (8, 8)
    assert _uno(conn, "SELECT price_usd, price_pen, price_usd_source, fx_rate, stock, mpn FROM products_product "
                      "WHERE code = '005-334'") == (Decimal("66.00"), Decimal("232.32"), "store", None, 0,
                                                    "MPE-5501-ACAAB-US")


def test_salud_referencia_de_la_ultima_corrida_ok(conn):
    carga = Carga(conn, ahora=lambda: T0)
    assert carga.referencia("004", ["004-12345"]) is None  # B1
    run_id = carga.iniciar_corrida(T0)
    carga.cargar_tienda(T0, [r()])
    carga.cerrar_estado(run_id, {"004": {"status": "ok", "products": 1}}, ["004"])
    ref = carga.referencia("004", ["004-12345", "004-otro"])
    assert ref.productos == 1 and ref.precios_usd == {"004-12345": Decimal("231.00")}


def test_homologar_e1_e2_en_postgres_real(conn):
    """homologacion-productos E1, E2, R10: crea el grupo, respeta `group_locked` y disuelve el que queda con uno."""
    carga = Carga(conn, ahora=lambda: T0)
    carga.cargar_tienda(T0, [r(mpn="WDS100T3B0E"), r(pid="2", mpn="OTRO-12345")])
    carga.cargar_tienda(T0, [r(pid="9", store="005", mpn="WDS100T3B0E"), r(pid="8", store="005", mpn="OTRO-12345")])
    conn.execute("UPDATE products_product SET group_locked = true WHERE code = '005-8'")
    conn.commit()
    assert homologar(conn, T0) == {"mpn": 2, "groups_new": 1, "groups_deleted": 0, "price_alarms": 0}
    conn.commit()
    grupo, mpn, nombre = _uno(conn, "SELECT id, mpn, name FROM products_productgroup")
    assert (mpn, nombre) == ("wds100t3b0e", "P")
    with conn.cursor() as cur:
        cur.execute("SELECT code, group_id, group_source FROM products_product ORDER BY code")
        assert cur.fetchall() == [("004-12345", grupo, "mpn"), ("004-2", None, None), ("005-8", None, None),
                                  ("005-9", grupo, "mpn")]
        cur.execute("UPDATE products_product SET mpn = 'CAMBIADO-999' WHERE code = '005-9'")
    conn.commit()
    assert homologar(conn, T0)["groups_deleted"] == 1
    conn.commit()
    assert _uno(conn, "SELECT count(*) FROM products_productgroup")[0] == 0
