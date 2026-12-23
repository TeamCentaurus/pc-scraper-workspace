"""Corrida completa con dobles (spec despliegue-beta R6, carga-scraper E4–E6, B5, B6; SC-030). Sin red ni base real.

Los scrapers devuelven lo que extraen los fixtures guardados; la base es el doble en memoria; el HTTP del cierre es simulado.
"""

import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
import requests
from bs4 import BeautifulSoup
from conftest import FuenteFalsa, RepoFalso
from fake_pg import FakePg

from pc_scraper.cierre import ConfigCierre
from pc_scraper.config_corrida import ConfigCorrida, ConfigInvalida, cargar_de_urls
from pc_scraper.corrida import EXIT_FALLO, EXIT_OK, ejecutar_corrida, hoy_lima
from pc_scraper.scrapers.cgscomputer import CGSComputerScraper
from pc_scraper.scrapers.cscomputer import ComputerShopperScraper
from pc_scraper.parsers.impacto import a_crudo
from pc_scraper.parsers.typesense import documentos
from pc_scraper.scrapers.memorykings import MemoryKingsScraper
from pc_scraper.tipo_cambio import FilaTC

FIXTURES = Path(__file__).parent / "fixtures"
AHORA = datetime(2026, 12, 20, 11, 0, tzinfo=timezone.utc)  # 06:00 en Lima
CIERRE = ConfigCierre("http://django-internal:8000/api/v1/internal", "pipe-secret", "https://x.pe/api/revalidate", "rev-secret")


def _html(tienda):
    return (FIXTURES / tienda / "listado-2026-12-16.html").read_text(encoding="utf-8")


SCRAPERS = {
    "001": lambda item: CGSComputerScraper().extract_products_from_html(_html("cgscomputer")),
    "002": lambda item: list(ComputerShopperScraper()._extract_products(BeautifulSoup(_html("computershopper"), "html.parser"), 1)),
    "003": lambda item: list(MemoryKingsScraper()._extract_products(BeautifulSoup(_html("memorykings"), "html.parser"))),
    "004": lambda item: [a_crudo(d, Decimal("3.5"), 1_800_000_000) for d in documentos(
        json.loads((FIXTURES / "impacto" / "typesense-fuentes.json").read_text(encoding="utf-8")))],
}
ITEMS = {c: [{"name": "Fuentes", "canonical": "Fuentes de poder", "url": f"https://t{c}/x"}] for c in SCRAPERS}


class Http:
    def __init__(self, close=200):
        self.close, self.llamadas = close, []

    def post(self, url, **kw):
        self.llamadas.append(url)
        r = requests.Response()
        r.status_code = self.close if "/close/" in url else 200
        return r


def tc_repo():
    return RepoFalso([FilaTC(date(2026, 12, 19), Decimal("3.7520"), Decimal("3.7400"))])


def correr(db=None, scrapers=None, http=None, items=None):
    db = db or FakePg()
    http = http or Http()
    codigo = ejecutar_corrida(db, items or ITEMS, scrapers or SCRAPERS, FuenteFalsa(), CIERRE, http=http,
                              ahora=lambda: AHORA, espera_revalidate=0, repo_tc=tc_repo())
    return codigo, db, http


def test_corrida_completa_carga_las_4_tiendas_cierra_y_revalida():
    codigo, db, http = correr()
    assert codigo == EXIT_OK
    run = db.runs[0]
    assert run["status"] == "ok" and run["started_at"] == AHORA and run["loaded_at"] == AHORA
    assert {c: s["status"] for c, s in run["stores"].items()} == {
        "001": "ok", "002": "ok", "003": "ok", "004": "ok", "homologar": "ok"}
    assert {p["datetime_scraper"] for p in db.products.values()} == {AHORA}  # R2: una hora por corrida
    assert {c.split("-")[0] for c in db.products} == {"001", "002", "003", "004"}
    assert http.llamadas == ["http://django-internal:8000/api/v1/internal/scrape-runs/1/close/", "https://x.pe/api/revalidate"]


def test_corrida_escribe_stock_mpn_y_fx_de_cgs():
    _, db, _ = correr()
    assert db.products["002-" + next(c.split("-")[1] for c in db.products if c.startswith("002-"))]["stock"] == 20
    assert any(p["mpn"] == "PS-TPT-1200FNFAGG-3" for p in db.products.values())
    cgs = [p for c, p in db.products.items() if c.startswith("001-")]
    assert all(p["price_usd_source"] == "fx" and p["fx_rate"] == Decimal("3.7520") for p in cgs)
    assert len(db.stocks) == len(db.products) == len(db.prices)


