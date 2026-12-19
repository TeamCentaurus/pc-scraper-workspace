"""Cierre del pipeline con HTTP simulado (spec carga-scraper R9–R12: E5, E6, B4, B5). Sin red."""

import logging

import pytest
import requests

from pc_scraper.cierre import CierreFallido, ConfigCierre, TIMEOUT_CIERRE, cerrar_pipeline

CFG = ConfigCierre("http://django:8000/api/v1/internal", "pipe-secret-XYZ", "http://next:3000/api/revalidate",
                   "reval-secret-ABC")


def resp(codigo=200):
    r = requests.Response()
    r.status_code = codigo
    return r


class Http:
    """Respuestas por destino: 'close' y 'revalidate'; un Exception en la lista se lanza."""

    def __init__(self, close=(200,), revalidate=(200,)):
        self.script = {"close": list(close), "revalidate": list(revalidate)}
        self.llamadas = []

    def post(self, url, headers=None, json=None, timeout=None, allow_redirects=True):
        clave = "close" if "/close/" in url else "revalidate"
        self.llamadas.append((clave, url, headers, json, timeout, allow_redirects))
        paso = self.script[clave].pop(0) if len(self.script[clave]) > 1 else self.script[clave][0]
        if isinstance(paso, Exception):
            raise paso
        return resp(paso)


def test_e6_ok_cierra_en_el_backend_y_despues_revalida():
    http = Http()
    res = cerrar_pipeline(42, "ok", CFG, http=http, espera=0)
    assert (res.cerrado, res.revalidado) == (True, True)
    (k1, url1, h1, _, t1, red1), (k2, url2, h2, body2, t2, red2) = http.llamadas
    assert (k1, k2) == ("close", "revalidate")  # el orden importa (R10)
    assert url1 == "http://django:8000/api/v1/internal/scrape-runs/42/close/"
    assert h1 == {"x-pipeline-secret": "pipe-secret-XYZ"} and t1 == TIMEOUT_CIERRE == (10, 960)
    assert red1 is False and red2 is False  # sin seguir redirecciones (no filtrar el secreto a otro host)
    assert url2 == "http://next:3000/api/revalidate" and body2 == {"tags": ["catalog"]}
    assert h2 == {"x-revalidate-secret": "reval-secret-ABC"} and 0 < t2 <= 30


def test_partial_tambien_cierra():
    assert cerrar_pipeline(1, "partial", CFG, http=Http(), espera=0).revalidado


def test_e5_failed_no_cierra_ni_revalida():
    http = Http()
    res = cerrar_pipeline(1, "failed", CFG, http=http)
    assert (res.cerrado, res.revalidado) == (False, False) and http.llamadas == []


@pytest.mark.parametrize("fallo", [500, 401, 403, 404, 409, 302, ConnectionError("down")])
def test_b5_si_el_cierre_falla_no_se_revalida(fallo):
    http = Http(close=[fallo])
    with pytest.raises(CierreFallido):
        cerrar_pipeline(7, "ok", CFG, http=http, espera=0)
    assert [c[0] for c in http.llamadas] == ["close"]


@pytest.mark.parametrize(("codigo", "texto"), [(403, "PIPELINE_SECRET"), (404, "PIPELINE_URL"), (409, "cerrable"),
                                                 (500, "logs")])
def test_b5_mensajes_especificos_por_codigo_y_sin_body(caplog, codigo, texto):
    with caplog.at_level(logging.ERROR):
        with pytest.raises(CierreFallido, match=f"HTTP {codigo}"):
            cerrar_pipeline(7, "ok", CFG, http=Http(close=[codigo]), espera=0)
    assert f"HTTP {codigo}" in caplog.text and texto in caplog.text


def test_b5_http_error_real_con_response():
    r = resp(409)
    http = Http(close=[requests.HTTPError("conflicto", response=r)])
    with pytest.raises(CierreFallido, match="HTTP 409"):
        cerrar_pipeline(7, "ok", CFG, http=http, espera=0)


def test_b4_revalidate_caido_reintenta_3_veces_y_la_corrida_queda_cerrada(caplog):
    http = Http(revalidate=[ConnectionError("x")])
    with caplog.at_level(logging.WARNING):
        res = cerrar_pipeline(7, "ok", CFG, http=http, espera=0)
    assert (res.cerrado, res.revalidado) == (True, False)
    assert [c[0] for c in http.llamadas].count("revalidate") == 3
    assert "expira sola" in caplog.text


def test_r11_revalidate_se_recupera_en_el_segundo_intento():
    http = Http(revalidate=[503, 200])
    assert cerrar_pipeline(7, "ok", CFG, http=http, espera=0).revalidado
    assert [c[0] for c in http.llamadas].count("revalidate") == 2


def test_r12_config_desde_entorno_y_sin_secretos_en_repr_ni_errores(caplog):
    env = {"PIPELINE_URL": "http://d/api/v1/internal/", "PIPELINE_SECRET": "s1", "REVALIDATE_URL": "http://n/r",
           "REVALIDATE_SECRET": "s2"}
    cfg = ConfigCierre.desde_entorno(env)
    assert cfg.pipeline_url == "http://d/api/v1/internal"
    assert "s1" not in repr(cfg) and "s2" not in repr(cfg)
    with pytest.raises(KeyError) as e:
        ConfigCierre.desde_entorno({"PIPELINE_URL": "x", "PIPELINE_SECRET": "valor-secreto"})
    assert "valor-secreto" not in str(e.value) and "REVALIDATE_URL" in str(e.value)


@pytest.mark.parametrize("nombre", ["PIPELINE_URL", "REVALIDATE_URL"])
def test_r12_rechaza_urls_con_usuario_y_clave(nombre):
    env = {"PIPELINE_URL": "http://d/i", "PIPELINE_SECRET": "s1", "REVALIDATE_URL": "http://n/r",
           "REVALIDATE_SECRET": "s2", nombre: "http://usuario:clave123@host/x"}
    with pytest.raises(ValueError) as e:
        ConfigCierre.desde_entorno(env)
    assert nombre in str(e.value) and "clave123" not in str(e.value)


def test_los_secretos_no_se_registran_en_logs(caplog):
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(CierreFallido):
            cerrar_pipeline(7, "ok", CFG, http=Http(close=[500]), espera=0)
        cerrar_pipeline(7, "ok", CFG, http=Http(revalidate=[500]), espera=0)
    assert "pipe-secret-XYZ" not in caplog.text and "reval-secret-ABC" not in caplog.text
