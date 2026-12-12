"""Verificación de firmas según el estándar Standard Webhooks (lo usa pey).

Especificación: https://github.com/standard-webhooks/standard-webhooks
- Encabezados: webhook-id, webhook-timestamp (Unix s), webhook-signature.
- Contenido firmado: f"{webhook_id}.{webhook_timestamp}.{cuerpo_original}".
- Secreto simétrico: "whsec_" + base64(bytes aleatorios).
- Firma: base64(HMAC-SHA256(secreto, contenido)), en el encabezado como "v1,<firma>".
  Puede haber varias separadas por espacio (rotación de secretos).

Solo se usa la librería estándar.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from citas_cobros.application.errors import InvalidWebhookSignature

SECRET_PREFIX = "whsec_"  # noqa: S105 (prefijo, no es un secreto)
DEFAULT_TOLERANCE_SECONDS = 5 * 60  # mismo valor que usan las librerías oficiales


@dataclass(frozen=True, slots=True)
class VerifiedMessage:
    webhook_id: str
    timestamp: int
    body: bytes


def _header(headers: Mapping[str, str], name: str) -> str:
    # API Gateway puede entregar los encabezados con cualquier combinación de mayúsculas.
    for key, value in headers.items():
        if key.lower() == name:
            return value
    raise InvalidWebhookSignature(f"Falta el encabezado {name}.")


def _decode_secret(secret: str) -> bytes:
    raw = secret[len(SECRET_PREFIX) :] if secret.startswith(SECRET_PREFIX) else secret
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise InvalidWebhookSignature("El secreto del webhook no tiene un formato válido.") from exc


def sign(secret: str, webhook_id: str, timestamp: int, body: bytes) -> str:
    """Calcula la firma v1. Se usa en pruebas y para firmar avisos propios."""
    key = _decode_secret(secret)
    content = f"{webhook_id}.{timestamp}.".encode() + body
    digest = hmac.new(key, content, hashlib.sha256).digest()
    return "v1," + base64.b64encode(digest).decode()


def verify(
    headers: Mapping[str, str],
    body: bytes,
    secret: str,
    *,
    now: datetime | None = None,
    tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
) -> VerifiedMessage:
    """Lanza InvalidWebhookSignature si algo no cuadra. Nunca devuelve "medio válido"."""
    webhook_id = _header(headers, "webhook-id")
    raw_timestamp = _header(headers, "webhook-timestamp")
    signature_header = _header(headers, "webhook-signature")

    try:
        timestamp = int(raw_timestamp)
    except ValueError as exc:
        raise InvalidWebhookSignature("webhook-timestamp no es un número.") from exc

    current = int((now or datetime.now(UTC)).timestamp())
    if abs(current - timestamp) > tolerance_seconds:
        # Protege contra repetición de avisos viejos capturados por un atacante.
        raise InvalidWebhookSignature("El aviso está fuera del margen de tiempo permitido.")

    expected = sign(secret, webhook_id, timestamp, body).split(",", 1)[1]
    for entry in signature_header.split(" "):
        version, _, candidate = entry.partition(",")
        if version != "v1" or not candidate:
            continue
        if hmac.compare_digest(candidate.encode(), expected.encode()):  # tiempo constante
            return VerifiedMessage(webhook_id=webhook_id, timestamp=timestamp, body=body)

    raise InvalidWebhookSignature("La firma no coincide.")