def test_e4_una_tienda_cae_las_demas_cargan_y_es_partial():
    def cae(item):
        raise TimeoutError("sitio caído")

    codigo, db, http = correr(scrapers={**SCRAPERS, "001": cae})
    assert codigo == EXIT_OK and db.runs[0]["status"] == "partial"
    entrada = db.runs[0]["stores"]["001"]
    assert (entrada["status"], entrada["error"]) == ("error", "TimeoutError")
    assert not any(c.startswith("001-") for c in db.products)
    assert len(http.llamadas) == 2  # partial también cierra y revalida


def test_e5_ninguna_tienda_carga_failed_sin_cierre_y_sale_con_error():
    def cae(item):
        raise TimeoutError

    codigo, db, http = correr(scrapers={c: cae for c in SCRAPERS})
    assert codigo == EXIT_FALLO and db.runs[0]["status"] == "failed" and http.llamadas == []


def test_b5_si_el_cierre_del_backend_falla_sale_con_error_y_no_revalida():
    codigo, db, http = correr(http=Http(close=500))
    assert codigo == EXIT_FALLO and db.runs[0]["status"] == "ok"
    assert http.llamadas == ["http://django-internal:8000/api/v1/internal/scrape-runs/1/close/"]


def test_b6_corrida_solapada_no_arranca():
    db = FakePg()
    db.runs.append({"id": 1, "started_at": AHORA - timedelta(hours=1), "status": "running", "stores": {}, "loaded_at": None})
    codigo, db, http = correr(db=db)
    assert codigo == EXIT_FALLO and len(db.runs) == 1 and http.llamadas == [] and not db.products


def test_la_hora_de_lima_es_menos_5():
    assert hoy_lima(datetime(2026, 12, 21, 3, 0, tzinfo=timezone.utc)) == date(2026, 12, 20)


# ------------------------------------------------------------------ configuración
ENV = {"DB_NAME": "d", "DB_USER": "u", "DB_PASSWORD": "SECRETO-DB", "HOST": "10.0.0.5", "PORT": "5432",
       "PIPELINE_URL": "http://10.0.0.5:8001/api/v1/internal", "PIPELINE_SECRET": "p", "REVALIDATE_URL": "https://x.pe/api/revalidate",
       "REVALIDATE_SECRET": "r"}


def test_config_desde_entorno_y_sin_secretos_en_repr():
    cfg = ConfigCorrida.desde_entorno(ENV)
    assert cfg.db.parametros()["host"] == "10.0.0.5" and cfg.cierre.pipeline_url.endswith("/internal")
    assert "SECRETO-DB" not in repr(cfg) and "SECRETO-DB" not in repr(cfg.db)


def test_config_variable_faltante_nombra_la_variable_no_el_valor():
    with pytest.raises(ConfigInvalida, match="DB_PASSWORD"):
        ConfigCorrida.desde_entorno({k: v for k, v in ENV.items() if k != "DB_PASSWORD"})
    with pytest.raises(ConfigInvalida, match="REVALIDATE_SECRET"):
        ConfigCorrida.desde_entorno({k: v for k, v in ENV.items() if k != "REVALIDATE_SECRET"})


def test_de_urls_ignora_notas_candidatas_y_expande_listas(tmp_path):
    ruta = tmp_path / "de_urls.json"
    ruta.write_text(json.dumps({
        "_nota": "x",
        "003": {"store": "MemoryKings", "categories": [
            {"name": "A", "canonical": "Cases", "url": ["https://a/1", "https://a/2"], "_pendiente": "n"}]},
        "005": {"_candidata": True, "categories": [{"name": "B", "canonical": "Cases", "url": "https://b"}]},
        "002": {"store": "CS", "categories": [{"name": "sin url", "canonical": "Cases"}]},
    }), encoding="utf-8")
    r = cargar_de_urls(ruta)
    assert list(r) == ["003"] and [i["url"] for i in r["003"]] == ["https://a/1", "https://a/2"]
    assert all("_pendiente" not in i for i in r["003"])


def test_de_urls_sin_canonical_valido_es_error_de_configuracion(tmp_path):
    ruta = tmp_path / "de_urls.json"
    ruta.write_text(json.dumps({"001": {"categories": [{"name": "Placas", "url": "https://a"}]}}), encoding="utf-8")
    with pytest.raises(ConfigInvalida, match="canónica"):
        cargar_de_urls(ruta)
    with pytest.raises(ConfigInvalida, match="no existe"):
        cargar_de_urls(tmp_path / "nada.json")
