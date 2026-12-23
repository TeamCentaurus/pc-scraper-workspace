"""Aviso al terminar la corrida (spec salud-y-reparacion R4, D1; SC-041). Correo en la fase 1.

El envío va detrás de la interfaz `Canal` (`enviar(asunto, cuerpo)`), para sumar Telegram sin tocar los chequeos.
El mensaje solo lleva códigos de chequeo, nombres de error y rutas: nunca datos personales ni secretos.
"""

from __future__ import annotations

import logging
import os
import smtplib
import ssl
from dataclasses import dataclass, field
from datetime import date
from email.message import EmailMessage
from typing import Any, Mapping, Optional, Protocol, Sequence

from pc_scraper.registro import TIENDAS

logger = logging.getLogger(__name__)

VARIABLES_CORREO = ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "ALERTA_REMITENTE", "ALERTA_DESTINO")
TIMEOUT = 30


class Canal(Protocol):
    def enviar(self, asunto: str, cuerpo: str) -> None: ...


@dataclass(frozen=True)
class CanalCorreo:
    """SMTP con STARTTLS (Amazon SES o Gmail con contraseña de aplicación)."""

    host: str
    port: int
    usuario: str
    password: str = field(repr=False)
    remitente: str = field(repr=False)
    destino: str = field(repr=False)
    smtp: Any = smtplib.SMTP

    def enviar(self, asunto: str, cuerpo: str) -> None:
        mensaje = EmailMessage()
        mensaje["Subject"], mensaje["From"], mensaje["To"] = asunto, self.remitente, self.destino
        mensaje.set_content(cuerpo)
        with self.smtp(self.host, self.port, timeout=TIMEOUT) as servidor:
            servidor.starttls(context=ssl.create_default_context())
            servidor.login(self.usuario, self.password)
            servidor.send_message(mensaje)


def canal_desde_entorno(env: Optional[Mapping[str, str]] = None) -> Optional[CanalCorreo]:
    """Sin las variables de correo no hay aviso (se registra), pero la corrida sigue."""
    env = os.environ if env is None else env
    faltan = [k for k in VARIABLES_CORREO if not env.get(k)]
    if faltan:
        logger.warning("Sin aviso por correo: faltan %s", ", ".join(faltan))  # solo nombres
        return None
    try:
        port = int(env.get("SMTP_PORT") or 587)
    except ValueError:
        logger.warning("Sin aviso por correo: SMTP_PORT no es un número")
        return None
    return CanalCorreo(env["SMTP_HOST"], port, env["SMTP_USER"], env["SMTP_PASSWORD"], env["ALERTA_REMITENTE"],
                       env["ALERTA_DESTINO"])


def componer(run_id: int, fecha: date, stores: Mapping[str, Mapping[str, Any]],
             fallos: Sequence[str] = ()) -> Optional[tuple[str, str]]:
    """(asunto, cuerpo) con las tiendas en `error` o `degraded` y otros `fallos`; None si no hay nada que avisar."""
    lineas: list[str] = []
    for codigo, s in stores.items():
        if s.get("status") not in ("error", "degraded"):
            continue
        lineas.append(f"{TIENDAS.get(codigo, codigo)}: {s['status']}")
        if s.get("error"):
            lineas.append(f"  error: {s['error']}")
        for c in s.get("checks") or []:
            lineas.append(f"  {c['id']}: {c['value']} (umbral {c['threshold']})")
        if "products" in s:  # la entrada de `homologar` no es una tienda
            lineas.append(f"  productos: {s.get('products')} (antes: {s.get('products_prev')})")
        if s.get("snapshot"):
            lineas.append(f"  copia: {s['snapshot']}")
    lineas.extend(fallos)
    if not lineas:
        return None
    return f"CompuFinder: avisos en la corrida {run_id} del {fecha.isoformat()}", "\n".join(lineas) + "\n"


def avisar(canal: Optional[Canal], mensaje: Optional[tuple[str, str]]) -> None:
    """Envía si hay canal y mensaje. Un fallo del correo no falla la corrida."""
    if canal is None or mensaje is None:
        return
    try:
        canal.enviar(*mensaje)
    except Exception as e:  # el texto de la excepción puede llevar direcciones: solo el tipo
        logger.error("No se pudo enviar el aviso: %s", type(e).__name__)
