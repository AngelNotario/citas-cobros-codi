"""Caso de uso: cancelar un cobro pendiente (p. ej. el cliente abandonó la reserva)."""

from __future__ import annotations

from citas_cobros.application.dto import ChargeView
from citas_cobros.application.errors import ChargeNotFound
from citas_cobros.application.ports import ChargeRepository, EventPublisher, TenantRepository

from ._common import load_tenant, notifiable


class CancelCharge:
    def __init__(
        self,
        *,
        tenants: TenantRepository,
        charges: ChargeRepository,
        publisher: EventPublisher,
    ) -> None:
        self._tenants = tenants
        self._charges = charges
        self._publisher = publisher

    def execute(self, tenant_id: str, charge_id: str, reason: str) -> ChargeView:
        tenant = load_tenant(self._tenants, tenant_id, require_active=False)
        charge = self._charges.get(tenant.id, charge_id)
        if charge is None:
            raise ChargeNotFound(f"No existe el cobro {charge_id}.")
        stored_version = charge.version
        charge.cancel(reason or "Cancelado por el negocio.")
        self._charges.save(charge, stored_version)
        events = notifiable(charge.pull_events())
        if events:
            self._publisher.publish(tenant, charge, events)
        return ChargeView.from_charge(charge)
