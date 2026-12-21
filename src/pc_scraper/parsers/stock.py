"""Stock desde la marca del listado (spec scraper/stock R1–R4, B1, B2). Sin red.

`parsear_stock("Stock: +10 Unds") -> 10`. Un "más de N" se guarda como N (límite inferior, R3).
"""

from __future__ import annotations

import re
from typing import Optional

_AGOTADO = re.compile(r"\b(agotado|sin\s+stock|no\s+disponible)\b", re.IGNORECASE)
# Prefijo `Stock:` y luego el primer número, con `+`/`>` opcionales. Miles con espacio, coma o punto (B1).
_CON_PREFIJO = re.compile(r"^\s*stock\s*:?\s*[+>]?\s*(?P<n>\d+(?:[ ,.]\d{3})*)(?![\d])", re.IGNORECASE)


def parsear_stock(texto: Optional[str]) -> Optional[int]:
    """Texto de la marca de stock -> entero >= 0, o `None` si no se reconoce (R4, B2, B3)."""
    if texto is None:
        return None
    t = texto.replace("\xa0", " ").strip()
    if not t:
        return None
    if _AGOTADO.search(t):
        return 0
    m = _CON_PREFIJO.match(t)
    if not m:
        return None  # `Stock: -`, `Stock: consultar`, `Disponible: 3`...
    return int(re.sub(r"[ ,.]", "", m.group("n")))


def stock_desde_valor(valor) -> Optional[int]:
    """Stock que ya viene como número en un JSON (Impacto/Typesense, B4): int >= 0 o `None`."""
    if isinstance(valor, bool) or not isinstance(valor, int):
        return None
    return valor if valor >= 0 else None
