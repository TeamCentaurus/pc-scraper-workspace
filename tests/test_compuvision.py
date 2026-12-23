"""CompuVision (spec tienda-compuvision E2–E4, B1–B4, R1, R2, R4–R7). Sin red.

`compuvision/ctg-009.json` es la respuesta real de la API (2026-12-21) recortada a 9 productos;
`compuvision/listado-ctg-009.html`, un recorte de la página de ese listado.
"""

import json
import logging
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
import requests
from conftest import FuenteFalsa, RepoFalso
from fake_pg import FakePg

from pc_scraper.cierre import ConfigCierre
from pc_scraper.corrida import EXIT_OK, ejecutar_corrida
from pc_scraper.parsers.compuvision import (ErrorCompuVision, a_crudo, ctg_y_sub, filtrar_sub, leer_tasa,
                                            soles_como_la_pagina)
from pc_scraper.registro import normalizar_tienda
from pc_scraper.scrapers.compuvision import URL_API, CompuVisionScraper

FIXTURES = Path(__file__).parent / "fixtures" / "compuvision"
PAGINA = (FIXTURES / "listado-ctg-009.html").read_text(encoding="utf-8")
API = (FIXTURES / "ctg-009.json").read_bytes()
T0 = datetime(2026, 12, 21, 11, 0, tzinfo=timezone.utc)
URL = "https://compuvisionperu.pe/CYM/shop-list-ctg.php?ctg=009"
ITEM = {"name": "Fuente de poder", "canonical": "Fuentes de poder", "url": URL}
TASA = Decimal("3.520")


class Resp:
    def __init__(self, contenido: bytes, status: int = 200):
        self.content, self.status = contenido, status
        self.text = contenido.decode("utf-8", errors="replace")

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(f"HTTP {self.status}")


class Sesion:
    def __init__(self, pagina=PAGINA, api=API, status_api=200):
        self.pagina, self.api, self.status_api, self.llamadas = pagina, api, status_api, []

    def get(self, url, **kw):
        assert kw["timeout"]
        self.llamadas.append(("GET", url))
        return Resp(self.pagina.encode("utf-8"))

    def post(self, url, data, **kw):
        assert url == URL_API and data["tipo"] == "pag-ctg" and kw["timeout"]
        self.llamadas.append(("POST", data["ctg"]))
        return Resp(self.api, self.status_api)


def _scraper(sesion=None):
    pausas = []
    return CompuVisionScraper(session=sesion or Sesion(), dormir=pausas.append), pausas


def _registros(item=ITEM, sesion=None):
    scraper, _ = _scraper(sesion)
    return normalizar_tienda([(item, c) for c in scraper.scrape_category(item)], store_code="005", scraped_at=T0)


def _por_code(res):
    return {r.code: r for r in res.registros}


def test_e2_producto_334_precios_soles_de_la_tienda_y_stock():
    r = _por_code(_registros())["005-334"]
    assert (r.price_usd, r.price_pen, r.price_usd_source) == (Decimal("66.00"), Decimal("232.32"), "store")
    assert r.fx_rate is None and r.fx_date is None  # R3: no se usa el TC del BCRP
    assert r.stock == 0 and r.store_name == "CompuVision" and r.brand == "Cooler Master"
    assert r.category == "Fuentes de poder" and r.mpn == "MPE-5501-ACAAB-US"
    assert r.link == "https://compuvisionperu.pe/CYM/shop-product-detail.php?prod=334"  # D2, D3
    assert r.image.startswith("https://compuvisionperu.pe/public/img/productos/") and r.image.endswith(".jpg")


def test_r5_stock_exacto():
    regs = _por_code(_registros())
    assert regs["005-3110"].stock == 32 and regs["005-1608"].stock == 1


def test_en_oferta_se_usa_el_precio_vigente_que_muestra_la_pagina():
    """§2 "precio vigente": con `is_ofert` la página muestra `precio_ofer` y tacha `precio` (❓ confirmar)."""
    r = _por_code(_registros())["005-4249"]  # precio 268.0000, precio_ofer 229.00
    assert (r.price_usd, r.price_pen) == (Decimal("229.00"), Decimal("806.08"))


@pytest.mark.parametrize("usd,tasa,soles", [
    ("66.0000", "3.520", "232.32"), ("10.0000", "3.3335", "33.34"),  # binario: 33.335000000000001
    ("1.0000", "2.675", "2.67"),  # binario: 2.67499...: como toFixed, hacia abajo
    ("1.0000", "3.125", "3.13"),  # empate exacto: toFixed sube
])
def test_d1_redondeo_igual_que_to_fixed(usd, tasa, soles):
    assert soles_como_la_pagina(Decimal(usd), Decimal(tasa)) == Decimal(soles)


def test_e3_sub_filtra_por_sub_cat():
    productos = [{"prod_id": "1", "sub_cat": "9"}, {"prod_id": "2", "sub_cat": "10"}, {"prod_id": "3", "sub_cat": 9}]
    assert ctg_y_sub("https://x/shop-list-ctg.php?ctg=003-044-004&sub=9") == ("003-044-004", "9")
    assert [p["prod_id"] for p in filtrar_sub(productos, "9")] == ["1", "3"]
    assert len(filtrar_sub(productos, None)) == 3


