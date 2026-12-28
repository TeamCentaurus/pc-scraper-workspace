"""Diagnóstico por página, copias en S3 y corrida de solo diagnóstico (salud-y-reparacion R3, D4; SC-045).

Sin red: respuestas, navegador y S3 son dobles.
"""

import asyncio
import json
import logging
from datetime import date

import pytest
import requests
from conftest import FuenteFalsa, RepoFalso
from fake_pg import FakePg
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from pc_scraper import main as punto_de_entrada
from pc_scraper.copias import MAX_PAGINAS, Capturas, SubidorS3, subidor_desde_entorno
from pc_scraper.corrida import EXIT_FALLO, EXIT_OK, ejecutar_corrida
from pc_scraper.diagnostico import diagnosticar, url_segura
from pc_scraper.scrapers import cgscomputer
from pc_scraper.scrapers.cscomputer import ComputerShopperScraper
from pc_scraper.scrapers.memorykings import MemoryKingsScraper
from test_salud import AHORA, CIERRE, ITEM, CanalFalso, Http, crudo

HOY = date(2026, 12, 20)
BLOQUEO = "<html><head><title>Just a moment...</title></head><body>espera</body></html>"
CABECERAS = {"Server": "cloudflare", "CF-RAY": "abc-EWR", "cf-mitigated": "challenge", "Content-Type": "text/html",
             "Retry-After": "30", "Set-Cookie": "sesion=SECRETA"}


def respuesta(status, texto, url="https://x/c"):
    r = requests.Response()
    r.status_code, r._content, r.url = status, texto.encode("utf-8"), url
    r.headers.update(CABECERAS)
    return r


class S3Falso:
    def __init__(self, falla=False):
        self.objetos, self.falla = {}, falla

    def put_object(self, **kw):
        if self.falla:
            raise PermissionError("AccessDenied")
        self.objetos[kw["Key"]] = kw["Body"].decode("utf-8")


def con_capturas(scraper, codigo, resp):
    capturas = Capturas()
    scraper.al_descargar, scraper.al_fallar = capturas.receptor(codigo), capturas.receptor_fallo(codigo)

    def get(url, **kw):
        if isinstance(resp, Exception):
            raise resp
        return resp

    scraper.session.get = get
    return capturas


def archivos(capturas, codigo, tmp_path, **kw):
    s3 = S3Falso()
    capturas.escribir(codigo, tmp_path, HOY, subidor=SubidorS3("b", cliente=s3), **kw)
    return {k.rsplit("/", 1)[-1]: v for k, v in s3.objetos.items()}


# ---------------------------------------------------------------- diagnóstico (002, 003)
@pytest.mark.parametrize("clase,codigo", [(ComputerShopperScraper, "002"), (MemoryKingsScraper, "003")])
def test_r3_un_403_se_registra_sin_cookies_y_se_guarda_el_cuerpo(clase, codigo, tmp_path, caplog):
    scraper = clase()
    capturas = con_capturas(scraper, codigo, respuesta(403, BLOQUEO, "https://x/bloqueado?__cf_chl_tk=SECRETA"))
    leer = scraper.scrape_category if codigo == "002" else lambda i: scraper.scrape_listing(i["url"])
    assert list(leer({"url": "https://x/c"})) == []
    for esperado in (f"tienda='{codigo}'", "status=403", "Just a moment", "cloudflare", "abc-EWR", "challenge",
                     "retry-after", "url='https://x/c'", "https://x/bloqueado", f"bytes={len(BLOQUEO)}"):
        assert esperado in caplog.text
    assert "SECRETA" not in caplog.text
    guardados = archivos(capturas, codigo, tmp_path)
    assert guardados["fallo-1.html"] == BLOQUEO and "SECRETA" not in guardados["indice.json"]
    assert json.loads(guardados["indice.json"])[0]["archivo"] == "fallo-1.html"


@pytest.mark.parametrize("clase,codigo", [(ComputerShopperScraper, "002"), (MemoryKingsScraper, "003")])
def test_r3_200_sin_productos_se_registra_y_se_guarda_una_sola_vez(clase, codigo, tmp_path, caplog):
    scraper = clase()
    capturas = con_capturas(scraper, codigo, respuesta(200, "<html><title>Otro diseño</title></html>"))
    leer = scraper.scrape_category if codigo == "002" else lambda i: scraper.scrape_listing(i["url"])
    assert list(leer({"url": "https://x/c"})) == []
    assert "sin_productos" in caplog.text and "status=200" in caplog.text and "Otro diseño" in caplog.text
    assert sorted(archivos(capturas, codigo, tmp_path)) == ["fallo-1.html", "indice.json"]


def test_r3_sin_respuesta_deja_rastro_sin_archivo(tmp_path, caplog):
    scraper = ComputerShopperScraper()
    capturas = con_capturas(scraper, "002", requests.ConnectTimeout("tarde"))
    assert list(scraper.scrape_category({"url": "https://x/c"})) == []
    assert "motivo='ConnectTimeout'" in caplog.text and capturas.hay_fallos("002")
    assert list(archivos(capturas, "002", tmp_path)) == ["indice.json"]


