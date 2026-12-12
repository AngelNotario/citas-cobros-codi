from __future__ import annotations

from citas_cobros.application.errors import TenantDisabled, TenantNotFound
from citas_cobros.application.ports import TenantRepository
from citas_cobros.domain.tenant import Tenant

# Solo estos eventos le interesan al sitio del negocio; los demás son internos.
NOTIFIABLE_EVENTS = frozenset(
    {"charge.paid", "charge.expired", "charge.canceled", "charge.needs_review"}
)


def load_tenant(tenants: TenantRepository, tenant_id: str, *, require_active: bool) -> Tenant:
    tenant = tenants.get(tenant_id)
    if tenant is None:
        raise TenantNotFound(f"No existe el negocio {tenant_id}.")
    if require_active and not tenant.is_active:
        raise TenantDisabled(f"El negocio {tenant_id} está desactivado.")
    return tenant


def notifiable(events: list[str]) -> list[str]:
    return [e for e in events if e in NOTIFIABLE_EVENTS]
