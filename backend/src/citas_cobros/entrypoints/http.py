"""Utilidades para eventos de API Gateway (REST, integración proxy)."""

from __future__ import annotations

import base64
import json
import logging
from collections.abc import Callable
from dataclasses import asdict, is_dataclass
from typing import Any

from citas_cobros.application.errors import (
    ChargeNotFound,
    ConcurrencyConflict,
    InvalidWebhookSignature,
    NotInTestMode,
    PaymentProviderError,
    TenantDisabled,
    TenantNotFound,
)
from citas_cobros.domain import DomainError, InvalidTransition

logger = logging.getLogger(__name__)

SECURITY_HEADERS = {
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
}


def raw_body(event: dict[str, Any]) -> bytes:
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        return base64.b64decode(body)
    return body.encode("utf-8")


def json_body(event: dict[str, Any]) -> dict[str, Any]:
    raw = raw_body(event)
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("El cuerpo no es JSON válido.") from exc
    if not isinstance(data, dict):
        raise ValueError("El cuerpo debe ser un objeto JSON.")
    return data


def respond(status: int, payload: Any, request_id: str | None = None) -> dict[str, Any]:
    if is_dataclass(payload):
        payload = asdict(payload)
    headers = dict(SECURITY_HEADERS)
    if request_id:
        headers["X-Request-Id"] = request_id
    return {
        "statusCode": status,
        "headers": headers,
        "body": json.dumps(payload, ensure_ascii=False, default=str),
    }


def error(status: int, error_type: str, message: str, request_id: str | None, **extra) -> dict:
    body = {"error": {"type": error_type, "message": message, "requestId": request_id, **extra}}
    return respond(status, body, request_id)


# Orden importa: las subclases van antes que sus padres.
_ERROR_MAP: list[tuple[type[Exception], int, str]] = [
    (InvalidWebhookSignature, 401, "UNAUTHORIZED"),
    (TenantDisabled, 403, "TENANT_DISABLED"),
    (ChargeNotFound, 404, "NOT_FOUND"),
    (InvalidTransition, 409, "INVALID_STATE"),
    (NotInTestMode, 409, "NOT_IN_TEST_MODE"),
    (ConcurrencyConflict, 409, "CONFLICT"),
    (DomainError, 400, "INVALID_REQUEST"),
    (ValueError, 400, "INVALID_REQUEST"),
]


def guarded(handler: Callable[[dict, Any], dict]) -> Callable[[dict, Any], dict]:
    """Convierte excepciones conocidas en respuestas HTTP con formato uniforme."""

    def wrapper(event: dict, context: Any) -> dict:
        request_id = getattr(context, "aws_request_id", None)
        try:
            return handler(event, context)
        except PaymentProviderError as exc:
            logger.warning("Fallo del proveedor de pagos", extra={"retryable": exc.retryable})
            return error(
                502, "PAYMENT_PROVIDER_ERROR", str(exc), request_id, retryable=exc.retryable
            )
        except TenantNotFound:
            # No se revela si el negocio existe: mismo error que una firma mala.
            return error(401, "UNAUTHORIZED", "No autorizado.", request_id)
        except Exception as exc:  # noqa: BLE001
            for exc_type, status, error_type in _ERROR_MAP:
                if isinstance(exc, exc_type):
                    if status >= 500 or status == 401:
                        logger.warning("Petición rechazada", extra={"type": error_type})
                    return error(status, error_type, str(exc), request_id)
            logger.exception("Error inesperado")
            return error(500, "INTERNAL_ERROR", "Error interno.", request_id)

    return wrapper
