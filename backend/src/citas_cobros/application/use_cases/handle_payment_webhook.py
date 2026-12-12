"""Caso de uso: procesar el aviso de pago que manda pey (webhook).

El aviso firmado solo dispara la revisión. Antes de marcar algo como pagado se
consulta la transacción directamente en pey y se comprueba que:
  1. está PAID,
  2. pertenece a este cobro (id del QR/link/solicitud y nuestro chargeId en la metadata),
y se usa el importe que reporta pey, no el del aviso.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping

from citas_cobros.application.dto import WebhookResult
from citas_cobros.application.errors import ChargeNotFound, PaymentMismatch, PaymentNotConfirmed
from citas_cobros.application.ports import (
    ChargeRepository,
    EventPublisher,
    PaymentNotification,
    PaymentProvider,
    ProcessedEventLog,
    ProviderTransaction,
    SecretStore,
    TenantRepository,
)
from citas_cobros.domain import Charge, ChargeMethod

from ._common import load_tenant, notifiable

logger = logging.getLogger(__name__)


class HandlePaymentWebhook:
    def __init__(
        self,
        *,
        tenants: TenantRepository,
        secrets: SecretStore,
        charges: ChargeRepository,
        provider: PaymentProvider,
        events_log: ProcessedEventLog,
        publisher: EventPublisher,
    ) -> None:
        self._tenants = tenants
        self._secrets = secrets
        self._charges = charges
        self._provider = provider
        self._events_log = events_log
        self._publisher = publisher

    def execute(self, tenant_id: str, headers: Mapping[str, str], raw_body: bytes) -> WebhookResult:
        # Un negocio desactivado sigue recibiendo pagos: el dinero ya se movió y no se pierde.
        tenant = load_tenant(self._tenants, tenant_id, require_active=False)
        secrets = self._secrets.tenant_secrets(tenant.id)

        # 1) Firma: si no es válida, lanza InvalidWebhookSignature y no se toca nada.
        notification = self._provider.parse_webhook(headers, raw_body, secrets.pey_webhook_secret)
        if notification is None:
            return WebhookResult(outcome="ignored")

        # 2) Idempotencia por id del evento.
        if not self._events_log.mark_if_new(tenant.id, notification.event_id):
            return WebhookResult(outcome="duplicate")

        try:
            charge = self._charges.find_by_provider_id(tenant.id, notification.provider_charge_id)
            if charge is None:
                # Se pide reintento: puede ser una carrera con la creación del cobro.
                raise ChargeNotFound(
                    f"No hay cobro para el id del proveedor {notification.provider_charge_id}."
                )

            # 3) Confirmación directa con pey (no basta con el aviso).
            transaction = self._provider.fetch_transaction(
                secrets.pey_api_key, notification.transaction_id
            )
            try:
                self._assert_belongs(transaction, charge, notification)
            except PaymentMismatch as exc:
                logger.warning("Aviso rechazado tras consultar a pey", extra={"reason": str(exc)})
                return WebhookResult(outcome="rejected", charge_id=charge.id)

            stored_version = charge.version
            changed = charge.register_payment(
                transaction_id=transaction.id,
                amount=transaction.amount,  # el importe confirmado por pey
                paid_at=transaction.paid_at or notification.paid_at,
                tracking_key=transaction.tracking_key or notification.tracking_key,
            )
            if not changed:
                return WebhookResult(outcome="duplicate", charge_id=charge.id)
            self._charges.save(charge, stored_version)
        except Exception:
            # Si algo falla, se libera la marca para que el reintento de pey sí se procese.
            self._events_log.forget(tenant.id, notification.event_id)
            raise

        events = notifiable(charge.pull_events())
        if events:
            self._publisher.publish(tenant, charge, events)
        return WebhookResult(outcome="processed", charge_id=charge.id)

    @staticmethod
    def _assert_belongs(
        transaction: ProviderTransaction | None, charge: Charge, notification: PaymentNotification
    ) -> None:
        if transaction is None:
            raise PaymentNotConfirmed("pey todavía no reporta la transacción.")
        if transaction.status != "PAID":
            raise PaymentNotConfirmed(f"pey reporta la transacción en estado {transaction.status}.")
        if transaction.id != notification.transaction_id:
            raise PaymentMismatch("El id de la transacción no coincide.")
        if charge.method is ChargeMethod.LINK:
            # El aviso trae el paymentLinkId y el cobro se buscó por ese mismo id.
            # pey no documenta payableId en la transacción de un link, así que no se compara.
            linked = notification.provider_charge_id == charge.provider_charge_id
        else:
            linked = charge.provider_charge_id in (transaction.payable_id, transaction.id)
        if not linked:
            raise PaymentMismatch(
                "La transacción no corresponde al mensaje de cobro de este cobro."
            )
        if transaction.charge_ref and transaction.charge_ref != charge.id:
            raise PaymentMismatch("La metadata de la transacción apunta a otro cobro.")
