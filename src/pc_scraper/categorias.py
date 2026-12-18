"""Categorías canónicas (spec carga-scraper R5, D5). Una lista única para las 4 tiendas."""

from __future__ import annotations

CATEGORIAS_CANONICAS: tuple[str, ...] = (
    "Procesadores", "Placas madre", "Memorias RAM", "Tarjetas de video", "Almacenamiento", "Fuentes de poder",
    "Cases", "Refrigeración", "Monitores", "Laptops", "Periféricos",
)
_POR_CLAVE = {c.casefold(): c for c in CATEGORIAS_CANONICAS}


class CategoriaInvalida(ValueError):
    """La URL de `de_urls.json` no declara una categoría canónica válida (R5)."""


def categoria_canonica(item: dict) -> str:
    """Categoría canónica declarada por un ítem de `de_urls.json` (`{"name", "url", "canonical"}`).

    Nunca se usa el nombre propio de la tienda: sin `canonical` válido es un error de configuración.
    """
    declarada = item.get("canonical")
    canon = _POR_CLAVE.get(str(declarada).strip().casefold()) if declarada else None
    if canon is None:
        raise CategoriaInvalida(
            f"categoría canónica no declarada o inválida ({declarada!r}) para {item.get('name')!r}; "
            f"válidas: {', '.join(CATEGORIAS_CANONICAS)}"
        )
    return canon
