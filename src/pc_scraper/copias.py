"""Copias de lo descargado cuando una tienda falla (spec salud-y-reparacion R3, D4; SC-041).

Solo guarda lo que la corrida YA descargó: aquí no hay red.
"""

from __future__ import annotations

import logging
import shutil
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Optional

from pc_scraper.registro import TIENDAS

logger = logging.getLogger(__name__)

CARPETA = "snapshots"
MAX_PAGINAS = 5
DIAS_RETENCION = 30


def _slug(codigo: str) -> str:
    return TIENDAS[codigo].lower().replace(" ", "-")


class Capturas:
    """En memoria, las primeras `MAX_PAGINAS` páginas de listado de cada tienda."""

    def __init__(self) -> None:
        self._paginas: dict[str, list[tuple[str, str]]] = {}

    def receptor(self, codigo: str) -> Callable[[str, str], None]:
        def _guardar(contenido: str, extension: str) -> None:
            paginas = self._paginas.setdefault(codigo, [])
            if len(paginas) < MAX_PAGINAS:
                paginas.append((extension, contenido))

        return _guardar

    def escribir(self, codigo: str, base: Path, fecha: date) -> Optional[str]:
        """Ruta relativa `snapshots/<fecha>/<tienda>/`, o None si no hay nada que guardar o no se pudo escribir."""
        paginas = self._paginas.get(codigo)
        if not paginas:
            return None
        destino = Path(base) / fecha.isoformat() / _slug(codigo)
        try:
            shutil.rmtree(destino, ignore_errors=True)  # otra corrida del mismo día
            destino.mkdir(parents=True, exist_ok=True)
            for i, (extension, contenido) in enumerate(paginas, start=1):
                (destino / f"pagina-{i}.{extension}").write_text(contenido, encoding="utf-8")
        except OSError as e:  # la copia nunca tumba la corrida
            logger.error("No se pudo guardar la copia de la tienda %s: %s", codigo, type(e).__name__)
            return None
        return f"{CARPETA}/{fecha.isoformat()}/{_slug(codigo)}/"


def purgar(base: Path, hoy: date) -> None:
    """Borra las carpetas de fecha con más de `DIAS_RETENCION` días. No toca nada que no sea `AAAA-MM-DD`."""
    base = Path(base)
    if not base.is_dir():
        return
    for carpeta in base.iterdir():
        try:
            fecha = date.fromisoformat(carpeta.name)
        except ValueError:
            continue
        if carpeta.is_dir() and hoy - fecha > timedelta(days=DIAS_RETENCION):
            shutil.rmtree(carpeta, ignore_errors=True)
