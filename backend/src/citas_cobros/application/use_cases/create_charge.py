"""Caso de uso: crear un cobro CoDi para el anticipo de una cita."""

from __future__ import annotations

from datetime import timedelta
from urllib.parse import urlparse

from citas_cobros.application.dto import ChargeView, CreateChargeCommand
from citas_cobros.application.errors import PaymentProviderError
from citas_cobros.application.ports import (
    ChargeRepository,
    Clock,
    EventPublisher,
    IdGenerator,
    PaymentProvider,
    ProviderChargeRequest,
    SecretStore,
    TenantRepository,
)
from citas_cobros.domain import Charge, ChargeMethod, Money, PhoneNumber

from ._common import load_tenant, notifiable

MAX_CONCEPT = 40  # límite de pey para "concept"


class CreateCharge:
    def __init__(
        self,
        *,
        tenants: TenantRepository,
        secrets: SecretStore,
        charges: ChargeRepository,
        provider: PaymentProvider,
        publisher: EventPublisher,
        clock: Clock,
        ids: IdGenerator,
        test_provider: PaymentProvider | None = None,
    ) -> None:
        self._tenants = tenants
        self._secrets = secrets
        self._charges = charges
        self._provider = provider
        self._test_provider = test_provider
        self._publisher = publisher
        self._clock = clock
        self._ids = ids

    def execute(self, cmd: CreateChargeCommand) -> ChargeView:
        tenant = load_tenant(self._tenants, cmd.tenant_id, require_active=True)

        if not cmd.idempotency_key:
            raise ValueError("idempotency_key es obligatorio.")
        existing = self._charges.find_by_idempotency_key(tenant.id, cmd.idempotency_key)
        if existing is not None:
            # El sitio reintentó la misma petición: devolvemos el mismo cobro, sin cobrar dos veces.
            return ChargeView.from_charge(existing)

        try:
            method = ChargeMethod(cmd.method)
        except ValueError as exc:
            raise ValueError(f"Método de cobro no válido: {cmd.method!r}.") from exc
        phone = PhoneNumber.of(cmd.phone) if cmd.phone else None
        if method is ChargeMethod.LINK:
            _require_https(cmd.success_url, "success_url")
            _require_https(cmd.back_url, "back_url")

        charge = Charge.create(
            charge_id=self._ids.new_id(),
            tenant_id=tenant.id,
            booking_ref=cmd.booking_ref,
            amount=Money.of(cmd.amount),
            method=method,
            now=self._clock.now(),
            expires_in=timedelta(seconds=cmd.expires_in_seconds),
            phone=phone,
            idempotency_key=cmd.idempotency_key,
            livemode=cmd.livemode,
        )
        if not cmd.livemode and self._test_provider is None:
            raise ValueError("El modo prueba no está disponible en este entorno.")
        # Se guarda ANTES de llamar a pey: si el pago llega rápido, el aviso ya encuentra el cobro.
        self._charges.add(charge)

        request = ProviderChargeRequest(
            amount=charge.amount,
            concept=(cmd.concept or "Anticipo de cita")[:MAX_CONCEPT],
            expires_in_seconds=cmd.expires_in_seconds,
            metadata={
                "tenantId": tenant.id,
                "chargeId": charge.id,
                "bookingRef": charge.booking_ref,
            },
            phone=phone,
            bank_account_id=tenant.bank_account_id,
            success_url=cmd.success_url,
            back_url=cmd.back_url,
        )
        api_key = self._secrets.tenant_secrets(tenant.id).pey_api_key if cmd.livemode else ""

        stored_version = charge.version
        try:
            provider = self._provider if charge.livemode else self._test_provider
            result = self._send(provider, method, api_key, request)
        except PaymentProviderError as exc:
            charge.cancel(f"El proveedor de pagos rechazó el cobro: {exc}")
            self._charges.save(charge, stored_version)
            self._publisher.publish(tenant, charge, notifiable(charge.pull_events()))
            raise

        charge.attach_provider_result(
            result.provider_charge_id, qr_string=result.qr_string, payment_url=result.payment_url
        )
        self._charges.save(charge, stored_version)
        events = notifiable(charge.pull_events())
        if events:
            self._publisher.publish(tenant, charge, events)
        return ChargeView.from_charge(charge)

    @staticmethod
    def _send(provider: PaymentProvider, method: ChargeMethod, api_key: str, req):
        if method is ChargeMethod.QR:
            return provider.create_qr(api_key, req)
        if method is ChargeMethod.PUSH:
            return provider.create_push(api_key, req)
        return provider.create_link(api_key, req)


def _require_https(url: str | None, name: str) -> None:
    if not url or urlparse(url).scheme != "https":
        raise ValueError(f"{name} es obligatorio y debe usar HTTPS para links de pago.")
