"""Cada scraper entrega el texto que el parser necesita (HTML guardado, sin red).

Spec: ../compufinder-workspace/specs/moneda-usd.md (SC-002 / SC-003: E1-E4, B3). Fixtures capturados 2026-12-16.
"""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from pc_scraper.parsers.precios import TipoCambio, normalizar_precio
from pc_scraper.scrapers.cgscomputer import CGSComputerScraper
from pc_scraper.scrapers.cscomputer import ComputerShopperScraper
from pc_scraper.scrapers.impacto import ImpactoScraper
from pc_scraper.scrapers.memorykings import MemoryKingsScraper

FIXTURES = Path(__file__).parent / "fixtures"
HOY = date(2026, 12, 16)
TC = TipoCambio(Decimal("3.7520"), HOY)


def _html(tienda: str) -> str:
    return (FIXTURES / tienda / "listado-2026-12-16.html").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def computershopper():
    soup = BeautifulSoup(_html("computershopper"), "html.parser")
    return list(ComputerShopperScraper()._extract_products(soup, 1))


@pytest.fixture(scope="module")
def memorykings():
    soup = BeautifulSoup(_html("memorykings"), "html.parser")
    return list(MemoryKingsScraper()._extract_products(soup))


@pytest.fixture(scope="module")
def impacto():
    return ImpactoScraper().extract_products_from_html(_html("impacto"))


@pytest.fixture(scope="module")
def cgs():
    return CGSComputerScraper().extract_products_from_html(_html("cgscomputer"))


def test_e1_computershopper_extrae_y_normaliza(computershopper):
    assert len(computershopper) == 12
    primero = normalizar_precio(computershopper[0]["precio"])
    assert (primero.price_usd, primero.price_pen) == (Decimal("69.99"), Decimal("245.66"))
    for p in computershopper:
        r = normalizar_precio(p["precio"])
        assert r.price_usd_source == "store" and r.price_usd > 0 and r.price_pen > 0


def test_e2_memorykings_extrae_y_normaliza(memorykings):
    assert len(memorykings) == 83
    r = normalizar_precio(memorykings[0]["precio"])
    assert (r.price_usd, r.price_pen) == (Decimal("176.00"), Decimal("619.50"))
    for p in memorykings:
        assert normalizar_precio(p["precio"]).price_usd_source == "store"


def test_e3_impacto_conserva_el_usd_aparte(impacto):
    assert len(impacto) == 12
    assert impacto[0]["precio"] == "S/ 808.50"
    assert impacto[0]["precio_usd"] == "o $ 231.00"
    r = normalizar_precio(impacto[0]["precio"], texto_usd=impacto[0]["precio_usd"])
    assert (r.price_usd, r.price_pen, r.price_usd_source) == (Decimal("231.00"), Decimal("808.50"), "store")
    for p in impacto:
        r = normalizar_precio(p["precio"], texto_usd=p["precio_usd"])
        assert r.price_usd_source == "store" and r.fx_rate is None


def test_e4_cgs_extrae_y_calcula_fx(cgs):
    assert len(cgs) == 20
    assert len({p["id_producto"] for p in cgs}) == 20
    assert cgs[0]["precio"] == "S/. 1050.00"
    r = normalizar_precio(cgs[0]["precio"], tc=TC, hoy=HOY)
    assert (r.price_pen, r.price_usd, r.price_usd_source) == (Decimal("1050.00"), Decimal("279.85"), "fx")
    for p in cgs:
        r = normalizar_precio(p["precio"], tc=TC, hoy=HOY)
        assert r.price_usd_source == "fx" and r.fx_date == HOY


def test_b3_cgs_detalle_con_miles():
    # El detalle de CGS publica `S/. 1,050.00`.
    import re

    html = (FIXTURES / "cgscomputer" / "detalle-2026-12-16.html").read_text(encoding="utf-8")
    textos = re.findall(r"S/\.\s*[\d.,]+", BeautifulSoup(html, "html.parser").get_text(" "))
    assert any("1,050.00" in t for t in textos)
    r = normalizar_precio("S/. 1,050.00", tc=TC, hoy=HOY)
    assert r.price_pen == Decimal("1050.00")
