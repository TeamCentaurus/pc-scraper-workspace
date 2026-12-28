"""Copias de lo descargado cuando una tienda falla (spec salud-y-reparacion R3, D4; SC-041, SC-045).

Solo guarda lo que la corrida YA descargó: aquí no hay red hacia las tiendas. Las páginas que dieron error o 0
productos van primero. Con `SNAPSHOTS_BUCKET`, además se suben a S3 (el disco de Fargate muere con la tarea).
"""

from __future__ import annotations

import json
import logging
import os
import shutil
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from pc_scraper.registro import TIENDAS

logger = logging.getLogger(__name__)

CARPETA = "snapshots"
MAX_PAGINAS = 5  # R3
MAX_PAGINAS_DIAGNOSTICO = 40  # corrida de solo diagnóstico: interesa ver todas las categorías
DIAS_RETENCION = 30
_TIPOS = {"html": "text/html; charset=utf-8", "json": "application/json; charset=utf-8"}


def _slug(codigo: str) -> str:
    return TIENDAS[codigo].lower().replace(" ", "-")


class SubidorS3:
    """Sube las copias. Credenciales: solo la cadena estándar de boto3 (rol de la tarea). Nunca lanza."""

    def __init__(self, bucket: str, prefijo: str = "", cliente: Any = None) -> None:
        self.bucket, self.prefijo, self._cliente = bucket, prefijo.strip("/"), cliente

    def _s3(self) -> Any:
        if self._cliente is None:
            import boto3
            from botocore.config import Config

            self._cliente = boto3.client(
                "s3", config=Config(connect_timeout=10, read_timeout=30, retries={"max_attempts": 3}))
        return self._cliente

    def subir(self, ruta: str, archivos: list[tuple[str, str, str]]) -> int:
        """`archivos` = (nombre, extensión, contenido) bajo `ruta`. Devuelve cuántos se subieron."""
        subidos = 0
        base = "/".join(p for p in (self.prefijo, ruta.strip("/")) if p)
        for nombre, extension, contenido in archivos:
            try:
                self._s3().put_object(
                    Bucket=self.bucket, Key=f"{base}/{nombre}", Body=contenido.encode("utf-8", errors="replace"),
                    ContentType=_TIPOS.get(extension, "text/plain; charset=utf-8"),
                )
                subidos += 1
            except Exception as e:  # la copia nunca tumba la corrida
                respuesta = getattr(e, "response", None)
                codigo = respuesta.get("Error", {}).get("Code") if isinstance(respuesta, dict) else None
                logger.warning("No se pudo subir %s/%s a S3: %s %s", base, nombre, type(e).__name__, codigo or "")
        if subidos:
            logger.info("%d archivos subidos a s3://%s/%s/", subidos, self.bucket, base)
        return subidos


def subidor_desde_entorno(env: Optional[Mapping[str, str]] = None) -> Optional[SubidorS3]:
    """`SNAPSHOTS_BUCKET` (y `SNAPSHOTS_PREFIX`, opcional). Sin bucket no se sube nada."""
    env = os.environ if env is None else env
    bucket = env.get("SNAPSHOTS_BUCKET")
    return SubidorS3(bucket, env.get("SNAPSHOTS_PREFIX") or "") if bucket else None


class Capturas:
    """En memoria, por tienda: las páginas que fallaron y las primeras descargadas, hasta `max_paginas` de cada una."""

    def __init__(self, max_paginas: int = MAX_PAGINAS) -> None:
        self.max_paginas = max_paginas
        self._paginas: dict[str, list[tuple[str, str]]] = {}
        self._fallidas: dict[str, list[tuple[str, str]]] = {}
        self._indice: dict[str, list[dict]] = {}

    def receptor(self, codigo: str) -> Callable[[str, str], None]:
        def _guardar(contenido: str, extension: str) -> None:
            paginas = self._paginas.setdefault(codigo, [])
            if len(paginas) < self.max_paginas:
                paginas.append((extension, contenido))

        return _guardar

    def receptor_fallo(self, codigo: str) -> Callable[[Optional[str], str, dict], None]:
        """Página con error HTTP o 0 productos. `contenido` es None si no llegó ninguna respuesta."""

        def _guardar(contenido: Optional[str], extension: str, info: dict) -> None:
            entrada = {**info, "archivo": None}
            self._indice.setdefault(codigo, []).append(entrada)
            if contenido is None:
                return
            normales = self._paginas.get(codigo, [])
            if (extension, contenido) in normales:  # ya entregada por `al_descargar`: no se guarda dos veces
                normales.remove((extension, contenido))
            fallidas = self._fallidas.setdefault(codigo, [])
            if len(fallidas) < self.max_paginas:
                fallidas.append((extension, contenido))
                entrada["archivo"] = f"fallo-{len(fallidas)}.{extension}"

        return _guardar

    def hay_fallos(self, codigo: str) -> bool:
        return bool(self._indice.get(codigo))

    def _archivos(self, codigo: str, solo_fallidas: bool) -> list[tuple[str, str, str]]:
        fallidas = self._fallidas.get(codigo, [])
        archivos = [(f"fallo-{i}.{ext}", ext, c) for i, (ext, c) in enumerate(fallidas, start=1)]
        if not solo_fallidas:
            resto = self._paginas.get(codigo, [])[: self.max_paginas - len(fallidas)]
            archivos += [(f"pagina-{i}.{ext}", ext, c) for i, (ext, c) in enumerate(resto, start=1)]
        if self._indice.get(codigo):
            archivos.append(("indice.json", "json", json.dumps(self._indice[codigo], ensure_ascii=False, indent=1)))
        return archivos

    def escribir(
        self, codigo: str, base: Path, fecha: date, *, solo_fallidas: bool = False,
        subidor: Optional[SubidorS3] = None, marca: str = "",
    ) -> Optional[str]:
        """Ruta relativa `snapshots/<fecha>/<tienda>/`, o None si no hay nada que guardar o no quedó en ningún lado.

        En S3 la clave es `<prefijo>/<ruta>/<marca>/<archivo>`: `marca` (hora de la corrida) evita que una segunda
        corrida del día pise a la primera.
        """
        archivos = self._archivos(codigo, solo_fallidas)
        if not archivos:
            return None
        ruta = f"{CARPETA}/{fecha.isoformat()}/{_slug(codigo)}/"
        destino = Path(base) / fecha.isoformat() / _slug(codigo)
        local = True
        try:
            shutil.rmtree(destino, ignore_errors=True)  # otra corrida del mismo día
            destino.mkdir(parents=True, exist_ok=True)
            for nombre, _, contenido in archivos:
                (destino / nombre).write_text(contenido, encoding="utf-8", errors="replace")
        except OSError as e:  # la copia nunca tumba la corrida
            logger.error("No se pudo guardar la copia de la tienda %s: %s", codigo, type(e).__name__)
            local = False
        subidos = subidor.subir(ruta + marca, archivos) if subidor else 0
        return ruta if local or subidos else None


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
