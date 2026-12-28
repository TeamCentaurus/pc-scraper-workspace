"""Registro normalizado común a las 4 tiendas (spec carga-scraper §3.1, SC-004). Sin red, sin base."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Iterable, Optional, Sequence
from urllib.parse import urlparse

from pc_scraper.categorias import categoria_canonica, descartado_por_titulo
from pc_scraper.parsers.marcas import MARCA_GENERICA, resolver_marca
from pc_scraper.parsers.mpn import extraer_mpn
from pc_scraper.parsers.precios import PrecioInvalido, TipoCambio, normalizar_precio

logger = logging.getLogger(__name__)

TIENDAS: dict[str, str] = {  # contrato-scraper §3: nombres exactos de `products_company.name`
    "001": "CGS Computer",
    "002": "Computer Shopper",
    "003": "MemoryKings",
    "004": "Impacto",
    "005": "CompuVision",
}
MAX_CODE, MAX_NAME, MAX_URL = 50, 200, 300
MAX_EJEMPLOS = 5  # R5b: títulos de ejemplo en el aviso de descarte
PRECIO_USD_MINIMO = Decimal("1.00")  # R5c (D8): se carga desde este valor, incluido
PRECIO_USD_TOPE = Decimal("50000.00")  # R5c (D8): este valor o más es un precio falso
_CENTINELAS = {"", "sin dato", "sin id", "sin código", "sin codigo", "sin nombre", "sin link", "sin imagen",
               "sin precio", "none", "null"}


class RegistroDescartado(ValueError):
    """El producto no se puede cargar (B1, B2 de moneda, link inválido...). Se avisa y la tienda sigue."""


class LinkNoValido(RegistroDescartado):
    """R5 de salud-y-reparacion: link ausente, demasiado largo, sin https o de otro dominio (cuenta para H7)."""


class SinPrecio(RegistroDescartado):
    """Sin precio válido (cuenta para H3)."""


def _es_https(url: str) -> bool:
    return urlparse(url).scheme == "https"


def _dominio_permitido(url: str, dominios: Sequence[str]) -> bool:
    try:
        u = urlparse(url)
        host = (u.hostname or "").lower()
    except ValueError:
        return False
    return u.scheme == "https" and any(host == d or host.endswith("." + d) for d in dominios)


@dataclass(frozen=True)
class RegistroNormalizado:
    store_code: str
    store_product_id: str
    code: str
    store_name: str
    name: str
    brand: str
    category: str
    link: str
    price_pen: Decimal
    price_usd: Decimal
    price_usd_source: str
    scraped_at: datetime
    image: Optional[str] = None
    fx_rate: Optional[Decimal] = None
    fx_date: Optional[date] = None
    discount_status: Optional[bool] = None  # SC-011
    discount: Optional[Decimal] = None  # SC-011
    stock: Optional[int] = None  # SC-010: límite inferior si la tienda publica "más de N"; None = sin marca (D3)
    mpn: Optional[str] = None  # SC-015 (spec mpn-producto R2: texto publicado, recortado, sin normalizar)


def _limpio(valor) -> Optional[str]:
    """Texto sin espacios sobrantes; centinelas ('Sin dato'...) -> None (R4 del contrato)."""
    if valor is None:
        return None
    s = re.sub(r"\s+", " ", str(valor).replace("\xa0", " ")).strip()
    return None if s.casefold() in _CENTINELAS else s


def normalizar_registro(
    crudo: dict,
    *,
    store_code: str,
    category: str,
    scraped_at: datetime,
    tc: Optional[TipoCambio] = None,
    hoy: Optional[date] = None,
    dominios: Optional[Sequence[str]] = None,
) -> RegistroNormalizado:
    """Registro crudo de un scraper -> `RegistroNormalizado`.

    `category` ya es la canónica (use `categorias.categoria_canonica`). `scraped_at` es la hora única de la corrida
    (R2) y debe llevar zona. Lanza `RegistroDescartado` si el producto no es cargable; los errores de TC
    (`TipoCambioAusente`/`TipoCambioVencido`) se propagan: son error de la tienda (R8). Con `dominios` (la corrida
    siempre los pasa) el link debe ser https y de uno de ellos o de un subdominio (salud-y-reparacion R5).
    """
    if store_code not in TIENDAS:
        raise ValueError(f"tienda desconocida: {store_code!r}")
    if scraped_at.tzinfo is None:
        raise ValueError("scraped_at debe llevar zona horaria (UTC)")
    pid = _limpio(crudo.get("id_producto"))
    if not pid:
        raise RegistroDescartado("sin id_producto (B1)")
    code = f"{store_code}-{pid}"  # R1 / D1
    if len(code) > MAX_CODE:
        raise RegistroDescartado(f"code de {len(code)} caracteres (> {MAX_CODE}): {code[:60]!r}")
    nombre = _limpio(crudo.get("nombre"))
    if not nombre:
        raise RegistroDescartado(f"{code}: sin nombre")
    if len(nombre) > MAX_NAME:  # B7
        logger.warning("%s: nombre de %d caracteres, se corta a %d", code, len(nombre), MAX_NAME)
        nombre = nombre[:MAX_NAME].rstrip()
    link = _limpio(crudo.get("link"))
    if not link or len(link) > MAX_URL:
        raise LinkNoValido(f"{code}: link ausente o de más de {MAX_URL} caracteres")
    if dominios is not None and not _dominio_permitido(link, dominios):
        raise LinkNoValido(f"{code}: link sin https o de un dominio ajeno a la tienda")
    imagen = _limpio(crudo.get("imagen"))
    if imagen and len(imagen) > MAX_URL:  # B7
        logger.warning("%s: URL de imagen de %d caracteres, se descarta la imagen", code, len(imagen))
        imagen = None
    if imagen and dominios is not None and not _es_https(imagen):  # salud R5: el producto se conserva
        logger.warning("%s: la imagen no es https, se descarta la imagen", code)
        imagen = None
    try:
        precio = normalizar_precio(
            str(crudo.get("precio") or ""), texto_usd=_limpio(crudo.get("precio_usd")), tc=tc, hoy=hoy
        )
    except PrecioInvalido as e:
        raise SinPrecio(f"{code}: precio inválido ({e})") from e
    if not PRECIO_USD_MINIMO <= precio.price_usd < PRECIO_USD_TOPE:  # R5c: sobre el US$ final (store o fx)
        raise SinPrecio(f"{code}: precio falso, price_usd {precio.price_usd} fuera de rango (R5c)")
    stock = crudo.get("stock")
    if isinstance(stock, bool) or not isinstance(stock, int) or stock < 0:  # B2: nunca un negativo
        stock = None
    return RegistroNormalizado(
        store_code=store_code,
        store_product_id=pid,
        code=code,
        store_name=TIENDAS[store_code],
        name=nombre,
        brand=resolver_marca(crudo.get("marca"), nombre),
        category=category,
        link=link,
        image=imagen,
        price_pen=precio.price_pen,
        price_usd=precio.price_usd,
        price_usd_source=precio.price_usd_source,
        fx_rate=precio.fx_rate,
        fx_date=precio.fx_date,
        scraped_at=scraped_at,
        stock=stock,
        mpn=extraer_mpn(store_code, nombre, crudo.get("mpn"), code=code),
    )


@dataclass
class ResultadoNormalizacion:
    registros: list[RegistroNormalizado] = field(default_factory=list)
    descartados: int = 0
    duplicados: int = 0
    genericos: int = 0  # D4: productos sin marca detectable
    sin_stock_marca: int = 0  # stock R4: sin marca de stock reconocible
    filtrados: int = 0  # R5b: ajenos a la categoría según su título (no son error)
    sin_precio: int = 0  # salud H3 (incluidos en `descartados`)
    links_invalidos: int = 0  # salud H7 (incluidos en `descartados`)


def normalizar_tienda(
    crudos: Iterable[tuple[dict, dict]],
    *,
    store_code: str,
    scraped_at: datetime,
    tc: Optional[TipoCambio] = None,
    hoy: Optional[date] = None,
    dominios: Optional[Sequence[str]] = None,
) -> ResultadoNormalizacion:
    """Normaliza todo lo que devolvió una tienda: pares `(item_de_de_urls, registro_crudo)`.

    R5: la categoría sale del `canonical` del ítem de config. R6: mismo `code` dos veces -> gana la primera, con aviso.
    R5b: el ítem puede descartar por título (`descartar`/`conservar`), con un aviso por ítem.
    R7: tienda sin ningún registro normalizado -> `RegistroDescartado` (error de la tienda, no corrida vacía).
    `CategoriaInvalida` (ítem de config sin `canonical` válido) es error de configuración: aborta la tienda.
    """
    res = ResultadoNormalizacion()
    vistos: set[str] = set()
    ajenos: dict[str, list[str]] = {}  # ítem -> títulos descartados (R5b)
    for item, crudo in crudos:
        titulo = str(crudo.get("nombre") or "")
        if descartado_por_titulo(item, titulo):
            res.filtrados += 1
            ajenos.setdefault(str(item.get("name")), []).append(titulo)
            continue
        categoria = categoria_canonica(item, str(crudo.get("nombre") or ""))
        try:
            reg = normalizar_registro(
                crudo, store_code=store_code, category=categoria, scraped_at=scraped_at, tc=tc, hoy=hoy,
                dominios=dominios,
            )
        except RegistroDescartado as e:
            res.descartados += 1
            res.sin_precio += isinstance(e, SinPrecio)
            res.links_invalidos += isinstance(e, LinkNoValido)
            logger.warning("Producto descartado en %s: %s", store_code, e)
            continue
        if reg.code in vistos:  # R6 / B2
            res.duplicados += 1
            logger.warning("%s repetido en la corrida (categoría %s): se conserva la primera aparición",
                           reg.code, categoria)
            continue
        vistos.add(reg.code)
        if reg.brand == MARCA_GENERICA:
            res.genericos += 1
        if reg.stock is None:
            res.sin_stock_marca += 1
        res.registros.append(reg)
    for nombre_item, titulos in ajenos.items():
        logger.warning("Tienda %s, ítem %r: %d productos descartados por título (R5b). Ejemplos: %s", store_code,
                       nombre_item, len(titulos), " | ".join(titulos[:MAX_EJEMPLOS]))
    if res.descartados:  # B1, B2 de moneda, CompuVision R6 (precio 0 o vacío)
        logger.warning("Tienda %s: %d productos descartados", store_code, res.descartados)
    if res.genericos:
        logger.warning("Tienda %s: %d productos sin marca detectable (marca %r)", store_code, res.genericos,
                       MARCA_GENERICA)
    if not res.registros:
        error = RegistroDescartado(f"tienda {store_code} sin productos cargables (R7)")
        error.resultado = res  # los chequeos de salud necesitan los contadores
        raise error
    if res.sin_stock_marca:  # stock R4 / B3: más de la mitad = probable cambio de HTML
        nivel = logging.WARNING if res.sin_stock_marca * 2 > len(res.registros) else logging.INFO
        logger.log(nivel, "%s: %d de %d productos sin marca de stock", TIENDAS[store_code], res.sin_stock_marca,
                   len(res.registros))
    return res
