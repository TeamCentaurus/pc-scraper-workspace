"""Chequeos de salud por tienda (spec scraper/salud-y-reparacion R1, R2; SC-040). Funciones puras, sin red ni base."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Mapping, Optional, Sequence

SALUD_POR_DEFECTO = Path(__file__).resolve().parent.parent / "config" / "salud.toml"

OK, DEGRADED, ERROR = "ok", "degraded", "error"
# Estados de una tienda que sirven de referencia para H2 y H6: la última corrida en la que cargó (contrato-datos).
ESTADOS_REFERENCIA = (OK, DEGRADED)


class TiendaEnError(RuntimeError):
    """R2: un chequeo dejó la tienda en `error`; no se carga."""


@dataclass(frozen=True)
class ConfigSalud:
    umbrales: Mapping[str, float]
    dominios_link: Mapping[str, Sequence[str]]

    @classmethod
    def desde_archivo(cls, ruta: Path = SALUD_POR_DEFECTO) -> "ConfigSalud":
        datos = tomllib.loads(Path(ruta).read_text(encoding="utf-8"))
        return cls(datos["umbrales"], datos["dominios_link"])


@dataclass(frozen=True)
class Referencia:
    """Última corrida de la tienda que sirve de comparación."""

    productos: int
    precios_usd: Mapping[str, Decimal] = field(default_factory=dict)


@dataclass(frozen=True)
class Evaluacion:
    estado: str
    checks: list[dict]


def evaluar(resultado, referencia: Optional[Referencia], umbrales: Mapping[str, float]) -> Evaluacion:
    """`resultado` es un `ResultadoNormalizacion`. Sin referencia (B1) no aplican H2 ni H6."""
    checks: list[dict] = []
    errores: set[str] = set()

    def chequear(ident: str, valor: float, es_error: bool) -> None:
        if valor > umbrales[ident]:
            checks.append({"id": ident, "value": round(valor, 4), "threshold": umbrales[ident]})
            if es_error:
                errores.add(ident)

    n = len(resultado.registros)
    total = n + resultado.sin_precio + resultado.links_invalidos
    if n == 0:  # H1
        checks.append({"id": "H1", "value": 0, "threshold": None})
        errores.add("H1")
    if referencia and referencia.productos > 0:
        chequear("H2", 1 - n / referencia.productos, True)
    if total:
        chequear("H3", resultado.sin_precio / total, True)
    if n:
        chequear("H4", resultado.sin_stock_marca / n, False)
        chequear("H5", resultado.genericos / n, False)
    if referencia and referencia.precios_usd:
        comunes = [r for r in resultado.registros if referencia.precios_usd.get(r.code)]
        if comunes:
            limite = Decimal(str(umbrales["H6_cambio_precio"]))
            cambiados = sum(
                1 for r in comunes
                if abs(r.price_usd - referencia.precios_usd[r.code]) / referencia.precios_usd[r.code] > limite
            )
            chequear("H6", cambiados / len(comunes), True)
    if total:
        chequear("H7", resultado.links_invalidos / total, False)
    estado = ERROR if errores else DEGRADED if checks else OK
    return Evaluacion(estado, checks)
