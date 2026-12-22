"""Respuesta de la API de listados de CompuVision (spec tienda-compuvision R2–R6, D1–D3). Funciones puras, sin red.

La API devuelve la categoría entera en JSON. Los soles no vienen: la página los muestra como `precio x tasa_cambio`
con `toFixed(2)`, y ese es el valor que publica la tienda (D1). No es nuestro TC.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Optional
from urllib.parse import parse_qs, quote, urlparse

from bs4 import BeautifulSoup

BASE_URL = "https://compuvisionperu.pe"
URL_API = f"{BASE_URL}/ajax/ajs_productos.php"
TASA_MIN, TASA_MAX = Decimal("2"), Decimal("6")  # R4
_DOS = Decimal("0.01")


class ErrorCompuVision(RuntimeError):
    """La corrida de CompuVision no puede seguir (R4, B4): es error de la tienda."""


def ctg_y_sub(url: str) -> tuple[str, Optional[str]]:
    """`.../shop-list-ctg.php?ctg=003-044-004&sub=9` -> `("003-044-004", "9")` (R2)."""
    params = parse_qs(urlparse(url).query)
    ctg = (params.get("ctg") or [""])[0]
    if not ctg:
        raise ErrorCompuVision(f"URL sin `ctg`: {url}")
    return ctg, (params.get("sub") or [None])[0]


def leer_tasa(html: str) -> Decimal:
    """Tasa de la tienda (`<input id="tasa_cambio">`). Sin ella o fuera de 2..6 no se inventan soles (R4)."""
    nodo = BeautifulSoup(html, "html.parser").select_one("#tasa_cambio")
    if nodo is None:
        raise ErrorCompuVision("la página no trae #tasa_cambio: no se pueden calcular los soles de la tienda")
    valor = str(nodo.get("value") or "").strip()
    try:
        tasa = Decimal(valor)
    except InvalidOperation as e:
        raise ErrorCompuVision(f"#tasa_cambio no es un número: {valor[:20]!r}") from e
    if not tasa.is_finite() or not TASA_MIN <= tasa <= TASA_MAX:
        raise ErrorCompuVision(f"#tasa_cambio fuera del rango {TASA_MIN}..{TASA_MAX}: {valor[:20]!r}")
    return tasa


def filtrar_sub(productos: list[dict], sub: Optional[str]) -> list[dict]:
    """R2: la API devuelve la categoría completa; con `sub=<n>` solo quedan los de `sub_cat == n`."""
    if sub is None:
        return list(productos)
    return [p for p in productos if str(p.get("sub_cat")) == sub]


def _monto(valor) -> Optional[Decimal]:
    try:
        monto = Decimal(str(valor).strip())
    except InvalidOperation:
        return None
    return monto if monto.is_finite() and monto > 0 else None


def precio_vigente(producto: dict) -> Optional[Decimal]:
    """US$ que la tienda cobra hoy: con `is_ofert` la página muestra `precio_ofer` y tacha `precio`."""
    oferta = _monto(producto.get("precio_ofer")) if producto.get("is_ofert") else None
    return oferta if oferta is not None else _monto(producto.get("precio"))


def soles_como_la_pagina(usd: Decimal, tasa: Decimal) -> Decimal:
    """`(parseFloat(precio) * tc).toFixed(2)`: producto en binario y, en empate exacto, hacia arriba."""
    return Decimal(float(usd) * float(tasa)).quantize(_DOS, rounding=ROUND_HALF_UP)


def _stock(valor) -> Optional[int]:
    try:
        return int(float(valor))
    except (TypeError, ValueError, OverflowError):
        return None


def a_crudo(producto: dict[str, Any], tasa: Decimal) -> dict[str, Any]:
    """Producto de la API -> registro crudo común. Sin precio (R6) queda `precio=None` y se descarta al normalizar."""
    pid = str(producto.get("prod_id") or "").strip()
    usd = precio_vigente(producto)
    precio = None
    if usd is not None:
        precio = f"$ {usd.quantize(_DOS, rounding=ROUND_HALF_UP)} (S/ {soles_como_la_pagina(usd, tasa)})"
    imagen = str(producto.get("imagen1") or "").strip()
    return {
        "id_producto": pid or None,
        "nombre": str(producto.get("nombre") or "").strip(),  # B1
        "marca": str(producto.get("marca") or "").strip() or None,
        "precio": precio,
        "stock": _stock(producto.get("stock")),  # R5: exacto
        "mpn": str(producto.get("cod_esp") or "").strip() or None,  # B3
        "link": f"{BASE_URL}/CYM/shop-product-detail.php?prod={quote(pid)}" if pid else None,
        "imagen": f"{BASE_URL}/public/img/productos/{quote(imagen)}" if imagen else None,
    }