def test_r1_r2_una_llamada_por_categoria_con_pausa_de_2s():
    sesion = Sesion()
    scraper, pausas = _scraper(sesion)
    items = [{**ITEM, "url": f"{URL}&sub={s}"} for s in (43, 44)]
    a, b = (scraper.scrape_category(i) for i in items)
    assert sesion.llamadas == [("GET", items[0]["url"]), ("POST", "009")]  # página una vez, API una vez
    assert a and b and len(a) + len(b) == 9 and not {c["id_producto"] for c in a} & {c["id_producto"] for c in b}
    scraper.scrape_category({**ITEM, "url": URL.replace("009", "010")})
    assert sesion.llamadas[-1] == ("POST", "010") and pausas == [2.0, 2.0]


def test_r4_la_tasa_sale_de_la_pagina():
    assert leer_tasa(PAGINA) == TASA


@pytest.mark.parametrize("html", [
    "<html></html>", '<input id="tasa_cambio" value="">', '<input id="tasa_cambio" value="abc">',
    '<input id="tasa_cambio" value="1.9">', '<input id="tasa_cambio" value="6.01">',
    '<input id="tasa_cambio" value="NaN">',
])
def test_e4_r4_sin_tasa_valida_es_un_error_claro(html):
    sesion = Sesion(pagina=html)
    scraper, _ = _scraper(sesion)
    for _ in range(2):  # no se reintenta en el siguiente ítem
        with pytest.raises(ErrorCompuVision, match="tasa_cambio"):
            scraper.scrape_category(ITEM)
    assert sesion.llamadas == [("GET", URL)]


def test_e4_la_corrida_carga_las_demas_tiendas():
    scraper, _ = _scraper(Sesion(pagina="<html></html>"))
    otra = lambda item: [{"id_producto": "1", "nombre": "Laptop ASUS", "precio": "$ 1.00 S/ 3.50", "link": "https://computershopperu.com/1"}]
    cierre = ConfigCierre("http://i", "a", "http://r", "b")

    class Http:
        def post(self, url, **kw):
            r = requests.Response()
            r.status_code = 200
            return r

    db = FakePg()
    items = {"002": [ITEM], "005": [ITEM]}
    codigo = ejecutar_corrida(db, items, {"002": otra, "005": scraper.scrape_category}, FuenteFalsa(), cierre,
                              http=Http(), ahora=lambda: T0, espera_revalidate=0, repo_tc=RepoFalso())
    assert codigo == EXIT_OK and db.runs[0]["status"] == "partial"
    entrada = db.runs[0]["stores"]["005"]
    assert (entrada["status"], entrada["error"]) == ("error", "ErrorCompuVision")
    assert set(db.products) == {"002-1"}


def test_b1_nombre_sin_espacios_sobrantes():
    assert _por_code(_registros())["005-335"].name == "FUENTE 850W COOLER MASTER MWE 850 V2 80 PLUS GOLD MPE-8501-ACAAG-U2"


def test_b2_r6_precio_cero_se_descarta_y_se_cuenta(caplog):
    with caplog.at_level(logging.WARNING):
        res = _registros()
    assert "005-2954" not in _por_code(res) and res.descartados == 1 and len(res.registros) == 8
    assert "1 productos descartados" in caplog.text


@pytest.mark.parametrize("precio", ["", None, "0", "gratis"])
def test_b2_precio_vacio_o_invalido_queda_sin_precio(precio):
    assert a_crudo({"prod_id": "1", "precio": precio}, TASA)["precio"] is None


def test_b3_cod_esp_vacio_da_mpn_none_y_se_carga():
    regs = _por_code(_registros())
    assert regs["005-1904"].mpn is None
    assert regs["005-3110"].mpn is None  # "MAG A750BN PCIE5 III": con espacios no es MPN (mpn-producto R4)


def test_r7_los_agotados_se_cargan():
    assert any(r.stock == 0 for r in _registros().registros)


@pytest.mark.parametrize("cuerpo,status", [
    (b"<html>error</html>", 200), (b'{"res": false}', 200), (b"[1, 2]", 200), (b"[]", 500), (b"\xff\xfe", 200),
])
def test_b4_respuesta_que_no_es_la_lista_es_error_de_la_tienda(cuerpo, status):
    scraper, _ = _scraper(Sesion(api=cuerpo, status_api=status))
    with pytest.raises((ErrorCompuVision, requests.HTTPError)):
        scraper.scrape_category(ITEM)


def test_b4_bom_utf8_se_acepta():
    api = b"\xef\xbb\xbf" + json.dumps([{"prod_id": "1", "precio": "2"}]).encode()
    scraper, _ = _scraper(Sesion(api=api))
    assert scraper.scrape_category(ITEM)[0]["precio"] == "$ 2.00 (S/ 7.04)"
