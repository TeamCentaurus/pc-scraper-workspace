"""Normalización de precios. Spec: ../compufinder-workspace/specs/moneda-usd.md (SC-003). Sin red."""

from datetime import date
from decimal import Decimal

import pytest

from pc_scraper.parsers.precios import (
    PrecioInvalido,
    TipoCambio,
    TipoCambioAusente,
    TipoCambioVencido,
    normalizar_o_descartar,
    normalizar_precio,
    parse_monto,
)

HOY = date(2026, 12, 16)  # día de Lima de la corrida
TC = TipoCambio(Decimal("3.7520"), date(2026, 12, 16))


def test_e1_computer_shopper_nbsp_coma_decimal():
    r = normalizar_precio("$\xa069,99\xa0\xa0\xa0(S/\xa0245,66)")
    assert (r.price_usd, r.price_pen) == (Decimal("69.99"), Decimal("245.66"))
    assert r.price_usd_source == "store"
    assert r.fx_rate is None and r.fx_date is None


def test_e1_computer_shopper_texto_con_espacios_normales():
    r = normalizar_precio("$ 69,99 (S/ 245,66)")
    assert (r.price_usd, r.price_pen) == (Decimal("69.99"), Decimal("245.66"))


def test_e2_memorykings():
    r = normalizar_precio("$ 176.00 ó S/ 619.50")
    assert (r.price_usd, r.price_pen) == (Decimal("176.00"), Decimal("619.50"))
    assert r.price_usd_source == "store"
    assert r.fx_rate is None and r.fx_date is None


def test_e3_impacto_usd_en_span_aparte_r2_store():
    r = normalizar_precio("S/ 808.50", texto_usd="o $ 231.00")
    assert (r.price_usd, r.price_pen) == (Decimal("231.00"), Decimal("808.50"))
    assert r.price_usd_source == "store"  # R2: publica US$ (derivado de sus soles) -> store
    assert r.fx_rate is None and r.fx_date is None


def test_e4_cgs_fx_half_up():
    r = normalizar_precio("S/. 1050.00", tc=TC, hoy=HOY)
    assert r.price_pen == Decimal("1050.00")
    assert r.price_usd == Decimal("279.85")
    assert r.price_usd_source == "fx"
    assert r.fx_rate == Decimal("3.7520")
    assert r.fx_date == date(2026, 12, 16)


def test_r3_half_up_no_bankers():
    # 10.05 / 4 = 2.5125 -> 2.51 ; 0.10 / 4 = 0.025 -> 0.03 (half-even daría 0.02)
    assert normalizar_precio("S/ 0.10", tc=TipoCambio(Decimal("4"), HOY), hoy=HOY).price_usd == Decimal("0.03")


def test_e5_domingo_usa_ultimo_tc_publicado():
    viernes = TipoCambio(Decimal("3.7520"), date(2026, 12, 11))
    r = normalizar_precio("S/. 1050.00", tc=viernes, hoy=date(2026, 12, 13))  # domingo
    assert r.price_usd_source == "fx"
    assert r.fx_date == date(2026, 12, 11)


def test_d3_tc_de_exactamente_7_dias_vale():
    r = normalizar_precio("S/. 100.00", tc=TipoCambio(Decimal("3.75"), date(2026, 12, 9)), hoy=HOY)
    assert r.fx_date == date(2026, 12, 9)


def test_b5_tc_de_mas_de_7_dias_es_error_de_la_tienda():
    viejo = TipoCambio(Decimal("3.75"), date(2026, 12, 8))
    with pytest.raises(TipoCambioVencido):
        normalizar_precio("S/. 1050.00", tc=viejo, hoy=HOY)


def test_b5_tc_vencido_no_se_traga_en_descartar():
    viejo = TipoCambio(Decimal("3.75"), date(2026, 12, 1))
    with pytest.raises(TipoCambioVencido):
        normalizar_o_descartar("S/. 1050.00", tc=viejo, hoy=HOY)


def test_b5_las_filas_store_no_necesitan_tc():
    # Con TC vencido o ausente, una tienda con US$ publicado carga normal.
    r = normalizar_precio("$ 176.00 ó S/ 619.50")
    assert r.price_usd_source == "store"


def test_d4_fx_sin_tc_falla():
    with pytest.raises(TipoCambioAusente):
        normalizar_precio("S/. 1050.00", tc=None, hoy=HOY)


def test_b8_fx_rate_con_mas_decimales_se_guarda_a_4():
    r = normalizar_precio("S/. 1050.00", tc=TipoCambio(Decimal("3.75204"), HOY), hoy=HOY)
    assert r.fx_rate == Decimal("3.7520")
    assert r.price_usd == Decimal("279.85")
    r = normalizar_precio("S/. 1050.00", tc=TipoCambio(Decimal("3.75205"), HOY), hoy=HOY)
    assert r.fx_rate == Decimal("3.7521")


@pytest.mark.parametrize("texto", ["Sin precio", "Sin dato", "", "S/ abc", "$ 12.00", "S/ 0.00", "S/. -"])
def test_b2_texto_no_parseable_se_descarta(texto):
    # '$ 12.00' sin soles tampoco sirve: price_pen es NOT NULL y nunca se calcula.
    with pytest.raises(PrecioInvalido):
        normalizar_precio(texto, tc=TC, hoy=HOY)
    assert normalizar_o_descartar(texto, tc=TC, hoy=HOY) is None


def test_b3_cgs_separador_de_miles():
    r = normalizar_precio("S/. 1,050.00", tc=TC, hoy=HOY)
    assert r.price_pen == Decimal("1050.00")
    assert r.price_usd == Decimal("279.85")


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("1,050.00", "1050.00"),
        ("1.680,70", "1680.70"),
        ("69,99", "69.99"),
        ("176.00", "176.00"),
        ("1,050", "1050.00"),
        ("1.234.567,89", "1234567.89"),
        ("1,234,567.89", "1234567.89"),
        ("50", "50.00"),
    ],
)
def test_r11_formatos_numericos(texto, esperado):
    assert parse_monto(texto) == Decimal(esperado)


@pytest.mark.parametrize("texto", ["US$ 12.50 S/ 46.90", "US$12.50 S/.46.90", "$ 12.50 (S/ 46.90)"])
def test_r11_simbolos_us_y_soles(texto):
    r = normalizar_precio(texto)
    assert (r.price_usd, r.price_pen) == (Decimal("12.50"), Decimal("46.90"))


def test_r1_montos_son_decimal_con_2_decimales():
    r = normalizar_precio("S/. 1050", tc=TC, hoy=HOY)
    assert isinstance(r.price_pen, Decimal) and isinstance(r.price_usd, Decimal)
    assert r.price_pen.as_tuple().exponent == -2 and r.price_usd.as_tuple().exponent == -2
