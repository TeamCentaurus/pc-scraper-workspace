"""Impacto por su buscador (spec scraper/stock R1, R6, R7, E4, B4, D1; SC-010b). Sin red.

`impacto/typesense-fuentes.json` es la respuesta real del buscador (2026-12-21) recortada a 10 productos. El JavaScript,
el HTML y la configuración de estos tests son sintéticos, con una clave inventada.
"""

import json
import logging
import re
from decimal import Decimal
from pathlib import Path

import pytest
import requests
from bs4 import BeautifulSoup

from pc_scraper.parsers.impacto import (CAMPOS, ErrorImpacto, a_crudo, filtro_de_url, leer_config_buscador, leer_tasa,
                                        precio_vigente, primera_imagen, url_chunk_busqueda)
from pc_scraper.parsers.typesense import documentos
from pc_scraper.scrapers.impacto import URL_CONFIGURACION, ImpactoScraper

FIXTURES = Path(__file__).parent / "fixtures" / "impacto"
RESPUESTA = json.loads((FIXTURES / "typesense-fuentes.json").read_text(encoding="utf-8"))
DOCS = {d["min_code"]: d for d in documentos(RESPUESTA)}
URL = "https://www.impacto.com.pe/search?category=FUENTES+DE+PODER"
CLAVE = "claveInventada123"
HTML = ('<script src="/_next/static/chunks/1517-abc.js"></script>'
        '<script src="/_next/static/chunks/app/(routes)/search/page-0a1b2c.js" async=""></script>')
JS = (f'let z="store_catalog",B={{apiKey:"{CLAVE}",nodes:[{{host:"abc-1.a1.typesense.net",port:"443",'
      'protocol:"https"}]}')
AHORA = 1_800_000_000
TASA = Decimal("3.5")


class Resp:
    def __init__(self, texto="", datos=None, status=200):
        self.text, self.datos, self.status = texto, datos, status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(f"HTTP {self.status}")

    def json(self):
        return self.datos


class Sesion:
    def __init__(self, paginas=None, js=JS, config=None):
        self.paginas = paginas if paginas is not None else [RESPUESTA]
        self.js, self.config = js, {"exchange_rate": "3.5", "igv": 0.18} if config is None else config
        self.llamadas = []

    def get(self, url, **kw):
        assert kw["timeout"]
        self.llamadas.append((url, kw))
        if url == URL_CONFIGURACION:
            return Resp(datos=self.config)
        if url.endswith(".js"):
            return Resp(texto=self.js)
        if "typesense.net" in url:
            return Resp(datos=self.paginas[kw["params"]["page"] - 1])
        return Resp(texto=HTML)


def _scraper(sesion):
    pausas = []
    return ImpactoScraper(session=sesion, dormir=pausas.append, reloj=lambda: AHORA), pausas


def test_el_code_es_el_mismo_que_el_de_la_tarjeta():
    """`CÓD:` de la tarjeta = `min_code` a 6 dígitos: igual que lo que se leía del HTML."""
    soup = BeautifulSoup((FIXTURES / "listado-2026-12-16.html").read_text(encoding="utf-8"), "html.parser")
    del_html = [t.get_text().replace("CÓD:", "").strip() for t in soup.find_all("span", string=re.compile("CÓD:"))]
    assert len(del_html) == 12 and all(re.fullmatch(r"\d{6}", c) for c in del_html)
    assert a_crudo(DOCS["020130"], TASA, AHORA)["id_producto"] == "020130"
    assert a_crudo({"min_code": 13087}, TASA, AHORA)["id_producto"] == "013087"
    assert a_crudo({}, TASA, AHORA)["id_producto"] is None  # sin código no se inventa "000000"


def test_registro_crudo_de_un_producto_real():
    c = a_crudo(DOCS["020130"], TASA, AHORA)
    assert c["precio"] == "$ 37.00 (S/ 129.50)" and c["stock"] == 785 and c["mpn"] == "PS-G650-FT"
    assert c["marca"] == "GAMBYTE" and c["nombre"].startswith("FUENTE DE PODER GAMBYTE 650W")
    assert c["link"] == ("https://www.impacto.com.pe/producto/"
                         "fuente-de-poder-gambyte-g650w-ps-g650-ftcaja-atx-80-plus-white-no-modular")
    # la URL del bucket (la única de Impacto que admite el front), no el proxy `_next/image`
    assert c["imagen"].startswith("https://storage.googleapis.com/imagenesimpactoperu6/") and len(c["imagen"]) <= 300


def test_oferta_descuenta_como_la_tarjeta():
    assert a_crudo(DOCS["021375"], TASA, AHORA)["precio"] == "$ 52.50 (S/ 183.75)"  # 60.0 - 7.5


def test_soles_igual_que_la_web_con_el_caso_del_listado():
    assert a_crudo({"price_sale": 231.0}, TASA, AHORA)["precio"] == "$ 231.00 (S/ 808.50)"


