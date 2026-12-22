"""MPN (número de parte) por tienda (spec mpn-producto R2–R4, B1–B3). Sin red.

Se guarda el texto publicado, solo recortado; la normalización para comparar es del backend/homologación (R2).
"""

from __future__ import annotations

import logging
import re
from typing import Optional

logger = logging.getLogger(__name__)

MAX_MPN = 80  # varchar(80)
MIN_MPN_LENGTH = 5  # R4: caracteres alfanuméricos (MIN_MPN_LENGTH del backend)
_PARENTESIS = re.compile(r"\(([^()]*)\)")
_PN = re.compile(r"^\s*PN\s*:\s*(.+?)\s*$", re.IGNORECASE)


def _limpiar(valor) -> str:
    return re.sub(r"\s+", " ", str(valor).replace("\xa0", " ")).strip()


def validar_mpn(candidato, *, code: str = "?") -> Optional[str]:
    """R4/B1/B3: devuelve el MPN recortado o `None` si no parece un MPN.

    No es MPN: menos de 5 caracteres alfanuméricos, texto con espacios (`2 unidades`) o sin ningún dígito
    (`OEM`, `RETAIL`), ni un código interno de la tienda. Más de 80 caracteres -> `None` con aviso (no se trunca).
    """
    if candidato is None:
        return None
    t = _limpiar(candidato)
    if not t:
        return None
    if len(t) > MAX_MPN:
        logger.warning("%s: MPN de %d caracteres (> %d): se guarda NULL", code, len(t), MAX_MPN)
        return None
    if len(re.sub(r"[^0-9A-Za-z]", "", t)) < MIN_MPN_LENGTH or " " in t or not re.search(r"\d", t):
        return None
    return t


def extraer_mpn(store_code: str, nombre: str, mpn_publicado=None, *, code: str = "?") -> Optional[str]:
    """MPN del registro según la fuente de cada tienda (R3).

    - `mpn_publicado` (campo explícito de la tienda: Typesense, API): manda si existe.
    - `002` Computer Shopper: `(PN:<mpn>)` en el nombre; `004` Impacto: último paréntesis del nombre (B2).
    - `005` CompuVision: `cod_esp` de la API (llega como `mpn_publicado`).
    - `001` CGS y `003` MemoryKings: `None` (no está en el listado, D3; "Código interno" no es MPN).
    """
    if mpn_publicado is not None:
        return validar_mpn(mpn_publicado, code=code)
    if store_code not in ("002", "004"):
        return None
    grupos = _PARENTESIS.findall(nombre or "")
    if store_code == "002":
        grupos = [m.group(1) for g in grupos if (m := _PN.match(g))]
    return validar_mpn(grupos[-1], code=code) if grupos else None
