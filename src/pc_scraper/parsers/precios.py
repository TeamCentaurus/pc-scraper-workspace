"""Normalización de precios (spec moneda-usd: R2, R3, R11, B2, B3, B5, B8, D3, D4).

Funciones puras, sin red. Convierten el texto publicado por la tienda en montos `Decimal`.
El TC de SUNAT lo obtiene otro módulo (SC-007); aquí solo se recibe como parámetro.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Optional

logger = logging.getLogger(__name__)

DOS_DECIMALES = Decimal("0.01")
CUATRO_DECIMALES = Decimal("0.0001")
MAX_ANTIGUEDAD_TC = timedelta(days=7)  # D3

SOURCE_STORE = "store"
SOURCE_FX = "fx"

# Número tras el símbolo: dígitos con '.' o ',' como miles/decimal.
_NUM = r"(\d[\d.,]*\d|\d)"
_RE_USD = re.compile(r"(?:US\s*)?\$\s*" + _NUM, re.IGNORECASE)
_RE_PEN = re.compile(r"S\s*/\s*\.?\s*" + _NUM, re.IGNORECASE)


class PrecioInvalido(ValueError):
    """El texto no contiene un precio utilizable (B2): la fila se descarta."""


class TipoCambioAusente(ValueError):
    """Fila `fx` sin TC (D4/B1)."""


class TipoCambioVencido(ValueError):
    """El TC tiene más de 7 días de antigüedad (D3/B5): falla la tienda `fx` de la corrida."""


@dataclass(frozen=True)
class TipoCambio:
    """TC venta SUNAT. `fecha` es el día al que corresponde (puede ser anterior a la corrida, E5)."""

    venta: Decimal
    fecha: date


@dataclass(frozen=True)
class PrecioNormalizado:
    price_usd: Decimal
    price_pen: Decimal
    price_usd_source: str  # 'store' | 'fx'
    fx_rate: Optional[Decimal] = None
    fx_date: Optional[date] = None


def parse_monto(numero: str) -> Decimal:
    """'1,050.00' / '1.680,70' / '69,99' / '176.00' -> Decimal. Lanza PrecioInvalido si no es un monto."""
    s = numero.replace("\xa0", "").replace(" ", "").strip().rstrip(".,")
    if not s or not re.fullmatch(r"\d[\d.,]*", s):
        raise PrecioInvalido(f"monto no reconocido: {numero!r}")
    punto, coma = s.rfind("."), s.rfind(",")
    if punto >= 0 and coma >= 0:
        # El último separador es el decimal; el otro, de miles.
        dec = max(punto, coma)
        entero, frac = s[:dec], s[dec + 1 :]
    else:
        sep = "." if punto >= 0 else "," if coma >= 0 else None
        if sep is None:
            entero, frac = s, ""
        elif s.count(sep) > 1:
            entero, frac = s, ""  # '1.234.567': solo miles
        else:
            i = s.rfind(sep)
            if len(s) - i - 1 == 3:
                entero, frac = s, ""  # '1,050' / '1.050': miles
            else:
                entero, frac = s[:i], s[i + 1 :]
    entero = entero.replace(".", "").replace(",", "")
    try:
        valor = Decimal(f"{entero}.{frac}" if frac else entero)
    except InvalidOperation as e:
        raise PrecioInvalido(f"monto no reconocido: {numero!r}") from e
    return valor.quantize(DOS_DECIMALES, rounding=ROUND_HALF_UP)


def _buscar(regex: re.Pattern[str], texto: str) -> Optional[Decimal]:
    m = regex.search(texto)
    if not m:
        return None
    monto = parse_monto(m.group(1))
    if monto <= 0:
        raise PrecioInvalido(f"monto no positivo: {texto!r}")
    return monto


def _validar_tc(tc: Optional[TipoCambio], hoy: date) -> tuple[Decimal, date]:
    if tc is None:
        raise TipoCambioAusente("fila 'fx' sin tipo de cambio")
    rate = tc.venta.quantize(CUATRO_DECIMALES, rounding=ROUND_HALF_UP)  # B8
    if rate <= 0:
        raise TipoCambioAusente(f"tipo de cambio no positivo: {tc.venta}")
    if tc.fecha > hoy:
        raise ValueError(f"fecha de TC {tc.fecha} posterior a la corrida {hoy}")
    if hoy - tc.fecha > MAX_ANTIGUEDAD_TC:
        raise TipoCambioVencido(f"TC del {tc.fecha} con más de 7 días de antigüedad (corrida {hoy})")
    return rate, tc.fecha


def normalizar_precio(
    texto: str,
    *,
    texto_usd: Optional[str] = None,
    tc: Optional[TipoCambio] = None,
    hoy: Optional[date] = None,
) -> PrecioNormalizado:
    """Texto publicado -> precios normalizados.

    `texto`: precio de la tienda (puede traer US$ y S/ juntos: Computer Shopper, MemoryKings).
    `texto_usd`: US$ publicado aparte (Impacto: `o $ 231.00`).
    `tc` y `hoy` (día de Lima de la corrida): solo se usan si la tienda no publica US$ (R2).
    Los soles son obligatorios y nunca se calculan (R1, ADR 0013).
    """
    completo = f"{texto or ''} {texto_usd or ''}"
    pen = _buscar(_RE_PEN, completo)
    if pen is None:
        raise PrecioInvalido(f"sin precio en soles: {texto!r}")
    usd = _buscar(_RE_USD, completo)
    if usd is not None:
        return PrecioNormalizado(usd, pen, SOURCE_STORE)  # R2: si la tienda publica US$, 'store'
    if hoy is None:
        raise ValueError("`hoy` es obligatorio para precios 'fx'")
    rate, fecha = _validar_tc(tc, hoy)
    usd = (pen / rate).quantize(DOS_DECIMALES, rounding=ROUND_HALF_UP)  # R3
    return PrecioNormalizado(usd, pen, SOURCE_FX, rate, fecha)


def normalizar_o_descartar(texto: str, **kwargs) -> Optional[PrecioNormalizado]:
    """B2: precio no parseable -> registra y devuelve None (la fila se descarta).

    `TipoCambioAusente` y `TipoCambioVencido` NO se capturan: son error de la tienda (B5, D4).
    """
    try:
        return normalizar_precio(texto, **kwargs)
    except PrecioInvalido as e:
        logger.warning("Fila descartada por precio inválido: %s", e)
        return None
