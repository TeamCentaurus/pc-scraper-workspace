"""Stock por producto (spec scraper/stock: E1–E6, B1–B4, R2–R5, R7). Sin red, con los fixtures de `tests/fixtures/`."""

import json
import logging
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from pc_scraper.parsers.impacto import a_crudo
from pc_scraper.parsers.stock import parsear_stock, stock_desde_valor
from pc_scraper.parsers.typesense import campos_permitidos, documentos
from pc_scraper.registro import RegistroDescartado, normalizar_registro, normalizar_tienda
from pc_scraper.scrapers.cgscomputer import CGSComputerScraper
from pc_scraper.scrapers.cscomputer import ComputerShopperScraper
from pc_scraper.scrapers.memorykings import MemoryKingsScraper

FIXTURES = Path(__file__).parent / "fixtures"
T0 = datetime(2026, 12, 20, 11, 0, tzinfo=timezone.utc)


def _html(tienda):
    return (FIXTURES / tienda / "listado-2026-12-16.html").read_text(encoding="utf-8")


def test_e1_cgs_stock_de_la_tarjeta():
    prods = CGSComputerScraper().extract_products_from_html(_html("cgscomputer"))
    stocks = [p["stock"] for p in prods]
    assert 2 in stocks and 10 in stocks  # `Stock: 2 Und` y `Stock: +10 Unds`
    assert all(isinstance(s, int) and s >= 0 for s in stocks)
    assert sum(1 for s in stocks if s == 10) == 5  # los 5 `+10` del fixture


def test_e2_computershopper_stock_y_marca_no_se_confunden():
    prods = list(ComputerShopperScraper()._extract_products(BeautifulSoup(_html("computershopper"), "html.parser"), 1))
    assert len(prods) == 12
    assert all(p["stock"] == 20 for p in prods)  # `Stock: >20` en todo el fixture
    assert prods[0]["marca"] != "Sin marca" and "Stock" not in prods[0]["marca"] and ">" not in prods[0]["marca"]
    assert any(p["marca"] == "GIGABYTE" for p in prods)


def test_e3_memorykings_stock():
    prods = list(MemoryKingsScraper()._extract_products(BeautifulSoup(_html("memorykings"), "html.parser")))
    stocks = [p["stock"] for p in prods]
    assert len(prods) == 83 and all(isinstance(s, int) for s in stocks)
    assert 10 in stocks  # `Stock: > 10`
    assert 2 in stocks and 5 in stocks and 4 in stocks  # `Stock: <b>2</b>`...


def test_e4_impacto_typesense_lee_stock_y_no_price_purchase():
    respuesta = json.loads((FIXTURES / "impacto" / "typesense-fuentes.json").read_text(encoding="utf-8"))
    campos = {d["min_code"]: campos_permitidos(d) for d in documentos(respuesta)}
    assert campos["020130"] == {"stock": 785, "mpn": "PS-G650-FT"}
    assert all(isinstance(c["stock"], int) for c in campos.values())
    # R7: aunque la respuesta lo trajera, nunca sale en los campos ni en el registro
    doc = {**next(documentos(respuesta)), "price_purchase": 123.45}
    crudo = a_crudo(doc, Decimal("3.5"), 1_800_000_000)
    registro = normalizar_registro(crudo, store_code="004", category="Fuentes de poder", scraped_at=T0)
    for salida in (campos_permitidos(doc), crudo, registro):
        assert "price_purchase" not in repr(salida) and "123.45" not in repr(salida)
    assert registro.stock == 785
    assert list(documentos({"results": [{"hits": [{"document": {"stock": 1}}]}]}))[0]["stock"] == 1  # multi_search


@pytest.mark.parametrize("texto", ["Agotado", "Sin stock", "Stock: Sin stock", "No disponible", "Stock: 0"])
def test_e5_agotado_es_cero(texto):
    assert parsear_stock(texto) == 0


def test_e5_agotado_en_cada_tienda_con_html_minimo():
    cgs = CGSComputerScraper().extract_products_from_html(
        '<div class="product-inner"><div class="product-card">Agotado</div><div class="product-name">'
        '<a href="/p/1">Mouse</a></div><div class="product-links"><a data-id-product="9"></a></div></div>')
    assert cgs[0]["stock"] == 0
    cs = list(ComputerShopperScraper()._extract_products(BeautifulSoup(
        '<article class="product-miniature js-product-miniature" data-id-product="1"><div class="product-container '
        'product-style"><h5 class="product-name">X</h5><div class="first-prices"><span class="stock-mini">'
        'Stock: Agotado</span></div></div></article>', "html.parser"), 1))
    assert cs[0]["stock"] == 0
    mk = list(MemoryKingsScraper()._extract_products(BeautifulSoup(
        '<ul class="products flex grid-1-4 grid-1-2-m grid-1-1-s pt-2"><li><div><a href="/p/1"></a>'
        '<div class="title">X</div><div class="price">$ 1.00 ó S/ 3.00</div><div class="stock">Sin stock</div>'
        '<div class="code">Código interno: <b>1</b></div></div></li></ul>', "html.parser")))
    assert mk[0]["stock"] == 0


def _crudo(i, stock):
    return {"id_producto": str(i), "nombre": f"Producto {i}", "precio": "$ 10,00 (S/ 37,50)", "link": f"https://x/{i}",
            "marca": "ASUS", "stock": stock}


def test_e6_aviso_por_tienda_sin_marca_de_stock(caplog):
    item = {"name": "x", "canonical": "Laptops"}
    crudos = [(item, _crudo(i, None if i < 2 else 5)) for i in range(12)]
    with caplog.at_level(logging.INFO):
        res = normalizar_tienda(crudos, store_code="002", scraped_at=T0)
    assert res.sin_stock_marca == 2
    assert "Computer Shopper: 2 de 12 productos sin marca de stock" in caplog.text
    assert [r.levelno for r in caplog.records if "sin marca de stock" in r.message] == [logging.INFO]


def test_b3_mas_de_la_mitad_sin_marca_sube_a_warning(caplog):
    item = {"name": "x", "canonical": "Laptops"}
    with caplog.at_level(logging.INFO):
        normalizar_tienda([(item, _crudo(i, None if i < 7 else 1)) for i in range(12)], store_code="002", scraped_at=T0)
    assert [r.levelno for r in caplog.records if "sin marca de stock" in r.message] == [logging.WARNING]


@pytest.mark.parametrize("texto,esperado", [
    ("Stock: 2 Und", 2), ("Stock: +10 Unds", 10), ("Stock: >20", 20), ("Stock: > 10", 10), ("Stock: 4", 4),
    ("Stock: 1 200", 1200), ("Stock: > 1,000", 1000), ("Stock: 1.200", 1200),   # B1
    ("Stock: -", None), ("Stock: consultar", None), ("Stock: -5", None), ("", None), (None, None),  # B2
    ("Disponible: 3", None),  # B3
])
def test_b1_b2_b3_formatos(texto, esperado):
    assert parsear_stock(texto) == esperado


def test_b4_impacto_sin_campo_stock_es_none():
    assert campos_permitidos({"specs_numero_de_parte": "ABC-12345"})["stock"] is None
    assert stock_desde_valor(-3) is None and stock_desde_valor("790") is None and stock_desde_valor(True) is None


def test_stock_negativo_en_el_crudo_nunca_llega_al_registro():
    item = _crudo(1, -4)
    assert normalizar_registro(item, store_code="002", category="Laptops", scraped_at=T0).stock is None
    with pytest.raises(RegistroDescartado):
        normalizar_registro({**item, "id_producto": ""}, store_code="002", category="Laptops", scraped_at=T0)
