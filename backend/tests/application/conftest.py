from datetime import UTC, datetime

import pytest

from citas_cobros.adapters.simulated import SimulatedPaymentProvider
from citas_cobros.application.use_cases import (
    CancelCharge,
    CreateCharge,
    GetChargeStatus,
    HandlePaymentWebhook,
    SimulatePayment,
)
from citas_cobros.domain.tenant import Tenant, TenantStatus

from .fakes import (
    FakeClock,
    FakeProvider,
    InMemoryCharges,
    InMemoryEventLog,
    InMemoryTenants,
    RecordingPublisher,
    SequentialIds,
    StaticSecrets,
)

NOW = datetime(2026, 12, 10, 16, 0, tzinfo=UTC)


class World:
    def __init__(self) -> None:
        self.clock = FakeClock(NOW)
        self.tenants = InMemoryTenants(
            Tenant(id="tn_1", name="Barbería Centro", callback_url="https://barberia.mx/wp-json/x"),
            Tenant(
                id="tn_off",
                name="Negocio apagado",
                callback_url="https://off.mx/cb",
                status=TenantStatus.DISABLED,
            ),
        )
        self.secrets = StaticSecrets()
        self.charges = InMemoryCharges()
        self.provider = FakeProvider()
        self.events_log = InMemoryEventLog()
        self.publisher = RecordingPublisher()
        self.ids = SequentialIds()

    def create_charge(self) -> CreateCharge:
        return CreateCharge(
            tenants=self.tenants,
            secrets=self.secrets,
            charges=self.charges,
            provider=self.provider,
            publisher=self.publisher,
            clock=self.clock,
            ids=self.ids,
            test_provider=SimulatedPaymentProvider(),
        )

    def handle_webhook(self) -> HandlePaymentWebhook:
        return HandlePaymentWebhook(
            tenants=self.tenants,
            secrets=self.secrets,
            charges=self.charges,
            provider=self.provider,
            events_log=self.events_log,
            publisher=self.publisher,
        )

    def get_status(self) -> GetChargeStatus:
        return GetChargeStatus(
            tenants=self.tenants, charges=self.charges, publisher=self.publisher, clock=self.clock
        )

    def simulate(self) -> SimulatePayment:
        return SimulatePayment(
            tenants=self.tenants, charges=self.charges, publisher=self.publisher, clock=self.clock
        )

    def cancel(self) -> CancelCharge:
        return CancelCharge(tenants=self.tenants, charges=self.charges, publisher=self.publisher)


@pytest.fixture
def world() -> World:
    return World()
