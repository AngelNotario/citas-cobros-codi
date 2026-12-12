"""Arma las dependencias reales a partir de variables de entorno.

Se crea una sola vez por proceso de Lambda (se reutiliza entre invocaciones).
Las pruebas reemplazan piezas con `override()`.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from citas_cobros.application.ports import (
    ChargeRepository,
    EventPublisher,
    PaymentProvider,
    ProcessedEventLog,
    SecretStore,
    TenantRepository,
)
from citas_cobros.application.use_cases import (
    CancelCharge,
    CreateCharge,
    GetChargeStatus,
    HandlePaymentWebhook,
    SimulatePayment,
)


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class UuidIds:
    def new_id(self) -> str:
        return "ch_" + uuid.uuid4().hex


@dataclass
class Container:
    tenants: TenantRepository
    charges: ChargeRepository
    events_log: ProcessedEventLog
    secrets: SecretStore
    provider: PaymentProvider
    publisher: EventPublisher
    test_provider: PaymentProvider | None = None
    clock: Any = field(default_factory=SystemClock)
    ids: Any = field(default_factory=UuidIds)

    def create_charge(self) -> CreateCharge:
        return CreateCharge(
            tenants=self.tenants,
            secrets=self.secrets,
            charges=self.charges,
            provider=self.provider,
            publisher=self.publisher,
            clock=self.clock,
            ids=self.ids,
            test_provider=self.test_provider,
        )

    def get_charge_status(self) -> GetChargeStatus:
        return GetChargeStatus(
            tenants=self.tenants, charges=self.charges, publisher=self.publisher, clock=self.clock
        )

    def simulate_payment(self) -> SimulatePayment:
        return SimulatePayment(
            tenants=self.tenants, charges=self.charges, publisher=self.publisher, clock=self.clock
        )

    def cancel_charge(self) -> CancelCharge:
        return CancelCharge(tenants=self.tenants, charges=self.charges, publisher=self.publisher)

    def handle_payment_webhook(self) -> HandlePaymentWebhook:
        return HandlePaymentWebhook(
            tenants=self.tenants,
            secrets=self.secrets,
            charges=self.charges,
            provider=self.provider,
            events_log=self.events_log,
            publisher=self.publisher,
        )


_container: Container | None = None


def build_from_env() -> Container:
    import boto3

    from citas_cobros.adapters.dynamodb import (
        DynamoChargeRepository,
        DynamoProcessedEventLog,
        DynamoTenantRepository,
    )
    from citas_cobros.adapters.pey import DEFAULT_BASE_URL, PeyPaymentProvider
    from citas_cobros.adapters.simulated import SimulatedPaymentProvider
    from citas_cobros.adapters.sqs_publisher import SqsEventPublisher
    from citas_cobros.adapters.ssm_secrets import SsmSecretStore

    table = os.environ["TABLE_NAME"]
    ddb = boto3.client("dynamodb")
    return Container(
        tenants=DynamoTenantRepository(ddb, table),
        charges=DynamoChargeRepository(ddb, table),
        events_log=DynamoProcessedEventLog(ddb, table),
        secrets=SsmSecretStore(
            boto3.client("ssm"), path_template=os.environ["SECRETS_PATH_TEMPLATE"]
        ),
        provider=PeyPaymentProvider(base_url=os.environ.get("PEY_BASE_URL", DEFAULT_BASE_URL)),
        publisher=SqsEventPublisher(boto3.client("sqs"), os.environ["NOTIFY_QUEUE_URL"]),
        test_provider=SimulatedPaymentProvider(),
    )


def get() -> Container:
    global _container
    if _container is None:
        _container = build_from_env()
    return _container


def override(container: Container | None) -> None:
    """Solo para pruebas."""
    global _container
    _container = container


def with_changes(**changes: Any) -> Container:
    return replace(get(), **changes)
