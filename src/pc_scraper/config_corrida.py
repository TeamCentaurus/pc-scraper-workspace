"""Configuración de la corrida: solo variables de entorno y `de_urls.json` (spec despliegue-beta §4, carga-scraper R12).

Nunca se imprimen ni registran valores de secretos: los errores nombran la variable, no su valor.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional

from pc_scraper.categorias import CategoriaInvalida, validar_item
from pc_scraper.cierre import ConfigCierre
from pc_scraper.registro import TIENDAS

logger = logging.getLogger(__name__)

VARIABLES_DB = ("DB_NAME", "DB_USER", "DB_PASSWORD", "HOST", "PORT")
DE_URLS_POR_DEFECTO = Path(__file__).resolve().parent.parent / "config" / "de_urls.json"


class ConfigInvalida(RuntimeError):
    """Falta una variable o `de_urls.json` no es usable (error de configuración: la corrida no arranca)."""


@dataclass(frozen=True)
class ConfigDB:
    nombre: str
    usuario: str
    password: str
    host: str
    port: str

    @classmethod
    def desde_entorno(cls, env: Optional[Mapping[str, str]] = None) -> "ConfigDB":
        env = os.environ if env is None else env
        faltan = [k for k in VARIABLES_DB if not env.get(k)]
        if faltan:
            raise ConfigInvalida(f"faltan variables de entorno: {', '.join(faltan)}")  # solo nombres
        return cls(env["DB_NAME"], env["DB_USER"], env["DB_PASSWORD"], env["HOST"], env["PORT"])

    def parametros(self) -> dict[str, Any]:
        """Argumentos para `psycopg.connect` (sin armar una URL con la clave dentro)."""
        return {"dbname": self.nombre, "user": self.usuario, "password": self.password, "host": self.host,
                "port": self.port}

    def __repr__(self) -> str:
        return f"ConfigDB(nombre={self.nombre!r}, host={self.host!r}, port={self.port!r}, password=***)"


@dataclass(frozen=True)
class ConfigCorrida:
    db: ConfigDB
    cierre: ConfigCierre
    de_urls: Path

    @classmethod
    def desde_entorno(cls, env: Optional[Mapping[str, str]] = None) -> "ConfigCorrida":
        env = os.environ if env is None else env
        try:
            cierre = ConfigCierre.desde_entorno(env)
        except KeyError as e:
            raise ConfigInvalida(str(e.args[0])) from e
        except ValueError as e:
            raise ConfigInvalida(str(e)) from e
        return cls(ConfigDB.desde_entorno(env), cierre, Path(env.get("DE_URLS_PATH") or DE_URLS_POR_DEFECTO))


def cargar_de_urls(ruta: Path) -> dict[str, list[dict]]:
    """`de_urls.json` -> `{store_code: [ítem con una sola url y `canonical` válido]}` solo de las tiendas de `TIENDAS`.

    Ignora claves que empiezan con `_` (notas), tiendas candidatas (`_candidata`) y las que no están en `TIENDAS`;
    expande las URL en lista (MemoryKings). Un ítem sin URL se salta con aviso; sin `canonical` válido es error de
    configuración (carga-scraper R5): la corrida no arranca. Tampoco con un índice `/subcategorias/` de MemoryKings,
    que no trae productos (SC-047).
    """
    try:
        datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise ConfigInvalida(f"no existe {ruta} (variable DE_URLS_PATH; ver TASK SC-001)") from e
    except ValueError as e:
        raise ConfigInvalida(f"{ruta} no es JSON válido") from e
    por_tienda: dict[str, list[dict]] = {}
    for codigo, tienda in datos.items():
        if codigo.startswith("_") or codigo not in TIENDAS or not isinstance(tienda, dict) or tienda.get("_candidata"):
            continue
        items: list[dict] = []
        for item in tienda.get("categories", []):
            urls = item.get("url")
            urls = [urls] if isinstance(urls, str) else list(urls or [])
            if not urls:
                logger.warning("Tienda %s, categoría %r: sin URL, se salta", codigo, item.get("name"))
                continue
            try:
                validar_item(item)
            except CategoriaInvalida as e:
                raise ConfigInvalida(f"tienda {codigo}: {e}") from e
            if codigo == "003" and any("/subcategorias/" in u for u in urls):
                raise ConfigInvalida(f"tienda 003, categoría {item.get('name')!r}: `/subcategorias/` es un índice sin "
                                     "productos; usa las URL `/listados/`")
            for u in urls:
                items.append({**{k: v for k, v in item.items() if not k.startswith("_")}, "url": u})
        if items:
            por_tienda[codigo] = items
    if not por_tienda:
        raise ConfigInvalida(f"{ruta} no define ninguna tienda cargable")
    return por_tienda
