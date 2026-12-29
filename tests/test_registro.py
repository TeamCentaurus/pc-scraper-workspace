"""Registro normalizado, marca y categoría (spec carga-scraper SC-004/SC-005: R1, R4–R7, E7, E8, B1, B2, B7). Sin red."""

import logging
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from pc_scraper.categorias import CATEGORIAS_CANONICAS, CategoriaInvalida, categoria_canonica
from pc_scraper.parsers.marcas import MARCA_GENERICA, inferir_marca, resolver_marca
from pc_scraper.parsers.precios import TipoCambio, TipoCambioAusente, TipoCambioVencido
from pc_scraper.registro import RegistroDescartado, SinPrecio, normalizar_registro, normalizar_tienda

AHORA = datetime(2026, 12, 18, 11, 0, tzinfo=timezone.utc)
HOY = date(2026, 12, 18)
TC = TipoCambio(Decimal("3.480"), date(2026, 12, 17))


def crudo(**kw):
    base = {"id_producto": "12345", "nombre": "ASUS TUF A15 (FA507NV-LP023W)", "precio": "S/ 808.50",
            "precio_usd": "o $ 231.00", "link": "https://www.impacto.com.pe/producto/x", "imagen": "https://x/i.png",
            "marca": "ASUS"}
    base.update(kw)
    return base


def reg(c=None, store="004", cat="Laptops", **kw):
    return normalizar_registro(c or crudo(), store_code=store, category=cat, scraped_at=AHORA, tc=TC, hoy=HOY, **kw)


def test_r1_code_tienda_guion_id():
    r = reg()
    assert r.code == "004-12345" and r.store_name == "Impacto" and r.scraped_at == AHORA
    assert r.price_usd == Decimal("231.00") and r.stock is None and r.discount is None


def test_r1_id_largo_descarta():
    with pytest.raises(RegistroDescartado):
        reg(crudo(id_producto="9" * 50))


@pytest.mark.parametrize("v", ["", None, "Sin ID", "Sin código", "  "])
def test_b1_id_vacio_o_centinela_se_descarta(v):
    with pytest.raises(RegistroDescartado, match="id_producto"):
        reg(crudo(id_producto=v))


def test_moneda_usd_b2_precio_invalido_descarta_pero_tc_vencido_propaga():
    with pytest.raises(RegistroDescartado):
        reg(crudo(precio="Sin precio", precio_usd="Sin precio"))
    viejo = TipoCambio(Decimal("3.48"), date(2026, 12, 1))
    with pytest.raises(TipoCambioVencido):
        normalizar_registro(crudo(precio="S/. 1050.00", precio_usd="Sin precio"), store_code="001", category="Laptops",
                            scraped_at=AHORA, tc=viejo, hoy=HOY)


def test_cgs_fx_lleva_tc():
    r = normalizar_registro(crudo(precio="S/. 1050.00", precio_usd="Sin precio"), store_code="001", category="Laptops",
                            scraped_at=AHORA, tc=TC, hoy=HOY)
    assert (r.price_usd_source, r.fx_rate, r.fx_date, r.price_usd) == ("fx", Decimal("3.4800"), TC.fecha, Decimal("301.72"))


def test_b7_nombre_largo_se_corta_e_imagen_larga_se_descarta(caplog):
    with caplog.at_level(logging.WARNING):
        r = reg(crudo(nombre="X" * 250, imagen="https://x/" + "a" * 300))
    assert len(r.name) == 200 and r.image is None
    assert "se corta" in caplog.text and "imagen" in caplog.text


def test_b7_link_demasiado_largo_descarta():
    with pytest.raises(RegistroDescartado):
        reg(crudo(link="https://x/" + "a" * 300))


def test_r4_centinelas_no_llegan_a_none_textuales():
    r = reg(crudo(imagen="Sin imagen"))
    assert r.image is None


def test_scraped_at_exige_zona():
    with pytest.raises(ValueError):
        normalizar_registro(crudo(), store_code="004", category="Laptops", scraped_at=datetime(2026, 12, 18))


