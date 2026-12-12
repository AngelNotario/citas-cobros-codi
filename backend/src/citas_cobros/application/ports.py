"""Puertos: lo que los casos de uso necesitan del mundo exterior.

Cada puerto es una interfaz (Protocol). Los adaptadores (pey, DynamoDB,
Secrets Manager, SQS) los implementan; las pruebas usan versiones en memoria.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from citas_cobros.domain import Charge, Money, PhoneNumber
from citas_cobros.domain.tenant import Tenant

# ── Datos que cruzan los puertos ────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class TenantSecrets:
    pey_api_key: str
    pey_webhook_secret: str
    site_signing_secret: str

    def __repr__(self) -> str:  # nunca imprimir secretos por accidente
        return "TenantSecrets(***)"


@dataclass(frozen=True, slots=True)
class ProviderChargeRequest:
    amount: Money
    concept: str
    expires_in_seconds: int
    metadata: Mapping[str, str]
    phone: PhoneNumber | None = None
    bank_account_id: str | None = None
    success_url: str | None = None
    back_url: str | None = None


@dataclass(frozen=True, slots=True)
class ProviderChargeResult:
    provider_charge_id: str
    qr_string: str | None = None
    payment_url: str | None = None


@dataclass(frozen=True, slots=True)
class PaymentNotification:
    """Aviso de pago ya verificado y traducido a un formato independiente de pey."""

    event_id: str
    event_type: str
    provider_charge_id: str
    transaction_id: str
    amount: Money
    paid_at: datetime
    tracking_key: str | None = None


@dataclass(frozen=True, slots=True)
class ProviderTransaction:
    """Transacción tal como la reporta el proveedor al consultarla directamente."""

    id: str
    status: str  # "PAID" cuando el dinero ya se movió
    amount: Money
    payable_id: str | None  # id del QR, link o solicitud que la originó
    charge_ref: str | None  # nuestro chargeId, si viene en la metadata
    tracking_key: str | None
    paid_at: datetime | None


# ── Puertos ─────────────────────────────────────────────────────────────────


class PaymentProvider(Protocol):
    def create_qr(self, api_key: str, req: ProviderChargeRequest) -> ProviderChargeResult: ...

    def create_push(self, api_key: str, req: ProviderChargeRequest) -> ProviderChargeResult: ...

    def create_link(self, api_key: str, req: ProviderChargeRequest) -> ProviderChargeResult: ...

    def fetch_transaction(self, api_key: str, transaction_id: str) -> ProviderTransaction | None:
        """Consulta la transacción en el proveedor. None si no existe (todavía)."""
        ...

    def parse_webhook(
        self, headers: Mapping[str, str], raw_body: bytes, webhook_secret: str
    ) -> PaymentNotification | None:
        """Verifica la firma y traduce el aviso.

        Lanza InvalidWebhookSignature si la firma no es válida.
        Devuelve None si el evento es válido pero no representa un pago completo.
        """
        ...


class ChargeRepository(Protocol):
    def add(self, charge: Charge) -> None:
        """Guarda un cobro nuevo. Falla si el id ya existe."""
        ...

    def save(self, charge: Charge, expected_version: int) -> None:
        """Actualiza solo si nadie más lo cambió (lanza ConcurrencyConflict)."""
        ...

    def get(self, tenant_id: str, charge_id: str) -> Charge | None: ...

    def find_by_provider_id(self, tenant_id: str, provider_charge_id: str) -> Charge | None: ...

    def find_by_idempotency_key(self, tenant_id: str, key: str) -> Charge | None: ...


class ProcessedEventLog(Protocol):
    def mark_if_new(self, tenant_id: str, event_id: str) -> bool:
        """True si es la primera vez que vemos el evento; False si ya se procesó."""
        ...

    def forget(self, tenant_id: str, event_id: str) -> None:
        """Deshace la marca cuando el procesamiento falló, para permitir el reintento."""
        ...


class TenantRepository(Protocol):
    def get(self, tenant_id: str) -> Tenant | None: ...


class SecretStore(Protocol):
    def tenant_secrets(self, tenant_id: str) -> TenantSecrets: ...


class EventPublisher(Protocol):
    def publish(self, tenant: Tenant, charge: Charge, events: list[str]) -> None:
        """Encola los avisos al sitio del negocio (se entregan con reintentos)."""
        ...


class Clock(Protocol):
    def now(self) -> datetime: ...


class IdGenerator(Protocol):
    def new_id(self) -> str: ...
