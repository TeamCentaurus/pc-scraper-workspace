"""Paso `homologar`, fase 1: agrupar por código de fabricante (spec homologacion-productos R1–R4, R10; SC-050).

Porta `products/grouping.py` del backend con los cambios de la spec: toda oferta vigente sin `group_locked` se reevalúa,
sea cual sea su `group_source` (R2), varias ofertas de una tienda pueden entrar (B1), la alarma de precio es en US$ (R4, D5) y a un grupo
fijado solo se le suman ofertas (D4). `planear()` calcula en memoria; `homologar()` lee, planea y escribe en una
transacción. Escribe `products_productgroup` y `group_id`/`group_source`; nunca toca una oferta con `group_locked`.
"""

from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Iterable, Optional, Union

from pc_scraper.parsers.marcas import MARCA_GENERICA
from pc_scraper.parsers.mpn import validar_mpn

logger = logging.getLogger(__name__)

MIN_MPN_LENGTH = 5  # B2
MIN_CONTAINED_MPN_LENGTH = 8  # contención del nombre (producto-agrupado R4)
UMBRAL_PRECIO = Decimal("1.35")  # D5: más de 35 % sobre la más barata
VENTANA_VIGENTE = timedelta(hours=20)  # `is_current` del backend (catalog.py)
MAX_NOMBRE_GRUPO = 200
FUENTE_MPN = "mpn"
FUENTE_LLM = "llm"  # la fase 1 no la saca solo por no tener MPN en común (R2)

# Respaldo cuando la columna `mpn` no sirve: cómo publica el código cada tienda (por nombre de la tienda).
PATRONES_MPN = {
    "Impacto": re.compile(r"\(([A-Za-z0-9][A-Za-z0-9\-\./ ]{4,})\)"),
}


def normalizar(texto: Optional[str]) -> str:
    """Minúsculas y solo letras y números: `BX-80715-12700KF` -> `bx8071512700kf`."""
    return re.sub(r"[^a-z0-9]", "", (texto or "").lower())


def extraer_mpn(tienda: str, nombre: Optional[str], mpn: Optional[str] = None) -> Optional[str]:
    """MPN normalizado o None. La columna `mpn` manda; si no sirve, el primer paréntesis del nombre que pase
    `validar_mpn` (sin espacios y con algún dígito: "(SIN COOLER)" no es un código)."""
    columna = normalizar(mpn)
    if len(columna) >= MIN_MPN_LENGTH:
        return columna
    patron = PATRONES_MPN.get(tienda)
    if not patron or not nombre:
        return None
    for encontrado in patron.finditer(nombre):
        if valido := validar_mpn(encontrado.group(1)):
            return normalizar(valido)
    return None


@dataclass(frozen=True)
class Oferta:
    code: str
    company_id: int
    tienda: str
    brand_id: int
    marca: str
    category_id: int
    nombre: str
    price_usd: Decimal
    vigente: bool
    group_id: Optional[int] = None
    group_source: Optional[str] = None
    group_locked: bool = False
    mpn: Optional[str] = None  # tal como está en la columna

    @property
    def reevaluable(self) -> bool:
        """R2: la fase 1 puede ponerle, cambiarle o quitarle el grupo. Solo `group_locked` fija una oferta."""
        return self.vigente and not self.group_locked


@dataclass(frozen=True)
class Grupo:
    id: int
    mpn: Optional[str]
    brand_id: int
    category_id: int


Clave = tuple[str, int, int]  # (mpn normalizado, brand_id, category_id)


@dataclass(frozen=True)
class GrupoNuevo:
    mpn: str
    nombre: str
    brand_id: int
    category_id: int


@dataclass
class Plan:
    nuevos: list[GrupoNuevo] = field(default_factory=list)
    # code -> destino: id de un grupo existente, el mpn de un grupo nuevo, o None (sale del grupo)
    asignaciones: dict[str, Union[int, str, None]] = field(default_factory=dict)
    disueltos: list[int] = field(default_factory=list)
    emparejadas: int = 0  # ofertas reevaluables que quedan en un grupo por MPN
    alarmas: list[str] = field(default_factory=list)  # codes fuera por precio (pasarán a la fase 2)
    conflictos: list[str] = field(default_factory=list)


