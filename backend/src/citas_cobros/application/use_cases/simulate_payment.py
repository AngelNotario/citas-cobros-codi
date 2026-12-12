"""Caso de uso: simular un pago (solo modo prueba).

Recorre exactamente el mismo camino que un pago real a partir del registro del
pago: reglas del cobro, guardado y avisos firmados al sitio. Permite probar el
importe distinto o un segundo pago para ver el estado "en revisión".
Nunca se puede usar sobre un cobro real (livemode=True).
"""

from __future__ import annotations

import uuid

from citas_cobros.application.dto import ChargeView
from citas_cobros.application.errors import ChargeNotFound, NotInTestMode
from citas_cobros.application.ports import ChargeRepository, Clock, EventPublisher, TenantRepository
from citas_cobros.domain import Money

from ._common import load_tenant, notifiable


class SimulatePayment:
    def __init__(
        self,
        *,
        tenants: TenantRepository,
        charges: ChargeRepository,
        publisher: EventPublisher,
        clock: Clock,
    ) -> None:
        self._tenants = tenants
        self._charges = charges
        self._publisher = publisher
        self._clock = clock

    def execute(self, tenant_id: str, charge_id: str, amount: str | None = None) -> ChargeView:
        tenant = load_tenant(self._tenants, tenant_id, require_active=True)
        charge = self._charges.get(tenant.id, charge_id)
        if charge is None:
            raise ChargeNotFound(f"No existe el cobro {charge_id}.")
        if charge.livemode:
            raise NotInTestMode("Solo se pueden simular pagos de cobros en modo prueba.")

        stored_version = charge.version
        changed = charge.register_payment(
            transaction_id="test_tx_" + uuid.uuid4().hex[:20],
            amount=Money.of(amount) if amount else charge.amount,
            paid_at=self._clock.now(),
            tracking_key="PRUEBA" + uuid.uuid4().hex[:20].upper(),
        )
        if changed:
            self._charges.save(charge, stored_version)
            events = notifiable(charge.pull_events())
            if events:
                self._publisher.publish(tenant, charge, events)
        return ChargeView.from_charge(charge)
