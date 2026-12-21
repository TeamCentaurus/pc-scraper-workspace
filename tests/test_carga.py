"""Carga a PostgreSQL con un doble en memoria (spec carga-scraper: E1–E5, E9, B2, B3, B6, R1–R3, R6–R9). Sin base real."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fake_pg import CheckViolation, FakePg

from pc_scraper.carga import (
    SQL_UPSERT_PRODUCTO,
    Carga,
    CorridaEnCurso,
    TiendaNoSembrada,
    ejecutar_carga,
)
from pc_scraper.parsers.precios import TipoCambioVencido
from pc_scraper.registro import RegistroNormalizado, TIENDAS, normalizar_tienda

T0 = datetime(2026, 12, 18, 11, 0, tzinfo=timezone.utc)
T1 = T0 + timedelta(days=1)


def r(store="004", pid="12345", usd="231.00", pen="808.50", at=T0, brand="ASUS", cat="Laptops", **kw):
    base = dict(store_code=store, store_product_id=pid, code=f"{store}-{pid}", store_name=TIENDAS[store],
                name="PRODUCTO", brand=brand, category=cat, link="https://x/p", price_pen=Decimal(pen),
                price_usd=Decimal(usd), price_usd_source="store", scraped_at=at)
    base.update(kw)
    return RegistroNormalizado(**base)


def carga(db=None, ahora=T0):
    db = db or FakePg()
    return db, Carga(db, ahora=lambda: ahora)


def test_e1_producto_nuevo_con_fk_y_una_fila_de_historial():
    db, c = carga()
    c.cargar_tienda(T0, [r()])
    p = db.products["004-12345"]
    assert p["company_id"] == db.companies["Impacto"] and p["brand_id"] == db.brands["ASUS"]
    assert p["category_id"] == db.categories["Laptops"] and p["datetime_scraper"] == T0
    assert len(db.prices) == 1 and len(db.stocks) == 1
    assert db.prices[0]["datetime_scraper"] == T0 == db.stocks[0]["datetime_scraper"]
    assert db.stocks[0]["stock"] is None  # D3


def test_e2_dia_siguiente_actualiza_producto_y_suma_historial():
    db, c = carga()
    c.cargar_tienda(T0, [r()])
    c.cargar_tienda(T1, [r(usd="220.00", pen="770.00", at=T1)])
    assert len(db.products) == 1 and db.products["004-12345"]["price_pen"] == Decimal("770.00")
    assert [p["price_pen"] for p in db.prices] == [Decimal("808.50"), Decimal("770.00")]
    assert len(db.stocks) == 2


def test_e3_group_id_y_group_locked_no_se_tocan():
    db, c = carga()
    c.cargar_tienda(T0, [r()])
    db.products["004-12345"].update(group_id=7, group_locked=True)
    c.cargar_tienda(T1, [r(pen="700.00", at=T1)])
    p = db.products["004-12345"]
    assert (p["group_id"], p["group_locked"]) == (7, True)
    assert p["price_pen"] == Decimal("700.00")
    for col in ("group_id", "group_locked", "slug"):  # slug: el catálogo lo pone un trigger
        assert col not in SQL_UPSERT_PRODUCTO


def test_r1_sin_ddl_ni_delete_ni_truncate():
    db, c = carga()
    c.cargar_tienda(T0, [r()])
    todo = " ".join(db.sql).upper()
    for prohibido in ("CREATE ", "ALTER ", "DROP ", "TRUNCATE", "DELETE "):
        assert prohibido not in todo


def test_e9_producto_que_no_aparece_hoy_no_se_borra_ni_se_toca():
    db, c = carga()
    c.cargar_tienda(T0, [r(), r(pid="999")])
    antes = dict(db.products["004-999"])
    c.cargar_tienda(T1, [r(at=T1)])
    assert db.products["004-999"] == antes and len(db.products) == 2


def test_r3_catalogos_se_reutilizan_y_la_company_debe_existir():
    db, c = carga()
    c.cargar_tienda(T0, [r(), r(pid="2", brand="MSI"), r(pid="3")])
    assert sorted(db.brands) == ["ASUS", "MSI"] and len(db.categories) == 1
    with pytest.raises(TiendaNoSembrada):
        Carga(FakePg(companies=())).cargar_tienda(T0, [r()])


def test_r2_exige_la_misma_hora_de_corrida():
    _, c = carga()
    with pytest.raises(ValueError, match="R2"):
        c.cargar_tienda(T0, [r(at=T1)])


def test_r3_no_mezcla_tiendas_ni_acepta_vacio():
    _, c = carga()
    with pytest.raises(ValueError):
        c.cargar_tienda(T0, [r(), r(store="001", pid="1")])
    with pytest.raises(ValueError, match="R7"):
        c.cargar_tienda(T0, [])


def test_b3_check_fx_rechaza_la_fila_y_la_tienda_hace_rollback():
    db, c = carga()
    malo = r(store="001", pid="1", price_usd_source="fx")  # fx sin fx_rate/fx_date
    with pytest.raises(CheckViolation):
        c.cargar_tienda(T0, [r(store="001", pid="0"), malo])
    assert db.products == {} and db.prices == [] and db.stocks == [] and db.rollbacks == 1


def producto(store, n=2):
    return lambda: [r(store=store, pid=str(i)) for i in range(n)]


def test_e4_cgs_falla_a_mitad_y_las_otras_3_cargan_partial():
    db = FakePg()
    db.fail_when = lambda sql, p: RuntimeError("boom") if "INTO products_price" in sql and p[0] == "001-1" else None
    db, c = carga(db)
    res = ejecutar_carga(c, T0, {k: producto(k) for k in TIENDAS})
    assert res.status == "partial"
    assert res.stores["001"] == {"status": "error", "error": "RuntimeError"}
    assert all(res.stores[k]["status"] == "ok" and res.stores[k]["products"] == 2 for k in ("002", "003", "004"))
    assert not any(code.startswith("001-") for code in db.products)  # ni producto, ni price, ni stock de CGS
    assert not any(p["code"].startswith("001-") for p in db.prices + db.stocks)
    run = db.runs[0]
    assert run["status"] == "partial" and run["stores"]["001"]["status"] == "error" and run["loaded_at"] == T0


def test_r8_tienda_fx_con_tc_vencido_es_error_y_las_demas_cargan():
    def cgs():
        raise TipoCambioVencido("TC viejo")

    db, c = carga()
    res = ejecutar_carga(c, T0, {"001": cgs, "002": producto("002"), "003": producto("003"), "004": producto("004")})
    assert res.status == "partial" and res.stores["001"]["error"] == "TipoCambioVencido"


def test_r7_tienda_sin_productos_es_error():
    db, c = carga()
    res = ejecutar_carga(c, T0, {"004": lambda: []})
    assert res.stores["004"]["status"] == "error"


def test_e5_ninguna_tienda_carga_failed():
    db, c = carga()

    def roto():
        raise RuntimeError("x")

    res = ejecutar_carga(c, T0, {k: roto for k in TIENDAS})
    assert res.status == "failed" and db.products == {}
    assert db.runs[0]["status"] == "failed"


def test_r9_ok_si_cargaron_las_4():
    db, c = carga()
    res = ejecutar_carga(c, T0, {k: producto(k) for k in TIENDAS})
    assert res.status == "ok" and db.runs[0]["status"] == "ok"
    assert all(p["datetime_scraper"] == T0 for p in db.products.values())  # R2


def test_b6_segunda_corrida_con_otra_running_reciente_no_arranca():
    db, c = carga(ahora=T0 + timedelta(hours=1))
    c.iniciar_corrida(T0)
    with pytest.raises(CorridaEnCurso):
        c.iniciar_corrida(T0 + timedelta(hours=1))
    assert len(db.runs) == 1


def test_b6_running_de_mas_de_3_horas_se_marca_failed_y_se_sigue():
    db, c = carga(ahora=T0 + timedelta(hours=4))
    viejo = c.iniciar_corrida(T0)
    nuevo = c.iniciar_corrida(T0 + timedelta(hours=4))
    assert db.runs[viejo - 1]["status"] == "failed" and db.runs[nuevo - 1]["status"] == "running"


def test_b2_el_registro_duplicado_no_llega_a_la_carga_pero_el_upsert_es_idempotente():
    # R6 se resuelve en `normalizar_tienda`; aquí, un mismo code dos veces en la lista no duplica producto.
    db, c = carga()
    c.cargar_tienda(T0, [r(), r(usd="1.00")])
    assert len(db.products) == 1


def test_upsert_conserva_la_imagen_si_hoy_no_viene():
    db, c = carga()
    c.cargar_tienda(T0, [r(image="https://x/i.png")])
    c.cargar_tienda(T1, [r(image=None, at=T1)])
    assert db.products["004-12345"]["image"] == "https://x/i.png"
    c.cargar_tienda(T1 + timedelta(days=1), [r(image="https://x/nueva.png", at=T1 + timedelta(days=1))])
    assert db.products["004-12345"]["image"] == "https://x/nueva.png"


def test_b6_iniciar_corrida_toma_el_advisory_lock_antes_de_leer():
    db, c = carga()
    c.iniciar_corrida(T0)
    i_lock = next(i for i, s in enumerate(db.sql) if "pg_advisory_xact_lock" in s)
    i_select = next(i for i, s in enumerate(db.sql) if "FROM products_scraperun WHERE status" in s)
    assert i_lock < i_select


def test_ejecutar_carga_marca_failed_si_se_interrumpe_antes_de_cerrar_estado():
    db, c = carga()

    class Sigterm(BaseException):
        pass

    def interrumpida():
        raise Sigterm()

    with pytest.raises(Sigterm):
        ejecutar_carga(c, T0, {"004": interrumpida})
    assert db.runs[0]["status"] == "failed"


def test_ejecutar_carga_marca_failed_si_falla_la_base_al_guardar_stores():
    db, c = carga()

    def falla(sql, params):
        return RuntimeError("db caída") if "SET stores" in sql else None

    db.fail_when = falla
    with pytest.raises(RuntimeError):
        ejecutar_carga(c, T0, {k: producto(k) for k in TIENDAS})
    db.fail_when = None
    assert db.runs[0]["status"] == "failed"


def test_ejecutar_carga_esperadas_vacio_es_error():
    _, c = carga()
    with pytest.raises(ValueError):
        ejecutar_carga(c, T0, {}, esperadas=())


def test_integracion_normalizar_tienda_y_cargar_con_duplicados():
    crudo = {"id_producto": "77", "nombre": "KINGSTON FURY 16GB", "precio": "$ 60.00 ó S/ 210.00",
             "link": "https://x/p", "imagen": None, "marca": None}
    items = [({"name": "Memorias", "canonical": "Memorias RAM"}, crudo),
             ({"name": "Ofertas", "canonical": "Almacenamiento"}, dict(crudo))]  # mismo code en 2 categorías
    res = normalizar_tienda(items, store_code="003", scraped_at=T0)
    assert res.duplicados == 1
    db, c = carga()
    assert c.cargar_tienda(T0, res.registros) == 1
    p = db.products["003-77"]
    assert p["category_id"] == db.categories["Memorias RAM"] and p["brand_id"] == db.brands["Kingston"]
    assert len(db.prices) == 1 and len(db.stocks) == 1


def test_e7_stock_una_fila_por_producto_con_su_valor():
    """Spec scraper/stock E7 (con el doble en memoria; el real: `-m postgres`)."""
    db, c = carga()
    c.cargar_tienda(T0, [r(pid="1", stock=790), r(pid="2", stock=0), r(pid="3", stock=None)])
    assert {s["code"]: s["stock"] for s in db.stocks} == {"004-1": 790, "004-2": 0, "004-3": None}
    assert db.products["004-1"]["stock"] == 790 and db.products["004-2"]["stock"] == 0


def test_sc015_e7_mpn_se_escribe_y_se_sobrescribe_sin_tocar_columnas_del_backend():
    """Spec mpn-producto E7, R1: el upsert sobrescribe `mpn` (queda NULL si la tienda dejó de publicarlo)."""
    db, c = carga()
    c.cargar_tienda(T0, [r(mpn="PS-TPT-1200FNFAGG-3")])
    db.products["004-12345"].update(group_id=7, group_locked=True)
    assert db.products["004-12345"]["mpn"] == "PS-TPT-1200FNFAGG-3"
    c.cargar_tienda(T1, [r(at=T1, mpn=None)])
    p = db.products["004-12345"]
    assert p["mpn"] is None and p["group_id"] == 7 and p["group_locked"] is True
