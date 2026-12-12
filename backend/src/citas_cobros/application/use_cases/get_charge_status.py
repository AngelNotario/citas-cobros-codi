"""Caso de uso: consultar un cobro (y vencerlo si ya pasó su hora)."""

from __future__ import annotations

from citas_cobros.application.dto import ChargeView
from citas_cobros.application.errors import ChargeNotFound, ConcurrencyConflict
from citas_cobros.application.ports import ChargeRepository, Clock, EventPublisher, TenantRepository
from citas_cobros.domain import ChargeStatus

from ._common import load_tenant, notifiable


class GetChargeStatus:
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

    def execute(self, tenant_id: str, charge_id: str) -> ChargeView:
        tenant = load_tenant(self._tenants, tenant_id, require_active=False)
        charge = self._charges.get(tenant.id, charge_id)
        if charge is None:
            raise ChargeNotFound(f"No existe el cobro {charge_id}.")

        now = self._clock.now()
        if charge.status is ChargeStatus.PENDING and charge.is_expired_at(now):
            stored_version = charge.version
            charge.expire(now)
            try:
                self._charges.save(charge, stored_version)
            except ConcurrencyConflict:
                # Otro proceso lo cambió (p. ej. llegó el pago justo ahora): mostramos lo vigente.
                fresh = self._charges.get(tenant.id, charge_id)
                return self._view(fresh or charge)
            events = notifiable(charge.pull_events())
            if events:
                self._publisher.publish(tenant, charge, events)
        return self._view(charge)

    @staticmethod
    def _view(charge) -> ChargeView:
        return ChargeView.from_charge(charge)
