"""Documentos del buscador de Impacto (Typesense `store_catalog`): solo los campos permitidos (spec stock R7, D1).

`price_purchase` (parece el costo de compra de la tienda) NO se lee, no se guarda ni se registra en logs: este módulo
solo lee una lista blanca de campos y nunca devuelve el documento completo. Sin red.
"""

from __future__ import annotations

from typing import Any, Iterator, Optional

from pc_scraper.parsers.mpn import validar_mpn
from pc_scraper.parsers.stock import stock_desde_valor

CAMPO_STOCK = "stock"
CAMPO_MPN = "specs_numero_de_parte"


def documentos(respuesta: dict) -> Iterator[dict]:
    """Documentos de una respuesta de Typesense: `{"hits": [...]}` o `multi_search` (`{"results": [{"hits": ...}]}`)."""
    bloques = respuesta.get("results") if isinstance(respuesta.get("results"), list) else [respuesta]
    for bloque in bloques:
        for hit in (bloque or {}).get("hits") or []:
            doc = hit.get("document")
            if isinstance(doc, dict):
                yield doc


def campos_permitidos(doc: dict[str, Any]) -> dict[str, Optional[Any]]:
    """`{"stock": int|None, "mpn": str|None}` de un documento (B4: sin campo `stock` -> `None`)."""
    return {
        "stock": stock_desde_valor(doc.get(CAMPO_STOCK)),
        "mpn": validar_mpn(doc.get(CAMPO_MPN)),
    }
