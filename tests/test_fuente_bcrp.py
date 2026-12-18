"""FuenteBCRP: parser de la API de series del BCRP (spec scraper/tipo-cambio-sunat.md, SC-007). Sin red.

`tc-sbs-*.json`: respuesta real de PD04639PD-PD04640PD (2026-12-17). `tc-interbancario-*`: series equivocadas (B1).
El caso R3 de más de 4 decimales usa una respuesta sintética inline: el fixture real trae 3 decimales.
"""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from pc_scraper.parsers.precios import TipoCambio
from pc_scraper.tipo_cambio import FuenteBCRP, FuenteTCError, obtener_tc_vigente, parsear_respuesta_bcrp
from conftest import RepoFalso

F = Path(__file__).parent / "fixtures" / "bcrp"
SBS = (F / "tc-sbs-PD04639PD-PD04640PD-2026-12-02_2026-12-17.json").read_text(encoding="utf-8")
INTERBANCARIO = (F / "tc-interbancario-PD04637PD-PD04638PD-2026-12-01_2026-12-17.json").read_text(encoding="utf-8")


def test_r1_parsea_periodos_en_espanol_y_salta_nd_en_dias_habiles():
    filas = {f.fecha: f for f in parsear_respuesta_bcrp(SBS)}
    assert date(2026, 12, 8) not in filas and date(2026, 12, 9) not in filas  # n.d. en días hábiles
    assert date(2026, 12, 17) not in filas  # n.d. (hoy, sin publicar)
    assert len(filas) == 9
    assert filas[date(2026, 12, 10)].venta == Decimal("3.477")
    assert filas[date(2026, 12, 10)].compra == Decimal("3.469")
    assert all(f.source == "bcrp" for f in filas.values())


def test_r3_decimal_desde_texto_y_redondeo_half_up_solo_si_trae_mas_de_4():
    filas = {f.fecha: f for f in parsear_respuesta_bcrp(SBS)}
    assert filas[date(2026, 12, 16)].venta == Decimal("3.48")  # tal cual lo publica el BCRP
    assert isinstance(filas[date(2026, 12, 16)].venta, Decimal)
    sintetico = '{"config":{"series":[{"name":"TC Sistema bancario SBS - Compra"},{"name":"TC Sistema bancario SBS - Venta"}]},' \
                '"periods":[{"name":"16.Dic.26","values":["3.74504","3.75205"]}]}'
    f = parsear_respuesta_bcrp(sintetico)[0]
    assert (f.venta, f.compra) == (Decimal("3.7521"), Decimal("3.7450"))  # >4 decimales: half-up


def test_b1_series_equivocadas_interbancario_dan_error_claro():
    with pytest.raises(FuenteTCError, match="series inesperadas"):
        parsear_respuesta_bcrp(INTERBANCARIO)


def test_b1_series_equivocadas_no_insertan_nada():
    class Fuente:
        def obtener_rango(self, desde, hasta):
            return parsear_respuesta_bcrp(INTERBANCARIO)

    repo = RepoFalso([])
    assert obtener_tc_vigente(date(2026, 12, 16), repo, Fuente()) is None
    assert repo.filas == {}


@pytest.mark.parametrize("texto", ["", "no es json", "{}", '{"config":{"series":[]},"periods":[]}', "[]"])
def test_b1_formato_cambiado_o_vacio(texto):
    with pytest.raises(FuenteTCError):
        parsear_respuesta_bcrp(texto)


def test_b1_todo_n_d_es_vacio():
    cabecera = SBS.split('"periods"')[0]
    solo_nd = cabecera + '"periods":[{"name":"10.Dic.26","values":["n.d.","n.d."]}]}'
    with pytest.raises(FuenteTCError, match="ningún"):
        parsear_respuesta_bcrp(solo_nd)


