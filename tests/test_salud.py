"""Salud del scraper (spec scraper/salud-y-reparacion E1–E3, B1, B2, R1–R5; SC-040, SC-041, SC-042). Sin red ni base real.

El correo va siempre a un doble: ningún test envía nada.
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from conftest import FuenteFalsa, RepoFalso
from fake_pg import FakePg

from pc_scraper.aviso import CanalCorreo, avisar, canal_desde_entorno, componer
from pc_scraper.cierre import ConfigCierre
from pc_scraper.copias import MAX_PAGINAS, Capturas, purgar
from pc_scraper.corrida import EXIT_OK, ejecutar_corrida
from pc_scraper.registro import ResultadoNormalizacion, normalizar_registro, normalizar_tienda
from pc_scraper.salud import ConfigSalud, Referencia, evaluar

AHORA = datetime(2026, 12, 20, 11, 0, tzinfo=timezone.utc)
AYER = AHORA - timedelta(days=1)
HOY = date(2026, 12, 20)
CIERRE = ConfigCierre("http://i", "a", "http://r", "b")
CFG = ConfigSalud.desde_archivo()
CS, MK = "002", "003"
DOMINIOS = {CS: "https://computershopperu.com", MK: "https://www.memorykings.pe"}
ITEM = {"name": "Fuentes", "canonical": "Fuentes de poder", "url": "https://x/listado"}


class CanalFalso:
    def __init__(self):
        self.enviados = []

    def enviar(self, asunto, cuerpo):
        self.enviados.append((asunto, cuerpo))


class Http:
    def post(self, url, **kw):
        import requests

        r = requests.Response()
        r.status_code = 200
        return r


def crudo(i, tienda=CS, **kw):
    base = {"id_producto": str(i), "nombre": f"Fuente ASUS modelo {i}", "precio": "$ 100.00 (S/ 370.00)",
            "link": f"{DOMINIOS[tienda]}/p/{i}", "stock": 3}
    base.update(kw)
    return base


def db_con_corrida(productos, estado="ok", tienda=CS, cuando=AYER, precios=()):
    db = FakePg()
    db.runs.append({"id": 1, "started_at": cuando, "status": "ok", "loaded_at": cuando,
                    "stores": {tienda: {"status": estado, "products": productos}}})
    db.prices.extend({"code": c, "price_usd": Decimal(p), "datetime_scraper": cuando} for c, p in precios)
    return db


def correr(db, crudos, tienda=CS, tmp_path=None, pagina="<html>listado</html>"):
    capturas, canal = Capturas(), CanalFalso()

    def scraper(item):
        capturas.receptor(tienda)(pagina, "html")
        return crudos

    codigo = ejecutar_corrida(db, {tienda: [ITEM]}, {tienda: scraper}, FuenteFalsa(), CIERRE, http=Http(),
                              ahora=lambda: AHORA, espera_revalidate=0, repo_tc=RepoFalso(), capturas=capturas,
                              dir_copias=tmp_path, canal=canal)
    return codigo, db.runs[-1]["stores"][tienda], canal


# ---------------------------------------------------------------- E1, E2 (corrida completa)
def test_e1_caida_de_mas_de_la_mitad_es_error_no_carga_y_deja_copia(tmp_path):
    db = db_con_corrida(830)
    _, entrada, canal = correr(db, [crudo(i) for i in range(400)], tmp_path=tmp_path)
    assert entrada["status"] == "error" and entrada["products"] == 400 and entrada["products_prev"] == 830
    assert entrada["checks"] == [{"id": "H2", "value": 0.5181, "threshold": 0.5}]
    assert not db.products and db.runs[-1]["status"] == "failed"  # R2
    assert entrada["snapshot"] == "snapshots/2026-12-20/computer-shopper/"
    assert (tmp_path / "2026-12-20" / "computer-shopper" / "pagina-1.html").read_text() == "<html>listado</html>"
    [(asunto, cuerpo)] = canal.enviados  # R4
    assert "2026-12-20" in asunto and "H2" in cuerpo and entrada["snapshot"] in cuerpo


def test_e2_sin_marca_de_stock_es_degraded_carga_y_avisa(tmp_path):
    crudos = [crudo(i, MK, stock=None if i < 5 else 3) for i in range(20)]
    db = FakePg()
    codigo, entrada, canal = correr(db, crudos, tienda=MK, tmp_path=tmp_path)
    assert entrada["status"] == "degraded" and entrada["checks"] == [{"id": "H4", "value": 0.25, "threshold": 0.2}]
    assert codigo == EXIT_OK and db.runs[-1]["status"] == "ok" and len(db.products) == 20  # D2: carga
    assert entrada["snapshot"] == "snapshots/2026-12-20/memorykings/"
    assert "MemoryKings: degraded" in canal.enviados[0][1]


def test_tienda_sana_no_avisa_ni_guarda_copia(tmp_path):
    _, entrada, canal = correr(FakePg(), [crudo(i) for i in range(10)], tmp_path=tmp_path)
    assert entrada == {"status": "ok", "products": 10, "products_prev": None, "checks": [], "snapshot": None}
    assert canal.enviados == [] and not list(tmp_path.iterdir())


def test_h1_sin_productos_es_error_y_reporta_el_chequeo(tmp_path):
    _, entrada, _ = correr(FakePg(), [], tmp_path=tmp_path)
    assert entrada["status"] == "error" and entrada["checks"] == [{"id": "H1", "value": 0, "threshold": None}]


def test_un_scraper_que_falla_guarda_lo_ya_descargado(tmp_path):
    capturas = Capturas()

    def cae(item):
        capturas.receptor(CS)("<html>a medias</html>", "html")
        raise TimeoutError

    db = FakePg()
    ejecutar_corrida(db, {CS: [ITEM]}, {CS: cae}, FuenteFalsa(), CIERRE, http=Http(), ahora=lambda: AHORA,
                     repo_tc=RepoFalso(), capturas=capturas, dir_copias=tmp_path)
    assert db.runs[0]["stores"][CS]["snapshot"] == "snapshots/2026-12-20/computer-shopper/"


def test_h6_precios_que_cambian_de_golpe_no_cargan():
    precios = [(f"002-{i}", "100.00") for i in range(10)]
    crudos = [crudo(i, precio="$ 20.00 (S/ 74.00)" if i == 0 else "$ 100.00 (S/ 370.00)") for i in range(10)]
    db = db_con_corrida(10, precios=precios)
    _, entrada, _ = correr(db, crudos)
    assert entrada["status"] == "error" and [c["id"] for c in entrada["checks"]] == ["H6"]


# ---------------------------------------------------------------- B1, B2
def test_b1_primera_corrida_no_aplica_h2_ni_h6():
    _, entrada, _ = correr(FakePg(), [crudo(1)])
    assert entrada["status"] == "ok" and entrada["products_prev"] is None


def test_b2_compara_con_la_ultima_ok_no_con_la_anterior_fallida():
    db = db_con_corrida(100, cuando=AHORA - timedelta(days=3))
    db.runs.append({"id": 2, "started_at": AYER, "status": "failed", "loaded_at": AYER,
                    "stores": {CS: {"status": "error", "products": 10}}})
    _, entrada, _ = correr(db, [crudo(i) for i in range(10)])
    assert entrada["products_prev"] == 100 and entrada["status"] == "error"


def test_una_tienda_degraded_tambien_sirve_de_referencia():
    db = db_con_corrida(10, estado="degraded")
    _, entrada, _ = correr(db, [crudo(i) for i in range(10)])
    assert entrada["products_prev"] == 10


def test_b2_con_corridas_previas_solo_degraded_h2_si_se_aplica():
    db = db_con_corrida(100, estado="degraded", cuando=AHORA - timedelta(days=2))
    db.runs.append({"id": 2, "started_at": AYER, "status": "ok", "loaded_at": AYER,
                    "stores": {CS: {"status": "degraded", "products": 90}}})
    _, entrada, _ = correr(db, [crudo(i) for i in range(10)])
    assert entrada["status"] == "error" and entrada["products_prev"] == 90
    assert [c["id"] for c in entrada["checks"]] == ["H2"]


# ---------------------------------------------------------------- chequeos sueltos
@pytest.mark.parametrize("campos,ident,estado", [
    ({"sin_precio": 2}, "H3", "error"),
    ({"links_invalidos": 2}, "H7", "degraded"),
    ({"genericos": 5}, "H5", "degraded"),
])
def test_r1_umbrales(campos, ident, estado):
    res = ResultadoNormalizacion(registros=[object()] * 10, **campos)
    ev = evaluar(res, None, CFG.umbrales)
    assert ev.estado == estado and [c["id"] for c in ev.checks] == [ident]


def test_r1_el_umbral_exacto_no_falla():
    res = ResultadoNormalizacion(registros=[object()] * 5)
    assert evaluar(res, Referencia(10), CFG.umbrales).estado == "ok"  # caída de 50 % exacto


# ---------------------------------------------------------------- R5 (SC-042)
def test_e3_link_de_otro_dominio_se_descarta_y_cuenta_h7_y_subdominio_vale():
    crudos = [(ITEM, crudo(1, link="http://otro-dominio.com/x")),
              (ITEM, crudo(2, link="https://www.computershopperu.com/p")),
              (ITEM, crudo(3, link="https://computershopperu.com.evil.com/p")),
              (ITEM, crudo(4, link="http://computershopperu.com/p"))]
    res = normalizar_tienda(crudos, store_code=CS, scraped_at=AHORA, dominios=CFG.dominios_link[CS])
    assert [r.store_product_id for r in res.registros] == ["2"] and res.links_invalidos == 3


def test_r5_imagen_que_no_es_https_queda_vacia_sin_descartar():
    reg = normalizar_registro(crudo(1, imagen="http://computershopperu.com/a.jpg"), store_code=CS,
                              category="Fuentes de poder", scraped_at=AHORA, dominios=CFG.dominios_link[CS])
    assert reg.image is None


# ---------------------------------------------------------------- R3 (copias)
def test_r3_hasta_5_paginas_y_retencion_de_30_dias(tmp_path):
    capturas = Capturas()
    for i in range(8):
        capturas.receptor(CS)(str(i), "html")
    assert capturas.escribir(CS, tmp_path, HOY)
    assert len(list((tmp_path / "2026-12-20" / "computer-shopper").iterdir())) == MAX_PAGINAS
    for dias in (30, 31):
        (tmp_path / (HOY - timedelta(days=dias)).isoformat()).mkdir()
    (tmp_path / "otra").mkdir()
    purgar(tmp_path, HOY)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["2026-11-20", "2026-12-20", "otra"]


def test_r3_si_no_se_puede_escribir_no_falla(tmp_path):
    archivo = tmp_path / "no-es-carpeta"
    archivo.write_text("x")
    capturas = Capturas()
    capturas.receptor(CS)("a", "html")
    assert capturas.escribir(CS, archivo, HOY) is None


# ---------------------------------------------------------------- R4 (correo, con doble de SMTP)
class SmtpFalso:
    hechos: list = []

    def __init__(self, host, port, timeout):
        self.hechos.append(("conectar", host, port))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context):
        self.hechos.append(("starttls",))

    def login(self, usuario, password):
        self.hechos.append(("login", usuario))

    def send_message(self, mensaje):
        self.hechos.append(("enviar", mensaje["To"], mensaje.get_content()))


def test_r4_canal_de_correo_usa_tls_antes_del_login_y_no_muestra_la_clave():
    SmtpFalso.hechos = []
    canal = CanalCorreo("smtp.x", 587, "u", "clave-secreta", "a@x.pe", "b@x.pe", smtp=SmtpFalso)
    canal.enviar("asunto", "cuerpo")
    assert [h[0] for h in SmtpFalso.hechos] == ["conectar", "starttls", "login", "enviar"]
    assert "clave-secreta" not in repr(canal)


def test_r4_sin_variables_no_hay_canal_y_el_log_solo_lleva_nombres(caplog):
    assert canal_desde_entorno({"SMTP_PASSWORD": "clave-secreta"}) is None
    assert "SMTP_HOST" in caplog.text and "clave-secreta" not in caplog.text


def test_r4_un_fallo_del_correo_no_falla_la_corrida(caplog):
    class Cae:
        def enviar(self, *a):
            raise OSError("destino@x.pe rechazado")

    avisar(Cae(), componer(1, HOY, {CS: {"status": "error", "error": "X"}}))
    assert "OSError" in caplog.text and "destino@x.pe" not in caplog.text


# ---------------------------------------------------------------- R3: cada scraper entrega lo que ya descargó
def test_r3_compuvision_entrega_la_respuesta_de_la_api():
    from test_compuvision import API, ITEM as ITEM_CV, _scraper

    scraper, _ = _scraper()
    recibidas = []
    scraper.al_descargar = lambda contenido, extension: recibidas.append((contenido, extension))
    scraper.scrape_category(ITEM_CV)
    assert recibidas == [(API.decode("utf-8-sig") if isinstance(API, bytes) else API, "json")]


def test_r3_impacto_entrega_solo_los_resultados_sin_la_clave():
    from test_impacto import URL, Sesion, _scraper

    sesion = Sesion()
    scraper, _ = _scraper(sesion)
    recibidas = []
    scraper.al_descargar = lambda contenido, extension: recibidas.append((contenido, extension))
    scraper.scrape_category(URL)
    clave = scraper._preparado[0].clave
    assert recibidas and all(ext == "json" and clave not in c and "price_purchase" not in c for c, ext in recibidas)


@pytest.mark.parametrize("modulo,clase", [
    ("cscomputer", "ComputerShopperScraper"), ("memorykings", "MemoryKingsScraper"),
])
def test_r3_scrapers_html_entregan_la_pagina(modulo, clase):
    import importlib

    class Respuesta:
        text = "<html>pagina</html>"

        def raise_for_status(self):
            pass

    scraper = getattr(importlib.import_module(f"pc_scraper.scrapers.{modulo}"), clase)()
    scraper.session.get = lambda url, **kw: Respuesta()
    recibidas = []
    scraper.al_descargar = lambda contenido, extension: recibidas.append((contenido, extension))
    scraper._fetch_page("https://x")
    assert recibidas == [("<html>pagina</html>", "html")]
