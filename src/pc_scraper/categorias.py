"""Categorías canónicas (spec carga-scraper R5, D5) y descarte por título (R5b, D7). Una lista única de categorías."""

from __future__ import annotations

import logging
import re
import unicodedata
from typing import Optional

logger = logging.getLogger(__name__)

CATEGORIAS_CANONICAS: tuple[str, ...] = (
    "Procesadores", "Placas madre", "Memorias RAM", "Tarjetas de video", "Almacenamiento", "Fuentes de poder",
    "Cases", "Refrigeración", "Monitores", "Laptops", "Periféricos",
)
_POR_CLAVE = {c.casefold(): c for c in CATEGORIAS_CANONICAS}


class CategoriaInvalida(ValueError):
    """El ítem de `de_urls.json` no es usable: categoría canónica (R5) o listas de descarte (R5b) inválidas."""


def _canon(valor) -> Optional[str]:
    return _POR_CLAVE.get(str(valor).strip().casefold()) if valor else None


def _regla_valida(regla: dict) -> str:
    canon = _canon(regla.get("canonical"))
    if canon is None or not (regla.get("palabras") or regla.get("regex")):
        raise CategoriaInvalida(f"regla de clasificación inválida: {regla!r}")
    for patron in [*regla.get("regex", []), *regla.get("excluir", [])]:
        try:
            re.compile(patron)
        except re.error as e:
            raise CategoriaInvalida(f"regex inválida {patron!r}: {e}") from e
    return canon


def validar_item(item: dict) -> None:
    """Valida un ítem de config: `canonical` simple, o lista + `clasificador` (S1), y `descartar`/`conservar` (R5b)."""
    categoria_canonica(item, None, _solo_validar=True)
    _filtros(item)


def _sin_tildes(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c))


def _lista(valor, donde: str) -> list[str]:
    if not isinstance(valor, list) or not valor or not all(isinstance(x, str) and x.strip() for x in valor):
        raise CategoriaInvalida(f"{donde}: debe ser una lista no vacía de textos")
    return valor


def _patrones(bloque, donde: str) -> list[re.Pattern[str]]:
    """`{"palabras": [...], "regex": [...]}` -> patrones compilados. Palabras = palabra completa, sin tildes."""
    if not isinstance(bloque, dict) or not bloque or set(bloque) - {"palabras", "regex"}:
        raise CategoriaInvalida(f"{donde}: debe traer `palabras` y/o `regex`")
    patrones = []
    if "palabras" in bloque:
        for palabra in _lista(bloque["palabras"], f"{donde}.palabras"):
            partes = [re.escape(p) for p in _sin_tildes(palabra).split()]
            patrones.append(re.compile(r"(?<!\w)" + r"\s+".join(partes) + r"(?!\w)", re.IGNORECASE))
    for regex in _lista(bloque["regex"], f"{donde}.regex") if "regex" in bloque else []:
        try:
            patrones.append(re.compile(_sin_tildes(regex), re.IGNORECASE))
        except re.error as e:
            raise CategoriaInvalida(f"{donde}: regex inválida {regex!r}: {e}") from e
    return patrones


def _filtros(item: dict) -> tuple[list[re.Pattern[str]], list[re.Pattern[str]]]:
    nombre = item.get("name")
    if "descartar" not in item:
        if "conservar" in item:
            raise CategoriaInvalida(f"{nombre!r}: `conservar` sin `descartar`")
        return [], []
    descartar = _patrones(item["descartar"], f"{nombre!r}.descartar")
    conservar = _patrones(item["conservar"], f"{nombre!r}.conservar") if "conservar" in item else []
    return descartar, conservar


def descartado_por_titulo(item: dict, titulo: str) -> bool:
    """R5b / B8: cumple `descartar` y no cumple `conservar`. Sin listas en el ítem, nunca se descarta."""
    descartar, conservar = _filtros(item)
    t = _sin_tildes(titulo or "")
    return any(p.search(t) for p in descartar) and not any(p.search(t) for p in conservar)


def categoria_canonica(item: dict, titulo: Optional[str] = None, *, _solo_validar: bool = False) -> str:
    """Categoría canónica declarada por un ítem de `de_urls.json` (`{"name", "url", "canonical"}`).

    Nunca se usa el nombre propio de la tienda: sin `canonical` válido es un error de configuración.

    Categoría mixta (S1 / de_urls D5): `canonical` es una lista y el ítem trae un `clasificador` con las palabras
    clave EN LA CONFIG (nunca en el código)::

        "clasificador": {"default": "Cases", "reglas": [
            {"canonical": "Fuentes de poder", "palabras": ["fuente", "psu", "80 plus"],
             "regex": ["\\b\\d{3,4}\\s?w\\b"], "excluir": ["case con fuente"]}]}

    Cada producto cae en la primera regla cuyo texto aparece en el título (sin distinguir mayúsculas). Si ninguna aplica
    -> `default`. Si el título también cumple un patrón `excluir` de esa regla (señal contradictoria) -> `default` con aviso.
    """
    declarada = item.get("canonical")
    if not isinstance(declarada, (list, tuple)):
        canon = _canon(declarada)
        if canon is None:
            raise CategoriaInvalida(
                f"categoría canónica no declarada o inválida ({declarada!r}) para {item.get('name')!r}; "
                f"válidas: {', '.join(CATEGORIAS_CANONICAS)}"
            )
        return canon
    clas = item.get("clasificador") or {}
    default = _canon(clas.get("default"))
    reglas = clas.get("reglas") or []
    canones = [_canon(c) for c in declarada]
    if default is None or not reglas or None in canones or default not in canones:
        raise CategoriaInvalida(
            f"categoría mixta {item.get('name')!r}: `canonical` es una lista y falta un `clasificador` válido en la "
            f"config (`default` de la lista y `reglas`)"
        )
    validas = [_regla_valida(r) for r in reglas]
    if any(c not in canones for c in validas):
        raise CategoriaInvalida(f"categoría mixta {item.get('name')!r}: una regla usa una canónica fuera de la lista")
    if _solo_validar or titulo is None:
        return default
    t = titulo.casefold()
    for regla, canon in zip(reglas, validas):
        if any(p.casefold() in t for p in regla.get("palabras", [])) or any(
            re.search(r, t, re.IGNORECASE) for r in regla.get("regex", [])
        ):
            if any(re.search(x, t, re.IGNORECASE) for x in regla.get("excluir", [])):
                logger.warning("Categoría indecidible para %r (%s): se usa %r", titulo, item.get("name"), default)
                return default
            return canon
    return default