@pytest.mark.parametrize("inicio,fin,esperado", [
    (0, 0, "90"), (AHORA - 1, AHORA + 1, "90"), (AHORA + 1, 0, "100"), (0, AHORA - 1, "100"), (AHORA + 1, AHORA + 9, "100"),
])
def test_ventana_de_la_oferta(inicio, fin, esperado):
    doc = {"price_sale": 100, "discount": 10, "offer_start_ts": inicio, "offer_end_ts": fin}
    assert precio_vigente(doc, AHORA) == Decimal(esperado)


@pytest.mark.parametrize("precio", [None, "", 0, "consultar"])
def test_sin_precio_no_hay_precio(precio):
    assert a_crudo({"min_code": "1", "price_sale": precio}, TASA, AHORA)["precio"] is None


def test_b4_sin_campo_stock_es_none():
    assert a_crudo({"min_code": "1"}, TASA, AHORA)["stock"] is None


def test_imagen_en_sus_formas():
    url = "https://storage.googleapis.com/imagenesimpactoperu6/a%20b.webp"
    assert primera_imagen([url]) == primera_imagen(json.dumps([url])) == primera_imagen(json.dumps(json.dumps([url]))) == url
    assert primera_imagen(f"{url},https://x/otra.webp") == url and primera_imagen("[]") is None
    assert primera_imagen(None) is None


def test_r7_nunca_se_pide_price_purchase_ni_hay_filtro_de_stock():
    sesion = Sesion()
    scraper, _ = _scraper(sesion)
    scraper.scrape_category(URL)
    params = sesion.llamadas[-1][1]["params"]
    assert params["include_fields"] == ",".join(CAMPOS) and "price_purchase" not in str(params)
    assert params["filter_by"] == "category_name:=`FUENTES DE PODER`"  # R6


def test_filtro_con_subcategoria_y_url_sin_categoria():
    url = "https://www.impacto.com.pe/search?category=ALMACENAMIENTO&subcategory=Discos+Duros+%28HDD%29"
    assert filtro_de_url(url) == "category_name:=`ALMACENAMIENTO` && subcategory_name:=`Discos Duros (HDD)`"
    with pytest.raises(ErrorImpacto):
        filtro_de_url("https://www.impacto.com.pe/search?q=x")


def test_d1_la_clave_sale_del_sitio_una_vez_y_va_solo_en_el_encabezado(caplog):
    sesion = Sesion()
    scraper, pausas = _scraper(sesion)
    with caplog.at_level(logging.DEBUG):
        a = scraper.scrape_category(URL)
        scraper.scrape_category(URL.replace("FUENTES+DE+PODER", "CASES"))
    assert len(a) == 10
    urls = [u for u, _ in sesion.llamadas]
    assert urls[0] == URL and urls[1].endswith("/search/page-0a1b2c.js") and urls[2] == URL_CONFIGURACION
    assert len(urls) == 5 and pausas == [2.0] * 4
    assert all(CLAVE not in u for u in urls) and CLAVE not in caplog.text
    assert [("headers" in kw) for _, kw in sesion.llamadas] == [False, False, False, True, True]
    assert sesion.llamadas[3][1]["headers"] == {"X-TYPESENSE-API-KEY": CLAVE}
    assert CLAVE not in repr(leer_config_buscador(JS))


def test_paginacion_hasta_found():
    docs = [{"document": {"min_code": str(i), "price_sale": 1}} for i in range(3)]
    sesion = Sesion(paginas=[{"found": 3, "hits": docs[:2]}, {"found": 3, "hits": docs[2:]}])
    scraper, _ = _scraper(sesion)
    assert [p["id_producto"] for p in scraper.scrape_category(URL)] == ["000000", "000001", "000002"]


@pytest.mark.parametrize("sesion", [
    Sesion(js="sin nada"), Sesion(js=JS.replace("typesense.net", "otro.com")), Sesion(config={}),
    Sesion(config={"exchange_rate": 0}), Sesion(paginas=[{"message": "error"}]),
])
def test_cambios_del_sitio_son_error_de_la_tienda(sesion):
    scraper, _ = _scraper(sesion)
    with pytest.raises(ErrorImpacto):
        scraper.scrape_category(URL)


def test_sin_configuracion_no_se_reintenta_en_cada_categoria():
    sesion = Sesion(config={})
    scraper, _ = _scraper(sesion)
    for _ in range(2):
        with pytest.raises(ErrorImpacto):
            scraper.scrape_category(URL)
    assert len(sesion.llamadas) == 3


def test_html_sin_el_javascript_de_busqueda_y_tasa():
    with pytest.raises(ErrorImpacto):
        url_chunk_busqueda("<html></html>")
    assert leer_tasa({"exchange_rate": "3.52"}) == Decimal("3.52")
