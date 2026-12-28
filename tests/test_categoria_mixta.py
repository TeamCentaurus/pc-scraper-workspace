"""Categoría mixta por título (decisión del dueño S1 / de_urls D5, spec carga-scraper R5). Sin red.

Las palabras clave viven en la config (`clasificador`), no en el código. Desde SC-047 ningún ítem de `de_urls.json` lo
usa; el mecanismo se sigue probando con el ítem de este archivo.
"""

import json
import logging
from datetime import datetime, timezone

import pytest

from pc_scraper.categorias import CategoriaInvalida, categoria_canonica
from pc_scraper.config_corrida import ConfigInvalida, cargar_de_urls
from pc_scraper.registro import normalizar_tienda

T0 = datetime(2026, 12, 20, 11, 0, tzinfo=timezone.utc)
CLASIFICADOR = {"default": "Cases", "reglas": [
    {"canonical": "Fuentes de poder", "palabras": ["fuente", "psu", "80 plus"], "regex": [r"\b\d{3,4}\s?w\b"],
     "excluir": ["case con fuente"]}]}
ITEM = {"name": "Case | Fuentes", "canonical": ["Cases", "Fuentes de poder"], "clasificador": CLASIFICADOR,
        "url": "https://www.memorykings.pe/listados/276/case-mid-tower"}


@pytest.mark.parametrize("titulo,esperada", [
    ("FUENTE DE PODER COOLER MASTER MWE 650W", "Fuentes de poder"),
    ("PSU Corsair RM850x", "Fuentes de poder"),
    ("Thermaltake Toughpower 80 Plus Gold", "Fuentes de poder"),
    ("Corsair CX750 750W", "Fuentes de poder"),
    ("CASE GAMER ANTRYX XTREME VIDRIO TEMPLADO ATX", "Cases"),
    ("Producto raro sin pistas", "Cases"),
])
def test_s1_clasifica_por_titulo(titulo, esperada):
    assert categoria_canonica(ITEM, titulo) == esperada


def test_s1_indecidible_va_a_cases_con_aviso(caplog):
    with caplog.at_level(logging.WARNING):
        assert categoria_canonica(ITEM, "CASE CON FUENTE 500W ATX") == "Cases"
    assert "indecidible" in caplog.text


def test_s1_normalizar_tienda_aplica_la_regla_por_producto():
    base = {"precio": "$ 10,00 (S/ 37,50)", "link": "https://x/p", "marca": "ASUS"}
    crudos = [(ITEM, {**base, "id_producto": "1", "nombre": "FUENTE DE PODER 650W"}),
              (ITEM, {**base, "id_producto": "2", "nombre": "CASE ATX VIDRIO"})]
    res = normalizar_tienda(crudos, store_code="003", scraped_at=T0)
    assert {r.code: r.category for r in res.registros} == {"003-1": "Fuentes de poder", "003-2": "Cases"}


def test_s1_lista_sin_clasificador_es_error_de_configuracion():
    sin = {k: v for k, v in ITEM.items() if k != "clasificador"}
    with pytest.raises(CategoriaInvalida, match="clasificador"):
        categoria_canonica(sin, "FUENTE")


def test_s1_regla_fuera_de_la_lista_o_regex_mala_es_error():
    mala = {**ITEM, "clasificador": {"default": "Cases", "reglas": [{"canonical": "Monitores", "palabras": ["x"]}]}}
    with pytest.raises(CategoriaInvalida):
        categoria_canonica(mala, "x")
    regex = {**ITEM, "clasificador": {"default": "Cases", "reglas": [
        {"canonical": "Fuentes de poder", "regex": ["(sin cerrar"]}]}}
    with pytest.raises(CategoriaInvalida, match="regex"):
        categoria_canonica(regex, "x")


def test_s1_el_cargador_de_config_acepta_y_valida_la_categoria_mixta(tmp_path):
    ruta = tmp_path / "de_urls.json"
    ruta.write_text(json.dumps({"003": {"categories": [ITEM]}}), encoding="utf-8")
    assert cargar_de_urls(ruta)["003"][0]["clasificador"] == CLASIFICADOR
    ruta.write_text(json.dumps({"003": {"categories": [{k: v for k, v in ITEM.items() if k != "clasificador"}]}}),
                    encoding="utf-8")
    with pytest.raises(ConfigInvalida, match="clasificador"):
        cargar_de_urls(ruta)
