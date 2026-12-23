"""Homologación, fase 1 (spec homologacion-productos E1–E3, E8, B1–B3, R2, R4, R10, D4, D5, D7; SC-050). Sin red.

Incluye los casos portados de `AgruparProductosTests` del backend (producto-agrupado). E2 contra Postgres real está en
`test_carga_postgres.py`.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from conftest import FuenteFalsa, RepoFalso
from fake_pg import FakePg

from pc_scraper.cierre import ConfigCierre
from pc_scraper.corrida import EXIT_OK, ejecutar_corrida
from pc_scraper.homologacion import Grupo, Oferta, extraer_mpn, planear

AHORA = datetime(2026, 12, 20, 11, 0, tzinfo=timezone.utc)
MK, IMP, CV, CS = 1, 2, 3, 4
TIENDA = {MK: "MemoryKings", IMP: "Impacto", CV: "CompuVision", CS: "Computer Shopper"}


def oferta(code, tienda=MK, precio="312.91", **kw):
    base = dict(code=code, company_id=tienda, tienda=TIENDA[tienda], brand_id=1, marca="Western Digital",
                category_id=1, nombre="SSD 1TB WD BLUE", price_usd=Decimal(precio), vigente=True,
                mpn="WDS100T3B0E")
    base.update(kw)
    return Oferta(**base)


def par(precio_b="320.00", **kw_b):
    return [oferta("C1", nombre="SSD 1TB WESTERN DIGITAL BLUE SN580"),
            oferta("I1", IMP, precio_b, mpn=None, nombre="Unidad Ssd WD Blue 1tb (wds100t3b0e) Nvme", **kw_b)]


def agrupado(*ofertas, mpn="wds100t3b0e"):
    """Las ofertas ya en el grupo 7 con fuente `mpn`."""
    return [Oferta(**{**o.__dict__, "group_id": 7, "group_source": "mpn"}) for o in ofertas], [Grupo(7, mpn, 1, 1)]


# ---------------------------------------------------------------- E1, idempotencia, D7
def test_e1_mismo_mpn_en_dos_tiendas_crea_un_grupo_con_el_nombre_de_la_primera():
    ofertas = [oferta("004-1", IMP, mpn="GV-N4070WF3OC-12GD", nombre="Video Gigabyte 4070"),
               oferta("005-2", CV, "300.00", mpn="gv-n4070wf3oc-12gd", nombre="Otra")]
    plan = planear(ofertas, [])
    [g] = plan.nuevos
    assert (g.mpn, g.nombre, g.brand_id, g.category_id) == ("gvn4070wf3oc12gd", "Video Gigabyte 4070", 1, 1)
    assert plan.asignaciones == {"004-1": g.mpn, "005-2": g.mpn} and plan.emparejadas == 2


def test_e1_portado_mpn_del_nombre_de_cada_tienda():
    plan = planear(par(), [])
    assert [g.mpn for g in plan.nuevos] == ["wds100t3b0e"] and set(plan.asignaciones) == {"C1", "I1"}


def test_idempotente_sin_cambios_no_escribe():
    ofertas, grupos = agrupado(*par())
    plan = planear(ofertas, grupos)
    assert (plan.asignaciones, plan.nuevos, plan.disueltos, plan.emparejadas) == ({}, [], [], 2)


# ---------------------------------------------------------------- R2, D4 (grupos fijados) y E2
def test_e2_una_oferta_fijada_no_se_mueve_ni_se_saca():
    fijada = oferta("C1", group_id=None, group_locked=True)
    plan = planear([fijada, oferta("I1", IMP)], [])
    assert plan.asignaciones == {} and plan.nuevos == []  # I1 sola no forma grupo


def test_d4_a_un_grupo_fijado_se_le_suman_ofertas():
    fijada = oferta("C1", group_id=9, group_source="manual", group_locked=True)
    plan = planear([fijada, oferta("I1", IMP, "320.00")], [Grupo(9, None, 1, 1)])
    assert plan.asignaciones == {"I1": 9} and plan.nuevos == [] and plan.disueltos == []


def test_r2_una_oferta_no_vigente_no_se_toca():
    plan = planear([oferta("C1", vigente=False), oferta("I1", IMP)], [])
    assert plan.asignaciones == {} and plan.nuevos == []


def test_r2_la_no_vigente_de_un_grupo_mantiene_a_su_pareja():
    ofertas, grupos = agrupado(oferta("C1", vigente=False), oferta("I1", IMP))
    plan = planear(ofertas, grupos)
    assert plan.asignaciones == {} and plan.disueltos == []


def test_r2_lo_que_decidio_la_fase_2_se_conserva():
    ofertas = [oferta("C1", group_id=7, group_source="llm", mpn=None),
               oferta("I1", IMP, group_id=7, group_source="llm", mpn=None)]
    plan = planear(ofertas, [Grupo(7, None, 1, 1)])
    assert plan.asignaciones == {} and plan.disueltos == []


def test_r2_un_grupo_anterior_sin_fuente_y_sin_fijar_se_reevalua():
    ofertas = [oferta("C1", group_id=7), oferta("I1", IMP, group_id=7)]
    plan = planear(ofertas, [Grupo(7, "wds100t3b0e", 1, 1)])
    assert plan.asignaciones == {"C1": 7, "I1": 7} and plan.disueltos == []  # queda con fuente `mpn`
    plan = planear([oferta("C1", group_id=7, mpn=None), oferta("I1", IMP, group_id=7)], [Grupo(7, None, 1, 1)])
    assert plan.asignaciones == {"C1": None, "I1": None} and plan.disueltos == [7]


def test_r2_una_oferta_liberada_por_el_admin_se_reevalua():
    liberada = oferta("C1", group_id=9, group_source="manual")
    plan = planear([liberada, oferta("I1", IMP), oferta("V1", CV)], [Grupo(9, None, 1, 1)])
    assert plan.asignaciones["C1"] == "wds100t3b0e" and plan.disueltos == [9]


def test_r2_una_oferta_separada_y_fijada_no_se_agrupa():
    separada = oferta("C1", group_source="manual", group_locked=True)
    plan = planear([separada, oferta("I1", IMP), oferta("V1", CV)], [])
    assert set(plan.asignaciones) == {"I1", "V1"}


def test_r2_una_llm_sin_mpn_comun_se_conserva_y_sostiene_a_su_pareja():
    ofertas = [oferta("C1", group_id=7, group_source="mpn"),
               oferta("I1", IMP, group_id=7, group_source="llm", mpn=None)]
    plan = planear(ofertas, [Grupo(7, "wds100t3b0e", 1, 1)])
    assert plan.asignaciones == {} and plan.disueltos == []


# ---------------------------------------------------------------- R4 / D5 / E3
def test_e3_precios_que_difieren_mas_de_35_no_se_agrupan_y_quedan_para_la_fase_2():
    plan = planear(par(precio_b="1518.00"), [])
    assert plan.asignaciones == {} and plan.nuevos == [] and plan.alarmas == ["I1"]


def test_d5_el_35_por_ciento_exacto_si_entra():
    plan = planear([oferta("C1", precio="100.00"), oferta("I1", IMP, "135.00")], [])
    assert set(plan.asignaciones) == {"C1", "I1"}


def test_r4_una_pareja_que_se_dispara_de_precio_sale_y_el_grupo_se_disuelve():
    ofertas, grupos = agrupado(*par(precio_b="1518.00"))
    plan = planear(ofertas, grupos)
    assert plan.asignaciones == {"C1": None, "I1": None} and plan.disueltos == [7]


# ---------------------------------------------------------------- R10
def test_r10_el_grupo_que_queda_con_uno_se_disuelve():
    ofertas, grupos = agrupado(oferta("C1"), oferta("I1", IMP, brand_id=2, marca="Samsung"))
    plan = planear(ofertas, grupos)
    assert plan.disueltos == [7] and plan.asignaciones == {"C1": None, "I1": None}


def test_r10_un_grupo_con_una_fijada_no_se_disuelve():
    plan = planear([oferta("C1", group_id=7, group_locked=True)], [Grupo(7, "wds100t3b0e", 1, 1)])
    assert plan.disueltos == [] and plan.asignaciones == {}


# ---------------------------------------------------------------- B1, B2, B3, contención
def test_b1_dos_de_la_misma_tienda_no_forman_grupo():
    plan = planear([oferta("I1", IMP), oferta("I2", IMP)], [])
    assert plan.nuevos == [] and plan.asignaciones == {}


def test_b1_las_dos_entran_al_grupo_con_otra_tienda():
    plan = planear([oferta("I1", IMP), oferta("I2", IMP), oferta("C1")], [])
    assert set(plan.asignaciones) == {"C1", "I1", "I2"} and len(plan.nuevos) == 1


def test_b2_mpn_de_menos_de_5_caracteres_no_basta():
    plan = planear([oferta("C1", mpn="V300"), oferta("I1", IMP, mpn="V300")], [])
    assert plan.nuevos == []
    assert extraer_mpn("Impacto", "Algo (12)") is None


def test_b3_sin_marca_conocida_no_hay_fase_1():
    plan = planear([oferta("C1", marca="Genérico"), oferta("I1", IMP, marca="Genérico")], [])
    assert plan.nuevos == []


def test_b3_backend_impacto_toma_el_primer_parentesis_valido():
    nombre = "Tarjeta (gv-n407swf3oc-12gd) Geforce (3 ventiladores)"
    assert extraer_mpn("Impacto", nombre) == "gvn407swf3oc12gd"
    assert extraer_mpn("MemoryKings", "MONITOR SAMSUNG LS24C310EALXPE") is None


def test_un_parentesis_de_texto_no_es_un_mpn_ni_agrupa():
    assert extraer_mpn("Impacto", "Procesador AMD Ryzen 5 (SIN COOLER)") is None
    assert extraer_mpn("Impacto", "Video (SIN COOLER) (gv-n407swf3oc-12gd)") == "gvn407swf3oc12gd"
    ofertas = [oferta("I1", IMP, mpn=None, nombre="Procesador Ryzen 5 (SIN COOLER)"),
               oferta("C1", mpn=None, nombre="Procesador Ryzen 7 SIN COOLER")]
    assert planear(ofertas, []).nuevos == []


def test_marca_o_categoria_distinta_no_se_agrupa():
    plan = planear([oferta("C1"), oferta("I1", IMP, category_id=2)], [])
    assert plan.nuevos == [] and len(plan.conflictos) == 1


def test_contencion_una_oferta_sin_mpn_entra_si_su_nombre_lo_contiene():
    ofertas = [oferta("C1", mpn="LS24C310EALXPE"), oferta("I1", IMP, mpn="LS24C310EALXPE"),
               oferta("S1", CS, mpn=None, nombre="MONITOR SAMSUNG LS24C310EALXPE, 24 IPS")]
    assert set(planear(ofertas, []).asignaciones) == {"C1", "I1", "S1"}


# ---------------------------------------------------------------- R1 / E8 (corrida completa)
class Canal:
    def __init__(self):
        self.enviados = []

    def enviar(self, asunto, cuerpo):
        self.enviados.append(cuerpo)


class Http:
    def __init__(self):
        self.llamadas = []

    def post(self, url, **kw):
        import requests

        self.llamadas.append(url)
        r = requests.Response()
        r.status_code = 200
        return r


def _correr(db):
    def scraper(tienda, dominio):
        return lambda item: [{"id_producto": "1", "nombre": "SSD WD Blue", "marca": "Western Digital",
                              "precio": "$ 100.00 (S/ 370.00)", "link": f"https://{dominio}/1", "stock": 3,
                              "mpn": "WDS100T3B0E"}]

    item = {"name": "SSD", "canonical": "Almacenamiento", "url": "https://x/l"}
    canal, http = Canal(), Http()
    codigo = ejecutar_corrida(
        db, {"002": [item], "005": [item]},
        {"002": scraper("002", "computershopperu.com"), "005": scraper("005", "compuvisionperu.pe")},
        FuenteFalsa(), ConfigCierre("http://i", "a", "http://r", "b"), http=http, ahora=lambda: AHORA,
        espera_revalidate=0, repo_tc=RepoFalso(), canal=canal)
    return codigo, canal, http


def test_r1_homologar_corre_despues_de_cargar_y_antes_del_cierre():
    db = FakePg()
    codigo, canal, http = _correr(db)
    assert codigo == EXIT_OK and db.runs[0]["status"] == "ok"
    [grupo] = db.groups.values()
    assert grupo["mpn"] == "wds100t3b0e" and grupo["created_at"] == AHORA
    assert {(p["group_id"], p["group_source"]) for p in db.products.values()} == {(grupo["id"], "mpn")}
    assert db.runs[0]["stores"]["homologar"] == {
        "status": "ok", "mpn": 2, "groups_new": 1, "groups_deleted": 0, "price_alarms": 0}
    assert canal.enviados == [] and "/close/" in http.llamadas[0]


def test_e8_si_homologar_falla_los_precios_quedan_la_corrida_es_partial_y_se_avisa():
    db = FakePg()
    db.fail_when = lambda sql, params: RuntimeError("boom") if "products_productgroup" in sql else None
    codigo, canal, http = _correr(db)
    assert codigo == EXIT_OK and db.runs[0]["status"] == "partial"
    assert len(db.products) == 2 and len(db.prices) == 2
    assert db.runs[0]["stores"]["homologar"] == {"status": "error", "error": "RuntimeError"}
    assert "homologar: error" in canal.enviados[0] and "/close/" in http.llamadas[0]