def planear(ofertas: Iterable[Oferta], grupos: Iterable[Grupo]) -> Plan:
    """Estado deseado. `ofertas` son TODOS los productos (los no reevaluables cuentan como miembros de su grupo)."""
    ofertas = sorted(ofertas, key=lambda o: o.code)
    grupos = list(grupos)
    plan = Plan()
    por_mpn_grupo = {g.mpn: g for g in grupos if g.mpn}
    mpn_de = {o.code: extraer_mpn(o.tienda, o.nombre, o.mpn) for o in ofertas}
    libres = [o for o in ofertas if o.reevaluable and o.marca != MARCA_GENERICA]  # B3

    por_clave: dict[Clave, list[Oferta]] = defaultdict(list)
    for o in libres:
        if mpn_de[o.code]:
            por_clave[(mpn_de[o.code], o.brand_id, o.category_id)].append(o)
    for g in grupos:  # un grupo existente sigue siendo destino aunque hoy no haya oferta libre con su MPN
        if g.mpn:
            por_clave.setdefault((g.mpn, g.brand_id, g.category_id), [])

    fijos = [o for o in ofertas if not o.reevaluable and o.group_id is not None]
    anclas: dict[Clave, list[Oferta]] = defaultdict(list)  # D4: ofertas que no se mueven y atraen a otras
    for o in fijos:
        if o.vigente and mpn_de[o.code]:
            anclas[(mpn_de[o.code], o.brand_id, o.category_id)].append(o)
    for clave in anclas:
        por_clave.setdefault(clave, [])

    # Un MPN con dos marcas o categorías: se queda la combinación con más tiendas.
    claves_de: dict[str, list[Clave]] = defaultdict(list)
    for clave in por_clave:
        claves_de[clave[0]].append(clave)
    for mpn, claves in claves_de.items():
        if len(claves) > 1:
            existente = por_mpn_grupo.get(mpn)
            claves.sort(key=lambda k: (
                not (existente and (existente.brand_id, existente.category_id) == k[1:]),  # el mpn es único
                -len({o.company_id for o in por_clave[k] + anclas.get(k, [])}), k[1], k[2]))
            for perdedora in claves[1:]:
                if por_clave[perdedora]:
                    plan.conflictos.append(
                        f"{mpn}: marca o categoría distinta en {sorted(o.code for o in por_clave[perdedora])}")
                del por_clave[perdedora]

    # Contención: ofertas sin MPN propio cuyo nombre contiene el MPN de un grupo de su marca y categoría.
    largas: dict[tuple[int, int], list[Clave]] = defaultdict(list)
    for clave in por_clave:
        if len(clave[0]) >= MIN_CONTAINED_MPN_LENGTH:
            largas[clave[1:]].append(clave)
    for o in libres:
        if mpn_de[o.code]:
            continue
        nombre = normalizar(o.nombre)
        hallados = sorted((k for k in largas.get((o.brand_id, o.category_id), []) if k[0] in nombre),
                          key=lambda k: -len(k[0]))
        if not hallados:
            continue
        if len(hallados) > 1 and len(hallados[0][0]) == len(hallados[1][0]):
            plan.conflictos.append(f"{o.code} contiene varios MPN del mismo largo")
            continue
        por_clave[hallados[0]].append(o)

    # Quienes se quedan en su grupo aunque la fase 1 no los empareje: fijadas, no vigentes y las de la fase 2.
    miembros_de: dict[int, list[Oferta]] = defaultdict(list)
    for o in ofertas:
        if o.group_id is not None and (not o.reevaluable or o.group_source == FUENTE_LLM):
            miembros_de[o.group_id].append(o)

    destino_de: dict[str, Union[int, str]] = {}
    for clave, candidatas in sorted(por_clave.items()):
        if not candidatas:
            continue
        mpn, brand_id, category_id = clave
        ancladas = anclas.get(clave, [])
        existente = por_mpn_grupo.get(mpn)
        if ancladas:
            ids = sorted({o.group_id for o in ancladas})
            destino = existente.id if existente and existente.id in ids else ids[0]
        elif existente and (existente.brand_id, existente.category_id) == (brand_id, category_id):
            destino = existente.id
        elif existente:
            plan.conflictos.append(f"{mpn}: ya hay un grupo con otra marca o categoría")
            continue
        else:
            destino = None

        # R4: alarma de precio respecto de la más barata (las ancladas cuentan y no se sacan).
        barata = min(o.price_usd for o in candidatas + ancladas)
        elegidas = [o for o in candidatas if o.price_usd <= barata * UMBRAL_PRECIO]
        plan.alarmas.extend(o.code for o in candidatas if o.price_usd > barata * UMBRAL_PRECIO)

        # Dos tiendas o más, contando las que ya están en el grupo (B1: varias de una tienda entran todas).
        otras = miembros_de.get(destino, []) if destino is not None else []
        if not elegidas or len({o.company_id for o in elegidas + ancladas + otras}) < 2:
            continue
        if destino is None:
            primera = elegidas[0]
            plan.nuevos.append(GrupoNuevo(mpn, primera.nombre[:MAX_NOMBRE_GRUPO], brand_id, category_id))  # D7
            destino = mpn
        for o in elegidas:
            destino_de[o.code] = destino

    for o in ofertas:
        if not o.reevaluable:
            continue
        if o.code in destino_de:
            plan.emparejadas += 1
            if destino_de[o.code] != o.group_id or o.group_source != FUENTE_MPN:
                plan.asignaciones[o.code] = destino_de[o.code]
        elif o.group_source != FUENTE_LLM and o.group_id is not None:  # lo de la fase 2 (`llm`) se conserva
            plan.asignaciones[o.code] = None

    _disolver(plan, ofertas, grupos)
    return plan