def test_fin_de_paginacion_de_computer_shopper_no_cuenta_como_fallo(caplog):
    caplog.set_level(logging.INFO)
    scraper = ComputerShopperScraper()
    capturas = con_capturas(scraper, "002", None)
    paginas = {"https://x/c": "con", "https://x/c?page=2": "sin"}
    scraper.session.get = lambda url, **kw: respuesta(200, paginas[url], url)
    scraper._extract_products = lambda soup, n: iter([{"id_producto": "1"}] if n == 1 else [])
    assert len(list(scraper.scrape_category({"url": "https://x/c"}))) == 1
    assert "fin_de_paginacion" in caplog.text and not capturas.hay_fallos("002")


def test_url_segura_quita_usuario_fragmento_y_parametros_ajenos():
    assert url_segura("https://u:p@x.pe/a?page=2&token=abc#f", "https://x.pe/a?page=2") == "https://x.pe/a?page=2&token=***"
    info = diagnosticar("002", "https://x.pe", "m", cabeceras={"cookie": "z", "authorization": "z"})
    assert info["cabeceras"] == {} and info["titulo"] is None and info["bytes"] is None


# ---------------------------------------------------------------- CGS (Playwright simulado)
class Navegador:
    """Hace de playwright, navegador, contexto, página y locator a la vez."""

    def __init__(self, goto, html=BLOQUEO, visibles=False):
        self._goto, self._html, self._visibles = goto, html, visibles
        self.chromium, self.url, self.first = self, "about:blank", self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def launch(self, **kw):
        return self

    async def new_context(self):
        return self

    async def new_page(self):
        return self

    async def close(self):
        pass

    async def goto(self, url, **kw):
        if isinstance(self._goto, Exception):
            raise self._goto
        self.url = url
        return self._goto

    def locator(self, selector):
        return self

    async def wait_for(self, **kw):
        if not self._visibles:
            raise PlaywrightTimeoutError("5000ms")

    async def count(self):
        return 0

    async def content(self):
        return self._html


class RespuestaNavegador:
    def __init__(self, status):
        self.status, self.headers = status, {k.lower(): v for k, v in CABECERAS.items()}


def cgs(monkeypatch, navegador):
    monkeypatch.setattr(cgscomputer, "async_playwright", lambda: navegador)
    scraper, capturas = cgscomputer.CGSComputerScraper(), Capturas()
    scraper.al_descargar, scraper.al_fallar = capturas.receptor("001"), capturas.receptor_fallo("001")
    return scraper, capturas


def test_r3_cgs_usa_la_respuesta_de_goto_y_guarda_la_pagina(monkeypatch, tmp_path, caplog):
    scraper, capturas = cgs(monkeypatch, Navegador(RespuestaNavegador(403)))
    assert asyncio.run(scraper.scrape_category({"url": "https://x/c"})) == []
    for esperado in ("tienda='001'", "status=403", "challenge", "Just a moment", "tarjetas_en_html=0"):
        assert esperado in caplog.text
    assert "SECRETA" not in caplog.text
    assert archivos(capturas, "001", tmp_path)["fallo-1.html"] == BLOQUEO


def test_r3_cgs_con_timeout_en_goto_deja_rastro_y_sigue_fallando(monkeypatch, caplog):
    scraper, capturas = cgs(monkeypatch, Navegador(PlaywrightTimeoutError("30000ms")))
    with pytest.raises(PlaywrightTimeoutError):
        asyncio.run(scraper.scrape_category({"url": "https://x/c"}))
    assert "motivo='TimeoutError'" in caplog.text and capturas.hay_fallos("001")


def test_r3_cgs_tarjetas_visibles_sin_productos_extraidos(monkeypatch, caplog):
    scraper, capturas = cgs(monkeypatch, Navegador(RespuestaNavegador(200), "<html></html>", visibles=True))
    assert asyncio.run(scraper.scrape_category({"url": "https://x/c"})) == []
    assert "sin_productos" in caplog.text and capturas.hay_fallos("001")


# ---------------------------------------------------------------- copias y S3
def test_r3_la_pagina_que_fallo_entra_aunque_haya_5_antes(tmp_path):
    capturas = Capturas()
    for i in range(8):
        capturas.receptor("002")(f"ok-{i}", "html")
    capturas.receptor_fallo("002")("mala", "html", {"motivo": "error_http"})
    guardados = archivos(capturas, "002", tmp_path)
    assert guardados.pop("indice.json") and guardados["fallo-1.html"] == "mala" and len(guardados) == MAX_PAGINAS


def test_d4_clave_con_prefijo_fecha_tienda_y_hora(tmp_path):
    s3, capturas = S3Falso(), Capturas()
    capturas.receptor("002")("a", "html")
    ruta = capturas.escribir("002", tmp_path, HOY, subidor=SubidorS3("b", "/diag/", s3), marca="110000Z")
    assert ruta == "snapshots/2026-12-20/computer-shopper/"
    assert list(s3.objetos) == ["diag/snapshots/2026-12-20/computer-shopper/110000Z/pagina-1.html"]


