"""TC vigente, fuente BCRP (spec scraper/tipo-cambio-sunat.md, SC-007). Sin red: fuente y repositorio falsos."""

import logging
from datetime import date
from decimal import Decimal

import pytest

from conftest import FuenteFalsa, RepoFalso
from pc_scraper.parsers.precios import TipoCambio, TipoCambioVencido, normalizar_precio
from pc_scraper.tipo_cambio import FilaTC, RepositorioPostgres, obtener_tc_vigente



def tc(d, v="3.752"):
    return FilaTC(d, Decimal(v), Decimal("3.745"))


HOY = date(2026, 12, 16)


def test_e1_inserta_la_fecha_de_hoy_y_entrega_el_tc():
    repo, fuente = RepoFalso(), FuenteFalsa([tc(date(2026, 12, 15), "3.750"), tc(HOY)])
    r = obtener_tc_vigente(HOY, repo, fuente)
    assert r == TipoCambio(Decimal("3.752"), HOY)
    assert HOY in repo.filas and len(repo.filas) == 2


def test_e2_domingo_usa_el_viernes():
    viernes, domingo = date(2026, 12, 11), date(2026, 12, 13)
    repo = RepoFalso()
    fuente = FuenteFalsa([tc(date(2026, 12, 10)), tc(viernes)])
    r = obtener_tc_vigente(domingo, repo, fuente)
    assert r.fecha == viernes
    assert normalizar_precio("S/. 1050.00", tc=r, hoy=domingo).fx_date == viernes


def test_e3_y_b3_con_la_fila_de_ayer_no_se_consulta():
    ayer = date(2026, 12, 15)
    repo, fuente = RepoFalso([tc(ayer)]), FuenteFalsa()
    assert obtener_tc_vigente(HOY, repo, fuente).fecha == ayer
    assert obtener_tc_vigente(HOY, repo, fuente).fecha == ayer  # segunda corrida del día
    assert fuente.consultas == []


def test_e3_con_la_fila_de_hoy_tampoco_se_consulta():
    repo, fuente = RepoFalso([tc(HOY)]), FuenteFalsa()
    assert obtener_tc_vigente(HOY, repo, fuente).fecha == HOY
    assert fuente.consultas == []


def test_e3_lunes_con_viernes_guardado_si_consulta():
    lunes = date(2026, 12, 14)
    repo = RepoFalso([tc(date(2026, 12, 11))])  # viernes < ayer (domingo)
    fuente = FuenteFalsa([tc(date(2026, 12, 11))])
    assert obtener_tc_vigente(lunes, repo, fuente).fecha == date(2026, 12, 11)
    assert len(fuente.consultas) == 1


def test_e4_bcrp_caida_con_tc_de_2_dias_sigue_y_avisa(caplog):
    repo = RepoFalso([tc(date(2026, 12, 14))])
    with caplog.at_level(logging.WARNING):
        r = obtener_tc_vigente(HOY, repo, FuenteFalsa(falla=True))
    assert r.fecha == date(2026, 12, 14)
    assert normalizar_precio("S/. 1050.00", tc=r, hoy=HOY).price_usd_source == "fx"
    assert "último guardado" in caplog.text


def test_e5_bcrp_caida_con_tc_de_9_dias_falla_fx_y_las_store_cargan():
    repo = RepoFalso([tc(date(2026, 12, 7))])
    r = obtener_tc_vigente(HOY, repo, FuenteFalsa(falla=True))
    with pytest.raises(TipoCambioVencido):
        normalizar_precio("S/. 1050.00", tc=r, hoy=HOY)
    assert normalizar_precio("$ 176.00 ó S/ 619.50", tc=r, hoy=HOY).price_usd_source == "store"


def test_b1_respuesta_vacia_o_invalida_no_inserta_nada():
    repo = RepoFalso([tc(date(2026, 12, 14))])
    obtener_tc_vigente(HOY, repo, FuenteFalsa())  # fuente vacía -> FuenteTCError
    assert list(repo.filas) == [date(2026, 12, 14)]
    malo = FuenteFalsa([FilaTC(HOY, Decimal("0")), FilaTC(HOY, Decimal("-1"))])
    obtener_tc_vigente(HOY, repo, malo)
    assert list(repo.filas) == [date(2026, 12, 14)]


