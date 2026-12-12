"""Lambda que entrega los avisos al sitio WordPress de cada negocio.

Lee la cola SQS. Por cada mensaje:
1. Obtiene el secreto del sitio del negocio.
2. Firma el aviso con Standard Webhooks (el plugin lo verifica igual que nosotros
   verificamos a pey). webhook-id = "{chargeId}.v{version}" es estable entre
   reintentos, así el sitio puede descartar repetidos.
3. Hace POST a la URL del sitio.

Si el sitio no responde 2xx, el mensaje se marca como fallido (respuesta parcial
de lote) y SQS lo reintenta; tras varios intentos pasa a la cola de fallidos (DLQ).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from citas_cobros.adapters import standard_webhooks
from citas_cobros.adapters.pey import HttpResponse, urllib_transport

from . import container, logs

logs.configure()
logger = logging.getLogger("citas_cobros.notifier")

TIMEOUT_SECONDS = 8.0
USER_AGENT = "citas-cobros-notifier/0.1"

transport: Callable[..., HttpResponse] = urllib_transport
clock: Callable[[], datetime] = lambda: datetime.now(UTC)  # noqa: E731


def deliver(message: dict[str, Any]) -> None:
    tenant_id = message["tenantId"]
    secret = container.get().secrets.tenant_secrets(tenant_id).site_signing_secret
    body = json.dumps(
        {
            "type": "charge.updated",
            "events": message["events"],
            "charge": message["charge"],
            "occurredAt": message["occurredAt"],
        },
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode()
    webhook_id = f"{message['charge']['id']}.v{message['charge']['version']}"
    timestamp = int(clock().timestamp())
    headers = {
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
        "webhook-id": webhook_id,
        "webhook-timestamp": str(timestamp),
        "webhook-signature": standard_webhooks.sign(secret, webhook_id, timestamp, body),
    }
    response = transport("POST", message["callbackUrl"], headers, body, TIMEOUT_SECONDS)
    if not 200 <= response.status < 300:
        raise RuntimeError(f"El sitio respondió {response.status}")


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    failures = []
    for record in event.get("Records", []):
        message_id = record.get("messageId")
        try:
            message = json.loads(record["body"])
            deliver(message)
            logger.info(
                "Aviso entregado",
                extra={"tenant": message.get("tenantId"), "charge": message["charge"]["id"]},
            )
        except Exception as exc:  # noqa: BLE001 — cada mensaje se reintenta por separado
            logger.warning(
                "No se pudo entregar el aviso", extra={"message_id": message_id, "reason": str(exc)}
            )
            failures.append({"itemIdentifier": message_id})
    return {"batchItemFailures": failures}
