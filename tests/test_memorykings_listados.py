"""MemoryKings lee listados, no índices (SC-047; spec carga-scraper R7: una tienda sin productos es error). Sin red."""

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from pc_scraper.config_corrida import DE_URLS_POR_DEFECTO, ConfigInvalida, cargar_de_urls
from pc_scraper.registro import normalizar_tienda
from pc_scraper.scrapers.memorykings import PAUSA_SEGUNDOS, MemoryKingsScraper

FIXTURES = Path(__file__).parent / "fixtures" / "memorykings"
ITEMS = cargar_de_urls(DE_URLS_POR_DEFECTO)["003"]


class Respuesta:
    status_code, headers, url = 200, {}, "https://www.memorykings.pe/x"

    def __init__(self, archivo):
        self.text = (FIXTURES / archivo).read_text(encoding="utf-8")
        self.content = self.text.encode()

    def raise_for_status(self):
        pass


def scraper(archivo, pausas=None):
    s = MemoryKingsScraper(dormir=(pausas if pausas is not None else []).append)
    s.session.get = lambda url, **kw: Respuesta(archivo)
    return s


def test_sc047_la_config_de_memorykings_solo_tiene_listados_sin_repetir():
    assert all(i["url"].startswith("https://www.memorykings.pe/listados/") for i in ITEMS)
    ids = [re.search(r"/listados/(\d+)/", i["url"]).group(1) for i in ITEMS]
    assert len(ids) == len(set(ids))


def test_sc047_un_indice_en_la_config_es_error(tmp_path):
    ruta = tmp_path / "de_urls.json"
    url = ["https://www.memorykings.pe/listados/1/a", "https://www.memorykings.pe/subcategorias/27/placas-madre"]
    ruta.write_text(json.dumps({"003": {"categories": [{"name": "P", "canonical": "Placas madre", "url": url}]}}),
                    encoding="utf-8")
    with pytest.raises(ConfigInvalida, match="subcategorias"):
        cargar_de_urls(ruta)


def test_sc047_un_indice_da_cero_productos():
    s = scraper("indice-placas-2026-12-28.html")
    fallos = []
    s.al_fallar = lambda contenido, extension, info: fallos.append(info["motivo"])
    assert list(s.scrape_listing("https://www.memorykings.pe/subcategorias/27/placas-madre")) == []
    assert fallos == ["sin_productos"]


def test_sc047_un_listado_extrae_productos_con_pausa_entre_peticiones():
    pausas = []
    s = scraper("listado-2026-12-16.html", pausas)
    assert len(list(s.scrape_listing("https://www.memorykings.pe/listados/650/a"))) == 83
    assert pausas == []  # la primera petición no espera
    list(s.scrape_listing("https://www.memorykings.pe/listados/750/b"))
    assert pausas == [PAUSA_SEGUNDOS]


def test_sc047_cases_y_fuentes_son_items_con_canonica_fija():
    por_slug = {"/case-": "Cases", "/fuentes-": "Fuentes de poder"}
    for slug, canonica in por_slug.items():
        items = [i for i in ITEMS if slug in i["url"]]
        assert len(items) == 10
        assert all(i["canonical"] == canonica and "clasificador" not in i for i in items)


def test_sc047_un_case_con_fuente_de_un_listado_de_cases_queda_en_cases():
    item = next(i for i in ITEMS if "/listados/809/" in i["url"])
    crudo = {"id_producto": "1", "nombre": "CASE GAMER X CON FUENTE 600W", "precio": "$ 50.00 (S/ 185.00)",
             "link": "https://www.memorykings.pe/producto/1/x", "marca": "ASUS"}
    res = normalizar_tienda([(item, crudo)], store_code="003",
                            scraped_at=datetime(2026, 12, 28, 11, 0, tzinfo=timezone.utc))
    assert [r.category for r in res.registros] == ["Cases"]
