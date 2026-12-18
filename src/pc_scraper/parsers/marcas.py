"""Marca del producto (spec carga-scraper R4, D4, SC-005). Funciones puras."""

from __future__ import annotations

import re
from typing import Iterable, Optional

MARCA_GENERICA = "Genérico"  # D4: marca real de catálogo, no un centinela
MAX_LARGO_MARCA = 100

# Nombre canónico (como se escribe en `products_brand.name`). Ampliar con los avisos de "Genérico" por tienda.
MARCAS_CONOCIDAS: tuple[str, ...] = (
    "AMD", "Intel", "NVIDIA", "ASUS", "MSI", "Gigabyte", "ASRock", "Biostar", "EVGA", "Zotac", "Sapphire",
    "PowerColor", "XFX", "PNY", "Palit", "Gainward", "Corsair", "Kingston", "Crucial", "G.Skill", "Adata", "XPG",
    "TeamGroup", "Patriot", "Lexar", "Samsung", "Western Digital", "Seagate", "Toshiba", "SanDisk", "Cooler Master",
    "Thermaltake", "NZXT", "DeepCool", "Antec", "Be Quiet!", "Noctua", "Lian Li", "Xigmatek", "Redragon", "Logitech",
    "HyperX", "Razer", "Teros", "Halion", "Genius", "Klip Xtreme", "HP", "Dell", "Lenovo", "Acer", "LG", "AOC",
    "ViewSonic", "BenQ", "Philips", "Gamemax", "Cougar", "Seasonic", "Mushkin", "Hikvision", "TP-Link", "Epson",
    "Canon", "Brother", "Apple", "Microsoft", "Huawei", "Xiaomi", "Aigo", "Mars Gaming",
)
# Alias -> marca canónica (palabras que identifican a la marca sin nombrarla).
ALIAS: dict[str, str] = {
    "CM": "Cooler Master",
    "RYZEN": "AMD",
    "PROART": "ASUS",
    "ROG": "ASUS",
    "WD": "Western Digital",
    "AORUS": "Gigabyte",
    "TEAM GROUP": "TeamGroup",
}


def _clave(texto: str) -> str:
    return re.sub(r"\s+", " ", texto.casefold()).strip()


_CANONICAS = {_clave(m): m for m in MARCAS_CONOCIDAS}


def _patron(palabra: str) -> re.Pattern[str]:
    return re.compile(r"(?<![A-Z0-9])" + re.escape(palabra.upper()) + r"(?![A-Z0-9])")


def _tabla(marcas: Iterable[str]) -> list[tuple[re.Pattern[str], str]]:
    pares = [(_patron(m), m) for m in marcas]
    pares += [(_patron(a), m) for a, m in ALIAS.items()]
    return pares


_TABLA_BASE = _tabla(MARCAS_CONOCIDAS)


def inferir_marca(nombre: str, marcas: Optional[Iterable[str]] = None) -> Optional[str]:
    """Marca que aparece más a la izquierda del título (palabra completa, sin distinguir mayúsculas) o None."""
    tabla = _TABLA_BASE if marcas is None else _tabla(marcas)
    titulo = (nombre or "").upper()
    mejor: Optional[tuple[int, str]] = None
    for patron, marca in tabla:
        m = patron.search(titulo)
        if m and (mejor is None or m.start() < mejor[0]):
            mejor = (m.start(), marca)
    return mejor[1] if mejor else None


def canonizar_marca(publicada: Optional[str]) -> Optional[str]:
    """Marca publicada por la tienda -> nombre canónico. Vacío o centinela -> None; desconocida -> tal cual (strip)."""
    if publicada is None:
        return None
    limpia = re.sub(r"\s+", " ", publicada).strip()
    if not limpia or _clave(limpia) in {"sin marca", "sin dato", "n/a", "none", "-"}:
        return None
    return _CANONICAS.get(_clave(limpia), limpia)[:MAX_LARGO_MARCA]


def resolver_marca(publicada: Optional[str], nombre: str) -> str:
    """R4: la que publica la tienda; si no, inferida del título; si no, `Genérico` (D4)."""
    return canonizar_marca(publicada) or inferir_marca(nombre) or MARCA_GENERICA