def test_b1_sin_ningun_tc_devuelve_none_y_el_parser_falla_fx():
    from pc_scraper.parsers.precios import TipoCambioAusente

    r = obtener_tc_vigente(HOY, RepoFalso(), FuenteFalsa(falla=True))
    assert r is None
    with pytest.raises(TipoCambioAusente):
        normalizar_precio("S/. 1050.00", tc=r, hoy=HOY)


def test_b2_el_rango_de_15_dias_cubre_el_ultimo_dia_habil_y_es_una_sola_consulta():
    hoy = date(2026, 12, 14)  # lunes; el último dato es del viernes 11
    fuente = FuenteFalsa([tc(date(2026, 12, 11)), tc(date(2026, 12, 3))])
    assert obtener_tc_vigente(hoy, RepoFalso(), fuente).fecha == date(2026, 12, 11)
    assert fuente.consultas == [(date(2026, 11, 29), hoy)]


def test_b2_cruce_de_mes_y_de_anio():
    hoy = date(2027, 1, 1)
    fuente = FuenteFalsa([tc(date(2026, 12, 31))])
    assert obtener_tc_vigente(hoy, RepoFalso(), fuente).fecha == date(2026, 12, 31)


def test_r1_una_fecha_ya_guardada_no_se_modifica():
    repo = RepoFalso([tc(date(2026, 12, 15), "3.700")])
    fuente = FuenteFalsa([tc(date(2026, 12, 15), "3.999"), tc(HOY)])
    obtener_tc_vigente(HOY, repo, fuente)
    assert repo.filas[date(2026, 12, 15)].venta == Decimal("3.700")


class _Cur:
    def __init__(self, log, fila=None):
        self.log, self.fila, self.rowcount = log, fila, 1

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=()):
        self.log.append((sql, params))

    def fetchone(self):
        return self.fila


class _Conn:
    def __init__(self, fila=None):
        self.log, self.fila, self.commits = [], fila, 0

    def cursor(self):
        return _Cur(self.log, self.fila)

    def commit(self):
        self.commits += 1


def test_r1_repositorio_postgres_solo_select_e_insert_sin_ddl():
    conn = _Conn(fila=(HOY, "3.7520"))
    repo = RepositorioPostgres(conn)
    assert repo.existe_desde(HOY)
    assert repo.ultimo_hasta(HOY) == TipoCambio(Decimal("3.7520"), HOY)
    assert repo.insertar_faltantes([tc(HOY)]) == 1 and conn.commits == 1
    sqls = " ".join(s for s, _ in conn.log).upper()
    assert "ON CONFLICT (DATE) DO NOTHING" in sqls and "SOURCE" in sqls
    assert conn.log[-1][1][3] == "bcrp"
    assert not any(w in sqls for w in ("CREATE", "ALTER", "DROP", "DELETE", "UPDATE"))


def test_insertar_faltantes_hace_rollback_si_falla():
    class Cur(_Cur):
        def execute(self, sql, params=()):
            raise RuntimeError("boom")

    class Conn(_Conn):
        rollbacks = 0

        def cursor(self):
            return Cur(self.log)

        def rollback(self):
            self.rollbacks += 1

    conn = Conn()
    with pytest.raises(RuntimeError):
        RepositorioPostgres(conn).insertar_faltantes([tc(HOY)])
    assert conn.rollbacks == 1 and conn.commits == 0


def test_insertar_faltantes_rowcount_negativo_no_resta():
    class Cur(_Cur):
        def __init__(self, log):
            super().__init__(log)
            self.rowcount = -1

    class Conn(_Conn):
        def cursor(self):
            return Cur(self.log)

    assert RepositorioPostgres(Conn()).insertar_faltantes([tc(HOY)]) == 0