def test_e7_memorykings_sin_marca_se_infiere_del_nombre():
    assert resolver_marca(None, "Kingston FURY Beast 16GB DDR5 6000MHz") == "Kingston"
    r = reg(crudo(marca=None, nombre="Kingston FURY Beast 16GB DDR5"), store="003", cat="Memorias RAM")
    assert r.brand == "Kingston"


def test_r4_marca_publicada_se_canoniza_y_gana():
    assert resolver_marca("GIGABYTE", "Placa MSI B650") == "Gigabyte"
    assert resolver_marca("Sin marca", "Placa MSI B650") == "MSI"
    assert resolver_marca("Marca Rara", "x") == "Marca Rara"


def test_r4_marca_mas_a_la_izquierda_y_alias_y_palabra_completa():
    assert inferir_marca("TARJETA DE VIDEO ASUS DUAL RTX 3050") == "ASUS"
    assert inferir_marca("PROCESADOR RYZEN 5 5600G") == "AMD"
    assert inferir_marca("SSD WD BLUE 1TB") == "Western Digital"
    assert inferir_marca("CASE CM MASTERBOX") == "Cooler Master"
    assert inferir_marca("CABLE HPDMI 2M") is None  # 'HP' dentro de otra palabra no cuenta


def test_d4_sin_marca_detectable_es_generico():
    assert resolver_marca(None, "CABLE UTP CAT6 3M") == MARCA_GENERICA == "Genérico"


def test_e8_categoria_canonica_declarada_en_config():
    assert categoria_canonica({"name": "Placas", "url": "u", "canonical": "Placas madre"}) == "Placas madre"
    assert categoria_canonica({"name": "x", "url": "u", "canonical": "placas madre"}) == "Placas madre"


@pytest.mark.parametrize("item", [{"name": "Placas", "url": "u"}, {"name": "x", "canonical": "Mainboards"}])
def test_r5_nunca_se_usa_el_nombre_de_la_tienda(item):
    with pytest.raises(CategoriaInvalida):
        categoria_canonica(item)


def test_d5_son_11_categorias():
    assert len(CATEGORIAS_CANONICAS) == 11 and "Placas madre" in CATEGORIAS_CANONICAS


def test_e8_producto_de_computershopper_queda_en_placas_madre():
    item = {"name": "Placas", "url": "https://computershopperu.com/categoria/32-placas-madre", "canonical": "Placas madre"}
    c = crudo(id_producto="40833", precio="$\xa069,99\xa0\xa0\xa0(S/\xa0245,66)", precio_usd=None, marca="GIGABYTE")
    res = normalizar_tienda([(item, c)], store_code="002", scraped_at=AHORA, tc=TC, hoy=HOY)
    assert res.registros[0].category == "Placas madre" and res.registros[0].code == "002-40833"


def test_r6_duplicado_gana_la_primera_con_aviso(caplog):
    a = {"name": "A", "canonical": "Procesadores"}
    b = {"name": "B", "canonical": "Laptops"}
    with caplog.at_level(logging.WARNING):
        res = normalizar_tienda([(a, crudo(precio="S/ 100.00", precio_usd="o $ 28.00")), (b, crudo())],
                                store_code="004", scraped_at=AHORA, tc=TC, hoy=HOY)
    assert len(res.registros) == 1 and res.duplicados == 1
    assert res.registros[0].category == "Procesadores" and res.registros[0].price_pen == Decimal("100.00")
    assert "primera aparición" in caplog.text


def test_r7_tienda_sin_productos_es_error():
    item = {"name": "A", "canonical": "Procesadores"}
    with pytest.raises(RegistroDescartado, match="R7"):
        normalizar_tienda([(item, crudo(id_producto=""))], store_code="004", scraped_at=AHORA, tc=TC, hoy=HOY)
    with pytest.raises(RegistroDescartado, match="R7"):
        normalizar_tienda([], store_code="004", scraped_at=AHORA)


