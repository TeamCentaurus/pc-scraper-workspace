"""Diagnóstico de una página que dio error HTTP o 0 productos (SC-045, sobre salud-y-reparacion R3).

Solo describe lo que la corrida YA recibió: aquí no hay red. Nunca registra cookies ni cabeceras fuera de la lista.
"""

from __future__ import annotations

import html
import logging
import re
from typing import Any, Mapping, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

logger = logging.getLogger(__name__)

CABECERAS = ("server", "cf-ray", "cf-mitigated", "content-type", "retry-after")
MAX_TEXTO = 200
_TITULO = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def titulo(cuerpo: Optional[str]) -> Optional[str]:
    hallado = _TITULO.search(cuerpo or "")
    return " ".join(html.unescape(hallado.group(1)).split())[:MAX_TEXTO] if hallado else None


def url_segura(url: Optional[str], pedida: str = "") -> Optional[str]:
    """Sin usuario ni fragmento, y con `***` en los parámetros que no iban en la URL pedida (tokens de desafío)."""
    if not url:
        return None
    partes = urlsplit(url)
    propios = {k for k, _ in parse_qsl(urlsplit(pedida).query, keep_blank_values=True)}
    consulta = urlencode(
        [(k, v if k in propios else "***") for k, v in parse_qsl(partes.query, keep_blank_values=True)], safe="*")
    return urlunsplit((partes.scheme, partes.netloc.rsplit("@", 1)[-1], partes.path, consulta, ""))


def diagnosticar(
    tienda: str,
    url: str,
    motivo: str,
    *,
    url_final: Optional[str] = None,
    status: Optional[int] = None,
    cuerpo: Optional[str] = None,
    tamano: Optional[int] = None,
    cabeceras: Optional[Mapping[str, str]] = None,
    nivel: int = logging.WARNING,
    **extra: Any,
) -> dict[str, Any]:
    """Registra una línea en el log y devuelve los mismos datos (van al `indice.json` de la copia)."""
    minusculas = {str(k).lower(): str(v)[:MAX_TEXTO] for k, v in (cabeceras or {}).items()}
    if tamano is None and cuerpo is not None:
        tamano = len(cuerpo.encode("utf-8", errors="replace"))
    info = {
        "tienda": tienda, "motivo": motivo, "url": url_segura(url, url), "url_final": url_segura(url_final, url),
        "status": status, "bytes": tamano, "titulo": titulo(cuerpo),
        "cabeceras": {k: minusculas[k] for k in CABECERAS if k in minusculas}, **extra,
    }
    logger.log(nivel, "Diagnóstico %s", " ".join(f"{k}={v!r}" for k, v in info.items()))
    return info


def de_respuesta(tienda: str, url: str, motivo: str, respuesta: Any, **kwargs) -> dict[str, Any]:
    """`diagnosticar` a partir de una respuesta de `requests`."""
    contenido = getattr(respuesta, "content", None)
    return diagnosticar(
        tienda, url, motivo,
        url_final=getattr(respuesta, "url", None),
        status=getattr(respuesta, "status_code", None),
        cuerpo=getattr(respuesta, "text", None),
        tamano=len(contenido) if contenido is not None else None,
        cabeceras=getattr(respuesta, "headers", None),
        **kwargs,
    )
