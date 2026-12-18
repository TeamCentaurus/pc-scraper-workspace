"""Cierre del pipeline (spec carga-scraper R10, R11, R12, D2; SC-031, SC-032).

Después de una corrida `ok` o `partial`: 1) el backend refresca estadísticas, agrupa y pone `finished_at`
(`POST <PIPELINE_URL>/scrape-runs/<id>/close/` con `x-pipeline-secret`); 2) solo si fue 2xx, el scraper pide al
front invalidar la caché (`POST <REVALIDATE_URL>` con `x-revalidate-secret`). El scraper no replica el SQL del backend.
Los secretos vienen del entorno y nunca se registran en logs.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)

# (conexión, lectura). El backend corre el cierre en un servicio interno aparte con `gunicorn --timeout 900`: la
# lectura debe esperar un poco más (900 + 60 s de margen) o cortaríamos un cierre que sí termina. Si cambia ese
# valor en el backend, cambia aquí.
BACKEND_GUNICORN_TIMEOUT = 900
TIMEOUT_CIERRE = (10, BACKEND_GUNICORN_TIMEOUT + 60)
TIMEOUT_REVALIDATE = 10
_MENSAJES_HTTP = {
    403: "revisar PIPELINE_SECRET (el backend rechazó el secreto)",
    404: "ruta no encontrada: revisar PIPELINE_URL y el id de la corrida",
    409: "la corrida no está en un estado cerrable o ya se está cerrando",
    500: "error interno del backend al cerrar (revisar sus logs; la corrida sigue sin finished_at)",
}
REINTENTOS_REVALIDATE = 3


class CierreFallido(RuntimeError):
    """B5: el backend no pudo cerrar la corrida (no se revalida; `finished_at` queda nulo)."""


@dataclass(frozen=True)
class ConfigCierre:
    pipeline_url: str  # p. ej. http://django:8000/api/v1/internal
    pipeline_secret: str
    revalidate_url: str  # p. ej. http://next:3000/api/revalidate
    revalidate_secret: str

    @classmethod
    def desde_entorno(cls, env=None) -> "ConfigCierre":
        from urllib.parse import urlparse

        env = os.environ if env is None else env
        faltan = [k for k in ("PIPELINE_URL", "PIPELINE_SECRET", "REVALIDATE_URL", "REVALIDATE_SECRET") if not env.get(k)]
        if faltan:
            raise KeyError(f"faltan variables de entorno: {', '.join(faltan)}")  # solo nombres, nunca valores
        for nombre in ("PIPELINE_URL", "REVALIDATE_URL"):  # R12: las credenciales van en variables aparte
            u = urlparse(env[nombre])
            if u.username is not None or u.password is not None:
                raise ValueError(f"{nombre} no puede llevar usuario:clave en la URL")
        return cls(env["PIPELINE_URL"].rstrip("/"), env["PIPELINE_SECRET"], env["REVALIDATE_URL"], env["REVALIDATE_SECRET"])

    def __repr__(self) -> str:  # sin secretos en logs ni tracebacks
        return f"ConfigCierre(pipeline_url={self.pipeline_url!r}, revalidate_url={self.revalidate_url!r}, secretos=***)"


@dataclass(frozen=True)
class ResultadoCierre:
    cerrado: bool
    revalidado: bool
    motivo: Optional[str] = None


def _codigo(e: Exception) -> Optional[int]:
    resp = getattr(e, "response", None)
    return getattr(resp, "status_code", None)


def _exigir_2xx(resp) -> None:
    """Con `allow_redirects=False` un 3xx no lo detecta `raise_for_status`: aquí también es fallo."""
    if 300 <= resp.status_code < 400:
        import requests

        raise requests.HTTPError(f"redirección {resp.status_code}", response=resp)
    resp.raise_for_status()


def cerrar_pipeline(run_id: int, status: str, cfg: ConfigCierre, http=None, espera: float = 2.0) -> ResultadoCierre:
    """R10. `http` es un módulo/sesión con `.post` (por defecto `requests`); en los tests se simula.

    - `failed`: no se cierra ni se revalida (R9, E5).
    - Cierre del backend no 2xx o con error de red: `CierreFallido` (B5), sin revalidar.
    - Revalidate con timeout y 3 reintentos; si falla, la corrida queda cerrada igual (R11, B4).
    """
    if status not in ("ok", "partial"):
        logger.warning("Corrida %s con status %r: no se cierra el pipeline ni se revalida", run_id, status)
        return ResultadoCierre(False, False, f"status {status}")
    if http is None:
        import requests as http  # noqa: PLC0415

    url = f"{cfg.pipeline_url}/scrape-runs/{run_id}/close/"
    try:
        resp = http.post(url, headers={"x-pipeline-secret": cfg.pipeline_secret}, timeout=TIMEOUT_CIERRE,
                         allow_redirects=False)
        _exigir_2xx(resp)
    except Exception as e:
        codigo = _codigo(e)
        detalle = _MENSAJES_HTTP.get(codigo, "error de red o respuesta inesperada") if codigo else "error de red"
        logger.error("El backend no pudo cerrar la corrida %s (HTTP %s: %s); no se revalida", run_id,
                     codigo or "-", detalle)
        raise CierreFallido(f"cierre de la corrida {run_id}: HTTP {codigo or '-'}") from e

    for intento in range(REINTENTOS_REVALIDATE):
        try:
            r = http.post(cfg.revalidate_url, json={"tags": ["catalog"]},
                          headers={"x-revalidate-secret": cfg.revalidate_secret}, timeout=TIMEOUT_REVALIDATE,
                          allow_redirects=False)
            _exigir_2xx(r)
            return ResultadoCierre(True, True)
        except Exception as e:
            logger.warning("Revalidate falló (intento %d/%d, HTTP %s)", intento + 1, REINTENTOS_REVALIDATE,
                           _codigo(e) or "-")
            if intento < REINTENTOS_REVALIDATE - 1:
                time.sleep(espera * (intento + 1))
    logger.error("Revalidate no respondió: la caché del front expira sola (perfil `scrape`, 6 h)")
    return ResultadoCierre(True, False, "revalidate caído")
