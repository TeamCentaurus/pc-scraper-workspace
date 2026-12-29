"""El `de_urls.json` versionado (SC-001) y el descarte por título (spec carga-scraper R5b, E10, E11, B8, D7). Sin red."""

import logging
from datetime import datetime, timezone

import pytest

from pc_scraper.categorias import CategoriaInvalida, descartado_por_titulo, validar_item
from pc_scraper.config_corrida import DE_URLS_POR_DEFECTO, cargar_de_urls
from pc_scraper.parsers.compuvision import ctg_y_sub
from pc_scraper.registro import TIENDAS, RegistroDescartado, normalizar_tienda

T0 = datetime(2026, 12, 21, 11, 0, tzinfo=timezone.utc)
CONFIG = cargar_de_urls(DE_URLS_POR_DEFECTO)


def _item(tienda, trozo_url):
    return next(i for i in CONFIG[tienda] if trozo_url in i["url"])


MONITORES_MK = _item("003", "listados/191/monitores-24-pulgadas")
WEBCAMS_MK = _item("003", "listados/176/camaras-webcam")
WEBCAMS_IMPACTO = _item("004", "category=CAMARAS")


def _crudo(i, nombre):
    return {"id_producto": str(i), "nombre": nombre, "precio": "$ 10.00 S/ 37.50", "link": f"https://x/{i}"}


def test_sc001_el_archivo_versionado_define_las_5_tiendas():
    assert DE_URLS_POR_DEFECTO.name == "de_urls.json"
    assert set(CONFIG) == set(TIENDAS) == {"001", "002", "003", "004", "005"}
    for tienda, items in CONFIG.items():
        assert {i["canonical"] for i in items if isinstance(i["canonical"], str)} >= {"Procesadores", "Periféricos"}
        assert len({i["url"] for i in items}) == len(items), f"URL repetida en {tienda}"


def test_sc001_compuvision_son_13_categorias_distintas_de_la_api():
    assert len({ctg_y_sub(i["url"])[0] for i in CONFIG["005"]}) == 13


def test_e10_monitores_de_memorykings_descarta_proyectores_con_aviso(caplog):
    crudos = [(MONITORES_MK, _crudo(1, "Proyector Epson PowerLite")), (MONITORES_MK, _crudo(2, 'Monitor LG 24" IPS'))]
    with caplog.at_level(logging.WARNING):
        res = normalizar_tienda(crudos, store_code="003", scraped_at=T0)
    assert [r.code for r in res.registros] == ["003-2"] and res.filtrados == 1 and res.descartados == 0
    aviso = next(r.getMessage() for r in caplog.records if "R5b" in r.getMessage())
    assert "1 productos descartados por título" in aviso and "Proyector Epson PowerLite" in aviso


@pytest.mark.parametrize("item,tienda", [(WEBCAMS_MK, "003"), (WEBCAMS_IMPACTO, "004")])
def test_e11_webcams_descarta_camaras_de_seguridad(item, tienda):
    crudos = [(item, _crudo(1, "Cámara de seguridad IP Tapo")), (item, _crudo(2, "Webcam Logitech C920"))]
    res = normalizar_tienda(crudos, store_code=tienda, scraped_at=T0)
    assert [r.code for r in res.registros] == [f"{tienda}-2"] and res.filtrados == 1


@pytest.mark.parametrize("titulo,fuera", [
    ("TELEVISOR SAMSUNG 55 UHD", True), ("Smart TV Hisense 50", True), ("Pantalla de Señalización digital 43", True),
    ("Pantalla SENALIZACION DIGITAL 43", True), ("Monitor LG Smart TV 27\"", False),  # B8
    ("Soporte para TVS-1282 rack", False), ("LG UltraGear 27GS60F 27\"", False),
])
def test_r5b_b8_monitores(titulo, fuera):
    assert descartado_por_titulo(MONITORES_MK, titulo) is fuera


@pytest.mark.parametrize("titulo,fuera", [
    ("CAMARA FOTOGRAFICA CANON EOS", True), ("Drone DJI Mini 4", True), ("Cámara IP exterior", True),
    ("Cámara Web Teros TE-9070", False), ("Camara Logitech Brio 4K", False), ("Capturadora Elgato HD60", False),
])
def test_r5b_webcams_ante_la_duda_se_conserva(titulo, fuera):
    assert descartado_por_titulo(WEBCAMS_MK, titulo) is fuera


def test_r5b_el_filtro_no_alcanza_a_los_demas_perifericos():
    teclados = _item("003", "listados/182/teclados-gaming-usb")
    assert not descartado_por_titulo(teclados, "Teclado con camara de seguridad incluida")


def test_r5b_sin_descartes_que_queden_productos_es_error_de_la_tienda():
    with pytest.raises(RegistroDescartado, match="R7"):
        normalizar_tienda([(MONITORES_MK, _crudo(1, "Proyector X"))], store_code="003", scraped_at=T0)


def test_r5b_el_aviso_trae_como_maximo_5_ejemplos(caplog):
    crudos = [(MONITORES_MK, _crudo(i, f"Proyector numero{i}")) for i in range(8)]
    with caplog.at_level(logging.WARNING):
        normalizar_tienda([*crudos, (MONITORES_MK, _crudo(99, "Monitor"))], store_code="003", scraped_at=T0)
    aviso = next(r.getMessage() for r in caplog.records if "R5b" in r.getMessage())
    assert "8 productos" in aviso and "numero4" in aviso and "numero5" not in aviso


BASE = {"name": "x", "canonical": "Monitores"}


def test_r5b_regex_y_excepciones_sin_tildes():
    item = {**BASE, "descartar": {"regex": [r"señalizaci[oó]n"]}, "conservar": {"regex": [r"\bmonitor\b"]}}
    assert descartado_por_titulo(item, "SEÑALIZACIÓN 43") and not descartado_por_titulo(item, "Monitor señalización")
    assert not descartado_por_titulo(BASE, "Proyector")


@pytest.mark.parametrize("extra", [
    {"descartar": {}}, {"descartar": {"palabras": []}}, {"descartar": {"palabras": ["tv"], "regex": []}},
    {"descartar": {"palabras": "tv"}}, {"descartar": {"palabras": [""]}}, {"descartar": {"palbras": ["tv"]}},
    {"descartar": {"regex": ["(sin cerrar"]}}, {"descartar": {"palabras": ["tv"]}, "conservar": {}},
    {"conservar": {"palabras": ["monitor"]}},
])
def test_r5b_listas_vacias_o_regex_invalida_son_error_de_configuracion(extra):
    with pytest.raises(CategoriaInvalida):
        validar_item({**BASE, **extra})
