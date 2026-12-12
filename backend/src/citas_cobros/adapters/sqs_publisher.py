"""Publicador de avisos al sitio del negocio mediante una cola SQS.

La entrega real (firmar y hacer POST al WordPress del negocio, con reintentos y
cola de mensajes fallidos) la hace otra Lambda que lee esta cola. Así, un sitio
caído nunca bloquea ni hace fallar el procesamiento de un pago.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from citas_cobros.application.dto import ChargeView
from citas_cobros.domain import Charge
from citas_cobros.domain.tenant import Tenant

MESSAGE_VERSION = 1


def build_message(tenant: Tenant, charge: Charge, events: list[str], now: datetime) -> dict:
    view = ChargeView.from_charge(charge)
    return {
        "version": MESSAGE_VERSION,
        "tenantId": tenant.id,
        "callbackUrl": tenant.callback_url,
        "events": list(events),
        "occurredAt": now.isoformat(),
        "charge": {
            "id": view.id,
            "bookingRef": view.booking_ref,
            "status": view.status,
            "method": view.method,
            "amount": view.amount,
            "paidAt": view.paid_at,
            "reviewReason": view.review_reason,
            "trackingKey": view.tracking_key,
            "totalReceived": view.total_received,
            "extraPayments": view.extra_payments,
            "livemode": view.livemode,
            "version": charge.version,
        },
    }


class SqsEventPublisher:
    def __init__(self, client: Any, queue_url: str, *, clock=lambda: datetime.now(UTC)) -> None:
        self._client = client
        self._queue_url = queue_url
        self._clock = clock

    def publish(self, tenant: Tenant, charge: Charge, events: list[str]) -> None:
        if not events:
            return
        message = build_message(tenant, charge, events, self._clock())
        self._client.send_message(
            QueueUrl=self._queue_url,
            MessageBody=json.dumps(message, separators=(",", ":")),
            MessageAttributes={
                "tenantId": {"DataType": "String", "StringValue": tenant.id},
                "chargeId": {"DataType": "String", "StringValue": charge.id},
            },
        )
