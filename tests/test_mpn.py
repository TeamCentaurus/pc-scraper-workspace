"""MPN por tienda (spec mpn-producto: E2–E4, B1–B3, R2–R4). Sin red."""

import logging
from datetime import datetime, timezone
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from pc_scraper.parsers.mpn import extraer_mpn, validar_mpn
from pc_scraper.registro import normalizar_registro
from pc_scraper.scrapers.cscomputer import ComputerShopperScraper
from pc_scraper.scrapers.impacto import ImpactoScraper
from pc_scraper.scrapers.memorykings import MemoryKingsScraper

FIXTURES = Path(__file__).parent / "fixtures"
T0 = datetime(2026, 12, 20, 11, 0, tzinfo=timezone.utc)


def _html(tienda):
    return (FIXTURES / tienda / "listado-2026-12-16.html").read_text(encoding="utf-8")


def _registro(store, crudo):
    base = {"id_producto": "1", "link": "https://x/1", "precio": "$ 10,00 (S/ 37,50)", "marca": "ASUS"}
    return normalizar_registro({**base, **crudo}, store_code=store, category="Laptops", scraped_at=T0)


def test_e2_computershopper_mpn_del_nombre_pn():
    prods = list(ComputerShopperScraper()._extract_products(BeautifulSoup(_html("computershopper"), "html.parser"), 1))
    regs = [_registro("002", {"nombre": p["nombre"], "id_producto": p["id_producto"]}) for p in prods]
    mpns = {r.mpn for r in regs}
    assert "PS-TPT-1200FNFAGG-3" in mpns and "PS-TPD-1200FNF" in mpns
    con_pn = [r for r, p in zip(regs, prods) if "(PN:" in p["nombre"]]
    assert len(con_pn) == 8 and all(r.mpn and "PN:" not in r.mpn for r in con_pn)
    assert [r.mpn for r in regs if r not in con_pn] == [None] * 4  # sin `(PN:...)` -> NULL
    assert "SRP-FGX751-A5A32SFW" in mpns  # espacio final recortado (R2)


def test_e3_impacto_mpn_del_parentesis_del_nombre():
    prods = ImpactoScraper().extract_products_from_html(_html("impacto"))
    ryzen = next(p for p in prods if "(100-100000263BOX)" in p["nombre"])
    assert _registro("004", {"nombre": ryzen["nombre"]}).mpn == "100-100000263BOX"


def test_e4_memorykings_y_cgs_sin_mpn_y_codigo_interno_no_se_usa():
    prods = list(MemoryKingsScraper()._extract_products(BeautifulSoup(_html("memorykings"), "html.parser")))
    assert prods and all("mpn" not in p for p in prods)
    r = _registro("003", {"nombre": prods[0]["nombre"] + " (ABCDE-12345)", "id_producto": prods[0]["id_producto"]})
    assert r.mpn is None  # ni el paréntesis ni "Código interno" son MPN en esa tienda (D3)
    assert _registro("001", {"nombre": "Mouse X (ABCDE-12345)"}).mpn is None


@pytest.mark.parametrize("nombre", ["Fuente (2 unidades)", "Mouse (OEM)", "Cable (USB)", "Sin paréntesis"])
def test_b1_parentesis_que_no_son_mpn(nombre):
    assert extraer_mpn("004", nombre) is None


def test_b2_dos_parentesis_se_usa_el_ultimo_valido():
    assert extraer_mpn("004", "CPU (Boxed) AMD (100-100000263BOX) AM4 (2 unidades)") is None  # el último no es MPN
    assert extraer_mpn("004", "CPU (Boxed) AMD AM4 (100-100000263BOX)") == "100-100000263BOX"
    assert extraer_mpn("002", "Fuente (80 PLUS) (PN:PS-TPD-1200FNF)") == "PS-TPD-1200FNF"


def test_b3_mpn_de_mas_de_80_caracteres_es_none_y_avisa(caplog):
    largo = "A1-" + "B" * 80
    with caplog.at_level(logging.WARNING):
        assert extraer_mpn("004", f"X ({largo})", code="004-1") is None
    assert "004-1" in caplog.text and "NULL" in caplog.text


def test_r2_valor_crudo_solo_recortado_y_r4_minimo():
    assert validar_mpn("  ps-tpt\xa0 ") is None  # espacios internos
    assert validar_mpn("\xa0bx8071512700KF ") == "bx8071512700KF"
    assert validar_mpn("A-1") is None  # < 5 alfanuméricos
    assert validar_mpn(None) is None and validar_mpn("") is None


def test_mpn_publicado_por_la_tienda_manda_sobre_el_nombre():
    assert extraer_mpn("004", "X (ZZZZZ-99999)", "100-100000263BOX") == "100-100000263BOX"
    assert extraer_mpn("004", "X (ZZZZZ-99999)", "x") is None
