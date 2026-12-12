"""Proveedor simulado para el modo prueba.

Genera mensajes de cobro que se ven como los reales pero NO se pueden pagar:
el QR contiene un texto que dice que es de prueba y ningún banco lo acepta.
Los pagos se simulan con el caso de uso SimulatePayment; aquí nunca se llama a pey.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping

from citas_cobros.application.errors import InvalidWebhookSignature
from citas_cobros.application.ports import (
    PaymentNotification,
    ProviderChargeRequest,
    ProviderChargeResult,
    ProviderTransaction,
)


class SimulatedPaymentProvider:
    def _new_id(self, kind: str) -> str:
        return f"test_{kind}_{uuid.uuid4().hex[:16]}"

    def create_qr(self, api_key: str, req: ProviderChargeRequest) -> ProviderChargeResult:
        provider_id = self._new_id("qr")
        payload = {
            "modo": "PRUEBA",
            "aviso": "Este QR no se puede pagar",
            "id": provider_id,
            "monto": str(req.amount),
        }
        return ProviderChargeResult(
            provider_charge_id=provider_id, qr_string=json.dumps(payload, ensure_ascii=False)
        )

    def create_push(self, api_key: str, req: ProviderChargeRequest) -> ProviderChargeResult:
        # No se envía nada al celular: en modo prueba no hay notificaciones reales.
        return ProviderChargeResult(provider_charge_id=self._new_id("pn"))

    def create_link(self, api_key: str, req: ProviderChargeRequest) -> ProviderChargeResult:
        provider_id = self._new_id("link")
        # Sin página de pago real: la URL es de un dominio que no existe (.invalid) y el pago
        # se simula desde el panel o la API.
        return ProviderChargeResult(
            provider_charge_id=provider_id,
            payment_url=f"https://prueba.invalid/link/{provider_id}",
        )

    def fetch_transaction(self, api_key: str, transaction_id: str) -> ProviderTransaction | None:
        return None

    def parse_webhook(
        self, headers: Mapping[str, str], raw_body: bytes, webhook_secret: str
    ) -> PaymentNotification | None:
        raise InvalidWebhookSignature("El proveedor simulado no recibe avisos externos.")
