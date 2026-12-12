"""Lambda que recibe los avisos de pago de pey.

Ruta: POST /webhooks/pey/{tenantId}  (una URL por negocio, porque pey permite
un solo webhook por llave de API y cada negocio tiene su propia llave).

Respuestas:
    200 → procesado, repetido o ignorado (pey no debe reintentar)
    401 → firma inválida o negocio desconocido
    409 → todavía no encontramos el cobro o pey aún no confirma el pago; pey debe reintentar
    5xx → error temporal; pey debe reintentar
"""

from __future__ import annotations

import logging
from typing import Any

from citas_cobros.adapters.ssm_secrets import SecretsNotConfigured
from citas_cobros.application.errors import (
    ChargeNotFound,
    InvalidWebhookSignature,
    PaymentNotConfirmed,
)

from . import container, logs
from .http import error, guarded, raw_body, respond

logs.configure()
logger = logging.getLogger("citas_cobros.webhooks")


@guarded
def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    request_id = getattr(context, "aws_request_id", None)
    tenant_id = (event.get("pathParameters") or {}).get("tenantId", "")
    try:
        result = (
            container.get()
            .handle_payment_webhook()
            .execute(tenant_id, event.get("headers") or {}, raw_body(event))
        )
    except SecretsNotConfigured as exc:
        raise InvalidWebhookSignature("No autorizado.") from exc
    except ChargeNotFound:
        logger.warning("Aviso de pago sin cobro todavía", extra={"tenant": tenant_id})
        return error(409, "RETRY_LATER", "Cobro no encontrado todavía.", request_id)
    except PaymentNotConfirmed as exc:
        logger.warning(
            "pey aún no confirma el pago", extra={"tenant": tenant_id, "reason": str(exc)}
        )
        return error(409, "RETRY_LATER", "Pago aún no confirmado por pey.", request_id)

    logger.info(
        "Aviso de pago",
        extra={"tenant": tenant_id, "outcome": result.outcome, "charge": result.charge_id},
    )
    return respond(200, {"ok": True, "outcome": result.outcome}, request_id)
