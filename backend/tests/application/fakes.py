"""Implementaciones en memoria de los puertos, solo para pruebas.

Guardan copias (deepcopy) para comportarse como una base de datos real:
modificar un objeto en memoria no cambia lo guardado hasta llamar a save().
"""

from __future__ import annotations

import copy
import itertools
from collections.abc import Mapping
from datetime import datetime

from citas_cobros.application.errors import (
    ConcurrencyConflict,
    InvalidWebhookSignature,
    PaymentProviderError,
)
from citas_cobros.application.ports import (
    PaymentNotification,
    ProviderChargeRequest,
    ProviderChargeResult,
    ProviderTransaction,
    TenantSecrets,
)
from citas_cobros.domain import Charge
from citas_cobros.domain.tenant import Tenant


class FakeClock:
    def __init__(self, now: datetime) -> None:
        self.current = now

    def now(self) -> datetime:
        return self.current


class SequentialIds:
    def __init__(self, prefix: str = "ch_") -> None:
        self._counter = itertools.count(1)
        self._prefix = prefix

    def new_id(self) -> str:
        return f"{self._prefix}{next(self._counter)}"


class InMemoryTenants:
    def __init__(self, *tenants: Tenant) -> None:
        self._items = {t.id: t for t in tenants}

    def get(self, tenant_id: str) -> Tenant | None:
        return self._items.get(tenant_id)


class StaticSecrets:
    def tenant_secrets(self, tenant_id: str) -> TenantSecrets:
        return TenantSecrets(
            pey_api_key=f"key-{tenant_id}",
            pey_webhook_secret=f"whsec-{tenant_id}",
            site_signing_secret=f"site-{tenant_id}",
        )


class InMemoryCharges:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], Charge] = {}

    def add(self, charge: Charge) -> None:
        key = (charge.tenant_id, charge.id)
        if key in self._items:
            raise ValueError("Cobro duplicado")
        self._items[key] = self._snapshot(charge)

    def save(self, charge: Charge, expected_version: int) -> None:
        key = (charge.tenant_id, charge.id)
        stored = self._items.get(key)
        if stored is None or stored.version != expected_version:
            raise ConcurrencyConflict("Versión distinta")
        self._items[key] = self._snapshot(charge)

    def get(self, tenant_id: str, charge_id: str) -> Charge | None:
        found = self._items.get((tenant_id, charge_id))
        return copy.deepcopy(found) if found else None

    def find_by_provider_id(self, tenant_id: str, provider_charge_id: str) -> Charge | None:
        return self._find(tenant_id, lambda c: c.provider_charge_id == provider_charge_id)

    def find_by_idempotency_key(self, tenant_id: str, key: str) -> Charge | None:
        return self._find(tenant_id, lambda c: c.idempotency_key == key)

    def all(self) -> list[Charge]:
        return [copy.deepcopy(c) for c in self._items.values()]

    def _find(self, tenant_id, predicate) -> Charge | None:
        for (tid, _), charge in self._items.items():
            if tid == tenant_id and predicate(charge):
                return copy.deepcopy(charge)
        return None

    @staticmethod
    def _snapshot(charge: Charge) -> Charge:
        snap = copy.deepcopy(charge)
        snap._events = []
        return snap


class InMemoryEventLog:
    def __init__(self) -> None:
        self.seen: set[tuple[str, str]] = set()

    def mark_if_new(self, tenant_id: str, event_id: str) -> bool:
        key = (tenant_id, event_id)
        if key in self.seen:
            return False
        self.seen.add(key)
        return True

    def forget(self, tenant_id: str, event_id: str) -> None:
        self.seen.discard((tenant_id, event_id))


class RecordingPublisher:
    def __init__(self) -> None:
        self.published: list[tuple[str, str, list[str]]] = []

    def publish(self, tenant: Tenant, charge: Charge, events: list[str]) -> None:
        self.published.append((tenant.id, charge.id, list(events)))


class FakeProvider:
    """Simula a pey. Se puede programar para fallar o para devolver un aviso."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, ProviderChargeRequest]] = []
        self.fail_with: PaymentProviderError | None = None
        self.next_notification: PaymentNotification | None = None
        self.valid_signature = True
        # Lo que pey contesta al consultar la transacción. Por defecto: confirma el aviso.
        self.transaction_override: ProviderTransaction | None = None
        self.transaction_missing = False
        self.fetch_calls: list[tuple[str, str]] = []
        self._counter = itertools.count(1)

    def _create(self, kind: str, api_key: str, req: ProviderChargeRequest) -> ProviderChargeResult:
        self.calls.append((kind, api_key, req))
        if self.fail_with:
            raise self.fail_with
        n = next(self._counter)
        return ProviderChargeResult(
            provider_charge_id=f"pey_{kind}_{n}",
            qr_string=f"codi-qr-{n}" if kind == "qr" else None,
            payment_url=f"https://pay.example/{n}" if kind == "link" else None,
        )

    def create_qr(self, api_key, req):
        return self._create("qr", api_key, req)

    def create_push(self, api_key, req):
        return self._create("push", api_key, req)

    def create_link(self, api_key, req):
        return self._create("link", api_key, req)

    def fetch_transaction(self, api_key: str, transaction_id: str):
        self.fetch_calls.append((api_key, transaction_id))
        if self.transaction_missing:
            return None
        if self.transaction_override is not None:
            return self.transaction_override
        n = self.next_notification
        if n is None or n.transaction_id != transaction_id:
            return None
        return ProviderTransaction(
            id=n.transaction_id,
            status="PAID",
            amount=n.amount,
            payable_id=n.provider_charge_id,
            charge_ref=None,
            tracking_key="RASTREO123",
            paid_at=n.paid_at,
        )

    def parse_webhook(self, headers: Mapping[str, str], raw_body: bytes, webhook_secret: str):
        if not self.valid_signature:
            raise InvalidWebhookSignature("firma inválida")
        return self.next_notification