def test_d4_cuenta_genericos_y_avisa(caplog):
    item = {"name": "A", "canonical": "Periféricos"}
    with caplog.at_level(logging.WARNING):
        res = normalizar_tienda([(item, crudo(marca=None, nombre="CABLE UTP 3M"))], store_code="004",
                                scraped_at=AHORA, tc=TC, hoy=HOY)
    assert res.genericos == 1 and "sin marca detectable" in caplog.text


def test_r5_categoria_invalida_en_la_config_aborta_la_tienda():
    # Error de configuración (no de un producto): se propaga y esa tienda queda `error`.
    with pytest.raises(CategoriaInvalida):
        normalizar_tienda([({"name": "Placas"}, crudo())], store_code="004", scraped_at=AHORA, tc=TC, hoy=HOY)


def test_r8_cgs_sin_tc_propaga_tipo_cambio_ausente_como_error_de_tienda():
    item = {"name": "A", "canonical": "Procesadores"}
    cgs = crudo(precio="S/. 1050.00", precio_usd="Sin precio")
    with pytest.raises(TipoCambioAusente):
        normalizar_tienda([(item, cgs)], store_code="001", scraped_at=AHORA, tc=None, hoy=HOY)


def test_r6_si_el_primero_se_descarta_entra_el_segundo():
    a = {"name": "A", "canonical": "Procesadores"}
    b = {"name": "B", "canonical": "Laptops"}
    res = normalizar_tienda([(a, crudo(precio="Sin precio", precio_usd=None)), (b, crudo())],
                            store_code="004", scraped_at=AHORA, tc=TC, hoy=HOY)
    assert len(res.registros) == 1 and res.descartados == 1 and res.duplicados == 0
    assert res.registros[0].category == "Laptops"


# --- SC-046: precios falsos (spec carga-scraper R5c, D8) ---


def test_sc046_e12_precio_falso_no_carga_avisa_y_el_resto_de_la_tienda_carga(caplog):
    item = {"name": "laptops", "canonical": "Laptops"}
    falso = crudo(id_producto="023186", precio="S/ 3499996.50", precio_usd="o $ 999999.00")
    with caplog.at_level(logging.WARNING):
        res = normalizar_tienda([(item, falso), (item, crudo())], store_code="004", scraped_at=AHORA)
    assert [r.code for r in res.registros] == ["004-12345"]
    assert (res.descartados, res.sin_precio) == (1, 1)  # cuenta para H3
    assert any("004-023186" in m and "999999.00" in m for m in caplog.messages)


@pytest.mark.parametrize("usd", ["2.00", "2.38", "999.00"])
def test_sc046_e13_precios_bajos_pero_reales_se_cargan(usd):
    assert reg(crudo(precio_usd=f"o $ {usd}")).price_usd == Decimal(usd)


@pytest.mark.parametrize("store", ["001", "002", "003", "004", "005"])
@pytest.mark.parametrize("usd,carga", [("0.99", False), ("1.00", True), ("49999.99", True), ("50000.00", False)])
def test_sc046_b9_limites_iguales_en_las_cinco_tiendas(store, usd, carga):
    c = crudo(precio_usd=f"o $ {usd}")
    if carga:
        assert reg(c, store=store).price_usd == Decimal(usd)
    else:
        with pytest.raises(SinPrecio, match=rf"{store}-12345: .*{usd}"):
            reg(c, store=store)


@pytest.mark.parametrize(
    "soles,usd",
    [
        ("3.00", None),  # US$ 0.86
        ("3.48", "1.00"),
        ("100000.00", "28735.63"),  # los soles pasan de 50000, el US$ calculado no
        ("174000.00", None),  # US$ 50000.00
    ],
)
def test_sc046_b10_tienda_solo_soles_se_filtra_por_el_usd_calculado(soles, usd):
    c = crudo(precio=f"S/. {soles}", precio_usd="Sin precio")
    if usd is None:
        with pytest.raises(SinPrecio):
            reg(c, store="001")
    else:
        r = reg(c, store="001")
        assert (r.price_usd, r.price_usd_source) == (Decimal(usd), "fx")