def _disolver(plan: Plan, ofertas: list[Oferta], grupos: list[Grupo]) -> None:
    """R10: un grupo que queda con menos de 2 ofertas se borra, salvo que tenga alguna fijada."""
    finales = [replace(o, group_id=plan.asignaciones.get(o.code, o.group_id)) for o in ofertas]
    cuantas = Counter(o.group_id for o in finales)
    fijados = {o.group_id for o in finales if o.group_locked}
    for g in grupos:
        if cuantas[g.id] < 2 and g.id not in fijados:
            plan.disueltos.append(g.id)
            for o in finales:
                if o.group_id == g.id:
                    plan.asignaciones[o.code] = None


SQL_OFERTAS = (
    "SELECT p.code, p.company_id, c.name, p.brand_id, b.name, p.category_id, p.name, p.price_usd, p.datetime_scraper, "
    "p.group_id, p.group_source, p.group_locked, p.mpn FROM products_product p "
    "JOIN products_company c ON c.id = p.company_id JOIN products_brand b ON b.id = p.brand_id"
)
SQL_GRUPOS = "SELECT id, mpn, brand_id, category_id FROM products_productgroup"
SQL_NUEVO_GRUPO = (
    "INSERT INTO products_productgroup (mpn, name, brand_id, category_id, created_at) VALUES (%s, %s, %s, %s, %s) "
    "RETURNING id"
)
SQL_ASIGNAR = "UPDATE products_product SET group_id = %s, group_source = %s WHERE code = %s AND NOT group_locked"
SQL_BORRAR_GRUPO = "DELETE FROM products_productgroup WHERE id = %s"


def _ofertas(filas: list[tuple]) -> list[Oferta]:
    ultimo: dict[int, datetime] = {}
    for f in filas:
        if f[8] is not None:
            ultimo[f[1]] = max(ultimo.get(f[1], f[8]), f[8])
    return [
        Oferta(code=f[0], company_id=f[1], tienda=f[2], brand_id=f[3], marca=f[4], category_id=f[5], nombre=f[6] or "",
               price_usd=f[7], vigente=f[8] is not None and f[8] >= ultimo[f[1]] - VENTANA_VIGENTE, group_id=f[9],
               group_source=f[10], group_locked=f[11], mpn=f[12])
        for f in filas
    ]


def homologar(conn, ahora: datetime) -> dict[str, int]:
    """Lee, planea y escribe en UNA transacción (R1: no toca los precios ya cargados). Devuelve las métricas."""
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(SQL_OFERTAS)
            ofertas = _ofertas(cur.fetchall())
            cur.execute(SQL_GRUPOS)
            plan = planear(ofertas, [Grupo(*f) for f in cur.fetchall()])
            ids: dict[str, int] = {}
            for g in plan.nuevos:
                cur.execute(SQL_NUEVO_GRUPO, (g.mpn, g.nombre, g.brand_id, g.category_id, ahora))
                ids[g.mpn] = cur.fetchone()[0]
            for code, destino in plan.asignaciones.items():
                grupo = ids[destino] if isinstance(destino, str) else destino
                cur.execute(SQL_ASIGNAR, (grupo, FUENTE_MPN if grupo is not None else None, code))
            for group_id in plan.disueltos:
                cur.execute(SQL_BORRAR_GRUPO, (group_id,))
    for mensaje in plan.conflictos:
        logger.warning("Homologación: %s", mensaje)
    return {"mpn": plan.emparejadas, "groups_new": len(plan.nuevos), "groups_deleted": len(plan.disueltos),
            "price_alarms": len(plan.alarmas)}
