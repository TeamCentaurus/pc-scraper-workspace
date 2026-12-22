"""Lectura del sitio y del buscador de Impacto (spec scraper/stock R1, R7, D1). Funciones puras, sin red.

El listado lo llena el navegador desde Typesense (`store_catalog`). El sitio publica en su JavaScript el host y la clave
de búsqueda; el buscador da el precio en US$ (`price_sale`, menos `discount` si la oferta está vigente) y la web
muestra los soles como `US$ x exchange_rate` de su `/ecommerce/Configuration`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Optional
from urllib.parse import parse_qs, urljoin, urlparse

from pc_scraper.parsers.compuvision import soles_como_la_pagina
from pc_scraper.parsers.typesense import CAMPO_MPN, CAMPO_STOCK, campos_permitidos

BASE_URL = "https://www.impacto.com.pe"
TASA_MIN, TASA_MAX = Decimal("2"), Decimal("6")
_DOS = Decimal("0.01")

# R7: lista blanca que se pide al buscador (`include_fields`). `price_purchase` nunca se solicita.
CAMPOS = (
    "name", "min_code", "specs_marca", CAMPO_MPN, "price_sale", "discount", "offer_start_ts", "offer_end_ts",
    CAMPO_STOCK, "slug", "image", "ima", "category_name", "subcategory_name",
)


class ErrorImpacto(RuntimeError):
    """La corrida de Impacto no puede seguir: es error de la tienda."""


@dataclass(frozen=True)
class ConfigBuscador:
    host: str
    coleccion: str
    clave: str = field(repr=False)  # clave de búsqueda del sitio: nunca se imprime ni se registra


def url_chunk_busqueda(html: str) -> str:
    """URL del JavaScript de la página de búsqueda (cambia de nombre en cada despliegue del sitio)."""
    m = re.search(r'src="(/_next/static/chunks/app/(?:\(|%28)routes(?:\)|%29)/search/page-[0-9a-f]+\.js)"', html)
    if not m:
        raise ErrorImpacto("la página de búsqueda no referencia su JavaScript (¿cambió el sitio?)")
    return urljoin(BASE_URL, m.group(1))


def leer_config_buscador(js: str) -> ConfigBuscador:
    """Host, colección y clave que usa el buscador del sitio. Los errores nunca incluyen texto del JavaScript."""
    nodo = re.search(r'apiKey:"([A-Za-z0-9]+)",nodes:\[\{host:"([a-z0-9.\-]+)"', js)
    coleccion = re.search(r'="(store_catalog[A-Za-z0-9_]*)"', js)
    if not nodo or not coleccion:
        raise ErrorImpacto("no se encontró la configuración del buscador en el JavaScript del sitio")
    clave, host = nodo.group(1), nodo.group(2)
    if not host.endswith(".typesense.net"):  # la clave solo se envía al servicio esperado
        raise ErrorImpacto("el host del buscador ya no es de typesense.net")
    return ConfigBuscador(host=host, coleccion=coleccion.group(1), clave=clave)


def filtro_de_url(url: str) -> str:
    """`/search?category=X[&subcategory=Y]` -> `filter_by` de Typesense (los mismos filtros que aplica la web)."""
    params = parse_qs(urlparse(url).query)
    partes = []
    for parametro, campo in (("category", "category_name"), ("subcategory", "subcategory_name")):
        valor = (params.get(parametro) or [""])[0]
        if "`" in valor:
            raise ErrorImpacto(f"{parametro} inválido en la URL: {url}")
        if valor:
            partes.append(f"{campo}:=`{valor}`")
    if not partes:
        raise ErrorImpacto(f"URL sin `category`: {url}")
    return " && ".join(partes)


def parametros_busqueda(url: str, pagina: int, por_pagina: int) -> dict[str, Any]:
    return {
        "q": "*", "query_by": "name,min_code", "filter_by": filtro_de_url(url), "include_fields": ",".join(CAMPOS),
        "page": pagina, "per_page": por_pagina,
    }


def _numero(valor) -> Optional[Decimal]:
    if isinstance(valor, bool):
        return None
    try:
        n = Decimal(str(valor).strip())
    except InvalidOperation:
        return None
    return n if n.is_finite() else None


def leer_tasa(configuracion: Any) -> Decimal:
    """`exchange_rate` de `/ecommerce/Configuration`. Sin una tasa razonable no se inventan soles."""
    tasa = _numero(configuracion.get("exchange_rate")) if isinstance(configuracion, dict) else None
    if tasa is None or not TASA_MIN <= tasa <= TASA_MAX:
        raise ErrorImpacto(f"la configuración del sitio no trae un exchange_rate entre {TASA_MIN} y {TASA_MAX}")
    return tasa


def precio_vigente(doc: dict, ahora: int) -> Optional[Decimal]:
    """US$ que muestra la tarjeta: `price_sale`, menos `discount` si la oferta está dentro de su ventana."""
    precio = _numero(doc.get("price_sale"))
    if precio is None:
        return None
    descuento = _numero(doc.get("discount"))
    if descuento is not None and descuento > 0:
        inicio, fin = _numero(doc.get("offer_start_ts")) or 0, _numero(doc.get("offer_end_ts")) or 0
        if (inicio <= 0 or ahora >= inicio) and (fin <= 0 or ahora <= fin):
            precio = Decimal(str(float(precio) - float(descuento)))  # resta en binario, como el sitio
    return precio if precio > 0 else None


def primera_imagen(valor) -> Optional[str]:
    """`image`/`ima`: lista, JSON de lista (a veces doble) o texto separado por comas."""
    for _ in range(2):
        if isinstance(valor, str):
            try:
                valor = json.loads(valor)
            except ValueError:
                break
    if isinstance(valor, list):
        valor = valor[0] if valor else None
    if not isinstance(valor, str):
        return None
    texto = re.sub(r"[\[\]\"'{}\\]", "", valor).split(",")[0].strip()
    return urljoin(BASE_URL, texto.replace("#", "%23").replace(" ", "%20")) if texto else None


def a_crudo(doc: dict, tasa: Decimal, ahora: int) -> dict[str, Any]:
    """Documento del buscador -> registro crudo común. `id_producto` = el `CÓD:` de la tarjeta (mismo `code`)."""
    codigo = str(doc.get("min_code") if doc.get("min_code") is not None else "").strip()
    usd = precio_vigente(doc, ahora)
    precio = None
    if usd is not None:
        precio = f"$ {usd.quantize(_DOS, rounding=ROUND_HALF_UP)} (S/ {soles_como_la_pagina(usd, tasa)})"
    slug = str(doc.get("slug") or "").strip()
    return {
        "id_producto": codigo.zfill(6) if codigo else None,
        "nombre": str(doc.get("name") or "").strip(),
        "marca": str(doc.get("specs_marca") or "").strip() or None,
        "precio": precio,
        "link": f"{BASE_URL}/producto/{slug}" if slug else None,
        "imagen": primera_imagen(doc.get("image") or doc.get("ima")),
        **campos_permitidos(doc),  # stock y mpn
    }
