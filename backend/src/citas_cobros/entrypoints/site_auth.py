"""Autenticación de las peticiones que hace el sitio WordPress al motor de cobros.

Esquema (versión v1), inspirado en Standard Webhooks pero firmando también el
método y la ruta, para que una firma capturada de un GET no sirva para leer otro
cobro ni para otra operación:

    contenido = f"{request_id}.{timestamp}.{METODO} {ruta}\\n" + cuerpo
    firma     = base64(HMAC-SHA256(secreto_del_sitio, contenido))

Encabezados que manda el plugin:
    X-Citas-Tenant:     id del negocio
    X-Citas-Request-Id: valor único por petición
    X-Citas-Timestamp:  segundos Unix
    X-Citas-Signature:  "v1,<firma>"

La ruta es la que ve API Gateway sin el nombre de la etapa (p. ej. "/v1/charges").
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
from collections.abc import Mapping
from datetime import UTC, datetime

from citas_cobros.application.errors import InvalidWebhookSignature

TOLERANCE_SECONDS = 5 * 60


class SiteAuthError(InvalidWebhookSignature):
    pass


def header(headers: Mapping[str, str] | None, name: str) -> str | None:
    for key, value in (headers or {}).items():
        if key.lower() == name.lower():
            return value
    return None


def _key(secret: str) -> bytes:
    raw = secret.removeprefix("whsec_")
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise SiteAuthError("Secreto del sitio mal formado.") from exc


def sign(secret: str, request_id: str, timestamp: int, method: str, path: str, body: bytes) -> str:
    content = f"{request_id}.{timestamp}.{method.upper()} {path}\n".encode() + body
    digest = hmac.new(_key(secret), content, hashlib.sha256).digest()
    return "v1," + base64.b64encode(digest).decode()


def verify(
    headers: Mapping[str, str] | None,
    *,
    method: str,
    path: str,
    body: bytes,
    secret: str,
    now: datetime | None = None,
) -> None:
    request_id = header(headers, "X-Citas-Request-Id")
    raw_ts = header(headers, "X-Citas-Timestamp")
    signature = header(headers, "X-Citas-Signature")
    if not request_id or not raw_ts or not signature:
        raise SiteAuthError("Faltan encabezados de autenticación.")
    try:
        timestamp = int(raw_ts)
    except ValueError as exc:
        raise SiteAuthError("Marca de tiempo inválida.") from exc
    current = int((now or datetime.now(UTC)).timestamp())
    if abs(current - timestamp) > TOLERANCE_SECONDS:
        raise SiteAuthError("Petición fuera del margen de tiempo.")
    expected = sign(secret, request_id, timestamp, method, path, body)
    for candidate in signature.split(" "):
        if hmac.compare_digest(candidate.encode(), expected.encode()):
            return
    raise SiteAuthError("Firma inválida.")