def test_d4_sube_aunque_el_disco_falle(tmp_path):
    archivo, s3, capturas = tmp_path / "x", S3Falso(), Capturas()
    archivo.write_text("x")
    capturas.receptor("002")("a", "html")
    assert capturas.escribir("002", archivo, HOY, subidor=SubidorS3("b", cliente=s3)) and len(s3.objetos) == 1


def test_d4_variables_de_entorno():
    assert subidor_desde_entorno({}) is None and subidor_desde_entorno({"SNAPSHOTS_PREFIX": "p"}) is None
    s = subidor_desde_entorno({"SNAPSHOTS_BUCKET": "b", "SNAPSHOTS_PREFIX": "p/"})
    assert (s.bucket, s.prefijo) == ("b", "p")


def correr(tmp_path, scraper_de, subidor):
    db, capturas = FakePg(), Capturas()
    codigo = ejecutar_corrida(db, {"002": [ITEM]}, {"002": scraper_de(capturas)}, FuenteFalsa(), CIERRE, http=Http(),
                              ahora=lambda: AHORA, espera_revalidate=0, repo_tc=RepoFalso(), capturas=capturas,
                              dir_copias=tmp_path, canal=CanalFalso(), subidor=subidor)
    return codigo, db


def test_d4_un_fallo_de_s3_no_tumba_la_corrida(tmp_path, caplog):
    def scraper(capturas):
        capturas.receptor("002")("<html></html>", "html")
        return lambda item: []

    codigo, db = correr(tmp_path, scraper, SubidorS3("b", cliente=S3Falso(falla=True)))
    assert codigo == EXIT_FALLO and db.runs[0]["status"] == "failed"  # por 0 productos, no por S3
    assert db.runs[0]["stores"]["002"]["snapshot"] and "PermissionError" in caplog.text
    assert (tmp_path / "2026-12-20" / "computer-shopper" / "pagina-1.html").exists()


def test_r3_tienda_sana_con_una_categoria_caida_sube_solo_lo_que_fallo(tmp_path):
    def scraper(capturas):
        def leer(item):
            capturas.receptor("002")("buena", "html")
            capturas.receptor_fallo("002")("mala", "html", {"motivo": "error_http"})
            return [crudo(i) for i in range(10)]

        return leer

    s3 = S3Falso()
    codigo, db = correr(tmp_path, scraper, SubidorS3("b", cliente=s3))
    assert codigo == EXIT_OK and db.runs[0]["stores"]["002"]["status"] == "ok"
    assert sorted(k.rsplit("/", 1)[-1] for k in s3.objetos) == ["fallo-1.html", "indice.json"]


# ---------------------------------------------------------------- solo diagnóstico
def preparar_main(monkeypatch, tmp_path, scrapers):
    de_urls = tmp_path / "de_urls.json"
    item = {"name": "F", "canonical": "Fuentes de poder"}
    de_urls.write_text(json.dumps({c: {"categories": [{**item, "url": [f"https://t{c}/1", f"https://t{c}/2"]}]}
                                   for c in ("001", "002", "004")}), encoding="utf-8")
    for variable in ("DB_NAME", "DB_PASSWORD", "PIPELINE_URL", "SNAPSHOTS_BUCKET"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("DE_URLS_PATH", str(de_urls))
    monkeypatch.setenv("SNAPSHOTS_DIR", str(tmp_path / "copias"))
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)  # los tests no leen `.env`
    monkeypatch.setattr("psycopg.connect", lambda *a, **k: pytest.fail("el diagnóstico no abre la base"))
    monkeypatch.setattr(punto_de_entrada, "scrapers_reales", scrapers)


def test_solo_diagnostico_corre_las_tiendas_pedidas_sin_base_y_no_se_corta(monkeypatch, tmp_path):
    pedidas = []

    def scrapers(capturas):
        def de(codigo):
            def leer(item):
                pedidas.append(item["url"])
                capturas.receptor(codigo)(item["url"], "html")
                if item["url"].endswith("001/1"):
                    raise TimeoutError
                return []

            return leer

        return {c: de(c) for c in ("001", "002", "004")}

    preparar_main(monkeypatch, tmp_path, scrapers)
    assert punto_de_entrada.main(["--solo-diagnostico", "--tiendas", "001,002"]) == EXIT_OK
    assert pedidas == ["https://t001/1", "https://t001/2", "https://t002/1", "https://t002/2"]
    assert len(list((tmp_path / "copias").glob("*/*/pagina-*.html"))) == 4


def test_tienda_desconocida_es_error(monkeypatch, tmp_path):
    preparar_main(monkeypatch, tmp_path, lambda capturas: pytest.fail("no debe crear scrapers"))
    assert punto_de_entrada.main(["--solo-diagnostico", "--tiendas", "002,999"]) == EXIT_FALLO


@pytest.mark.parametrize("argv", [["--tiendas", "001"], ["--solo"]])
def test_no_hay_carga_parcial_ni_abreviaturas(argv):
    with pytest.raises(SystemExit) as e:
        punto_de_entrada.main(argv)
    assert e.value.code == 2