def test_e1_de_punta_a_punta_con_el_dato_de_ayer():
    class Sesion:
        def __init__(self):
            self.headers = {}
            self.urls = []

        def get(self, url, timeout):
            self.urls.append((url, timeout))

            class R:
                text = SBS

                def raise_for_status(self):
                    pass

            return R()

    sesion, repo = Sesion(), RepoFalso()
    hoy = date(2026, 12, 17)
    r = obtener_tc_vigente(hoy, repo, FuenteBCRP(session=sesion))
    assert r == TipoCambio(Decimal("3.48"), date(2026, 12, 16))  # E1: el dato de ayer
    assert len(sesion.urls) == 1  # R4: una consulta
    assert sesion.urls[0][0].endswith("/PD04639PD-PD04640PD/json/2026-12-02/2026-12-17")
    assert sesion.urls[0][1] > 0
    assert "User-Agent" in sesion.headers


def test_r4_reintenta_con_espera_y_luego_falla_con_error_claro():
    class Sesion:
        def __init__(self):
            self.headers, self.n = {}, 0

        def get(self, url, timeout):
            self.n += 1
            raise ConnectionError("sin red")

    s = Sesion()
    with pytest.raises(FuenteTCError, match="no se pudo consultar"):
        FuenteBCRP(session=s, reintentos=3, espera=0).obtener_rango(date(2026, 12, 1), date(2026, 12, 17))
    assert s.n == 3


def _resp(periods, series=None):
    series = series or ["Tipo de cambio - Sistema bancario SBS (S/ por US$) - Compra",
                        "Tipo de cambio - Sistema bancario SBS (S/ por US$) - Venta"]
    return json.dumps({"config": {"series": [{"name": n, "dec": "3"} for n in series]}, "periods": periods})


def test_r1_mes_set_y_sep_de_septiembre():
    for mes in ("Set", "Sep"):
        filas = parsear_respuesta_bcrp(_resp([{"name": f"15.{mes}.26", "values": ["3.7", "3.8"]}]))
        assert filas[0].fecha == date(2026, 9, 15)


def test_r3_compra_nd_con_venta_valida_se_guarda_sin_compra():
    filas = parsear_respuesta_bcrp(_resp([{"name": "15.Dic.26", "values": ["n.d.", "3.752"]}]))
    assert filas[0].venta == Decimal("3.752") and filas[0].compra is None


@pytest.mark.parametrize("nombre", ["2026-12-15", "15.Xxx.26", "Dic.26", "", "32.13.26"])
def test_b1_fecha_mal_formada(nombre):
    with pytest.raises(FuenteTCError, match="fecha"):
        parsear_respuesta_bcrp(_resp([{"name": nombre, "values": ["3.7", "3.8"]}]))


def test_b1_monto_no_numerico_o_no_positivo():
    for malo in ("abc", "0", "-3.7"):
        with pytest.raises(FuenteTCError):
            parsear_respuesta_bcrp(_resp([{"name": "15.Dic.26", "values": ["3.7", malo]}]))


def test_b1_nombre_de_serie_tolerante_a_espacios_y_mayusculas():
    series = ["TC  SISTEMA  BANCARIO (SBS)  -  COMPRA", "tc sistema bancario (sbs) - venta"]
    assert parsear_respuesta_bcrp(_resp([{"name": "15.Dic.26", "values": ["3.7", "3.8"]}], series))


def test_b1_series_en_orden_invertido_o_ajenas_fallan():
    invertido = ["Sistema bancario SBS - Venta", "Sistema bancario SBS - Compra"]
    with pytest.raises(FuenteTCError, match="series inesperadas"):
        parsear_respuesta_bcrp(_resp([{"name": "15.Dic.26", "values": ["3.7", "3.8"]}], invertido))


def test_r4_http_no_2xx_se_reintenta_y_falla_con_error_claro():
    class Resp:
        text = ""

        def raise_for_status(self):
            raise RuntimeError("HTTP 503")

    class Sesion:
        def __init__(self):
            self.headers, self.n = {}, 0

        def get(self, url, timeout):
            self.n += 1
            return Resp()

    s = Sesion()
    with pytest.raises(FuenteTCError, match="503"):
        FuenteBCRP(session=s, reintentos=2, espera=0).obtener_rango(date(2026, 12, 1), date(2026, 12, 17))
    assert s.n == 2
