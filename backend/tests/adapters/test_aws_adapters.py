"""Pruebas de los adaptadores de AWS contra servicios simulados (moto).

La tabla se crea con la misma forma que definirá CDK: PK/SK de texto y TTL en `ttl`.
"""

import json
from datetime import UTC, datetime, timedelta

import boto3
import pytest
from moto import mock_aws

from citas_cobros.adapters.dynamodb import (
    DynamoChargeRepository,
    DynamoProcessedEventLog,
    DynamoTenantRepository,
)
from citas_cobros.adapters.sqs_publisher import SqsEventPublisher
from citas_cobros.adapters.ssm_secrets import SecretsNotConfigured, SsmSecretStore
from citas_cobros.application.dto import CreateChargeCommand
from citas_cobros.application.errors import ConcurrencyConflict
from citas_cobros.application.ports import PaymentNotification
from citas_cobros.application.use_cases import CreateCharge, HandlePaymentWebhook
from citas_cobros.domain import Charge, ChargeMethod, ChargeStatus, Money, PhoneNumber
from citas_cobros.domain.tenant import Tenant

from ..application.fakes import FakeClock, FakeProvider, SequentialIds

TABLE = "citas-cobros-test"
REGION = "us-east-1"
NOW = datetime(2026, 12, 10, 16, 0, tzinfo=UTC)


@pytest.fixture
def aws(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
    with mock_aws():
        ddb = boto3.client("dynamodb", region_name=REGION)
        ddb.create_table(
            TableName=TABLE,
            KeySchema=[
                {"AttributeName": "PK", "KeyType": "HASH"},
                {"AttributeName": "SK", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "PK", "AttributeType": "S"},
                {"AttributeName": "SK", "AttributeType": "S"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        yield ddb


def make_charge(**overrides) -> Charge:
    params = {
        "charge_id": "ch_1",
        "tenant_id": "tn_1",
        "booking_ref": "bk_1",
        "amount": Money.of("150.50"),
        "method": ChargeMethod.PUSH,
        "now": NOW,
        "expires_in": timedelta(minutes=10),
        "phone": PhoneNumber.of("9161234567"),
        "idempotency_key": "idem-1",
    }
    params.update(overrides)
    return Charge.create(**params)


class TestRepositorioDeCobros:
    def test_guarda_y_lee_todos_los_campos(self, aws):
        repo = DynamoChargeRepository(aws, TABLE)
        charge = make_charge()
        repo.add(charge)
        loaded = repo.get("tn_1", "ch_1")
        assert loaded.amount == Money.of("150.50")
        assert loaded.phone.digits == "9161234567"
        assert loaded.expires_at == charge.expires_at
        assert loaded.status is ChargeStatus.PENDING
        assert loaded.version == 0

    def test_guarda_pagos_extra_rastreo_y_modo(self, aws):
        repo = DynamoChargeRepository(aws, TABLE)
        charge = make_charge(livemode=False)
        repo.add(charge)
        charge.register_payment(
            transaction_id="tx1", amount=Money.of("150.50"), paid_at=NOW, tracking_key="R1"
        )
        charge.register_payment(
            transaction_id="tx2", amount=Money.of("10"), paid_at=NOW, tracking_key="R2"
        )
        repo.save(charge, 0)
        loaded = repo.get("tn_1", "ch_1")
        assert loaded.livemode is False
        assert loaded.tracking_key == "R1"
        assert loaded.extra_payments[0].amount == Money.of("10")
        assert loaded.extra_payments[0].tracking_key == "R2"
        assert loaded.total_received() == Money.of("160.50")

    def test_busca_por_llave_de_idempotencia(self, aws):
        repo = DynamoChargeRepository(aws, TABLE)
        repo.add(make_charge())
        assert repo.find_by_idempotency_key("tn_1", "idem-1").id == "ch_1"
        assert repo.find_by_idempotency_key("tn_1", "otra") is None

    def test_misma_llave_de_idempotencia_no_se_duplica(self, aws):
        repo = DynamoChargeRepository(aws, TABLE)
        repo.add(make_charge())
        with pytest.raises(ConcurrencyConflict):
            repo.add(make_charge(charge_id="ch_2"))
        assert repo.get("tn_1", "ch_2") is None  # la transacción no dejó nada a medias

    def test_busca_por_id_de_pey_despues_de_guardarlo(self, aws):
        repo = DynamoChargeRepository(aws, TABLE)
        charge = make_charge()
        repo.add(charge)
        version = charge.version
        charge.attach_provider_result("01TXPN")
        repo.save(charge, version)
        assert repo.find_by_provider_id("tn_1", "01TXPN").id == "ch_1"

    def test_bloqueo_optimista(self, aws):
        repo = DynamoChargeRepository(aws, TABLE)
        repo.add(make_charge())
        a = repo.get("tn_1", "ch_1")
        b = repo.get("tn_1", "ch_1")
        a.cancel("primero")
        repo.save(a, 0)
        b.register_payment(transaction_id="tx", amount=Money.of("150.50"), paid_at=NOW)
        with pytest.raises(ConcurrencyConflict):
            repo.save(b, 0)
        assert repo.get("tn_1", "ch_1").status is ChargeStatus.CANCELED

    def test_negocios_aislados(self, aws):
        repo = DynamoChargeRepository(aws, TABLE)
        repo.add(make_charge())
        assert repo.get("tn_otro", "ch_1") is None
        assert repo.find_by_idempotency_key("tn_otro", "idem-1") is None

    def test_id_de_pey_no_puede_apuntar_a_dos_cobros(self, aws):
        repo = DynamoChargeRepository(aws, TABLE)
        first = make_charge()
        second = make_charge(charge_id="ch_2", idempotency_key="idem-2")
        repo.add(first)
        repo.add(second)
        first.attach_provider_result("DUP")
        repo.save(first, 0)
        second.attach_provider_result("DUP")
        with pytest.raises(ConcurrencyConflict):
            repo.save(second, 0)


class TestEventosProcesados:
    def test_primera_vez_si_segunda_no(self, aws):
        log = DynamoProcessedEventLog(aws, TABLE, clock=lambda: 1_000)
        assert log.mark_if_new("tn_1", "msg_1") is True
        assert log.mark_if_new("tn_1", "msg_1") is False
        item = aws.get_item(
            TableName=TABLE, Key={"PK": {"S": "TENANT#tn_1"}, "SK": {"S": "EVENT#msg_1"}}
        )["Item"]
        assert int(item["ttl"]["N"]) == 1_000 + 30 * 24 * 3600

    def test_olvidar_permite_reintento(self, aws):
        log = DynamoProcessedEventLog(aws, TABLE)
        log.mark_if_new("tn_1", "msg_1")
        log.forget("tn_1", "msg_1")
        assert log.mark_if_new("tn_1", "msg_1") is True


class TestNegocios:
    def test_guarda_y_lee(self, aws):
        repo = DynamoTenantRepository(aws, TABLE)
        repo.put(
            Tenant(
                id="tn_1", name="Barbería", callback_url="https://b.mx/cb", bank_account_id="01BANK"
            )
        )
        tenant = repo.get("tn_1")
        assert tenant.name == "Barbería"
        assert tenant.bank_account_id == "01BANK"
        assert repo.get("nadie") is None


class TestSecretos:
    PATH = "/citas-cobros/test/tenants/{tenant_id}/secrets"

    def _put(self, value: dict):
        boto3.client("ssm", region_name=REGION).put_parameter(
            Name=self.PATH.format(tenant_id="tn_1"),
            Type="SecureString",
            Value=json.dumps(value),
        )

    def test_lee_y_guarda_en_memoria(self, aws):
        self._put({"pey_api_key": "k", "pey_webhook_secret": "w", "site_signing_secret": "s"})
        ssm = boto3.client("ssm", region_name=REGION)
        ticks = iter([0.0, 10.0])
        store = SsmSecretStore(ssm, path_template=self.PATH, clock=lambda: next(ticks))
        assert store.tenant_secrets("tn_1").pey_api_key == "k"
        ssm.delete_parameter(Name=self.PATH.format(tenant_id="tn_1"))
        assert store.tenant_secrets("tn_1").pey_api_key == "k"  # vino de memoria

    def test_falta_un_secreto(self, aws):
        self._put({"pey_api_key": "k", "pey_webhook_secret": "", "site_signing_secret": "s"})
        store = SsmSecretStore(boto3.client("ssm", region_name=REGION), path_template=self.PATH)
        with pytest.raises(SecretsNotConfigured, match="pey_webhook_secret"):
            store.tenant_secrets("tn_1")

    def test_negocio_sin_secretos(self, aws):
        store = SsmSecretStore(boto3.client("ssm", region_name=REGION), path_template=self.PATH)
        with pytest.raises(SecretsNotConfigured):
            store.tenant_secrets("tn_nuevo")

    @pytest.mark.parametrize("bad", ["../otro", "tn/1", "", "a" * 65])
    def test_id_manipulado_no_lee_otras_rutas(self, aws, bad):
        store = SsmSecretStore(boto3.client("ssm", region_name=REGION), path_template=self.PATH)
        with pytest.raises(SecretsNotConfigured):
            store.tenant_secrets(bad)

    def test_los_secretos_no_se_imprimen(self, aws):
        self._put(
            {"pey_api_key": "sk_live_x", "pey_webhook_secret": "w", "site_signing_secret": "s"}
        )
        store = SsmSecretStore(boto3.client("ssm", region_name=REGION), path_template=self.PATH)
        assert "sk_live_x" not in repr(store.tenant_secrets("tn_1"))


class TestPublicador:
    def test_encola_mensaje_para_el_sitio(self, aws):
        sqs = boto3.client("sqs", region_name=REGION)
        url = sqs.create_queue(QueueName="avisos")["QueueUrl"]
        tenant = Tenant(id="tn_1", name="B", callback_url="https://b.mx/cb")
        charge = make_charge()
        charge.register_payment(transaction_id="tx", amount=Money.of("150.50"), paid_at=NOW)
        SqsEventPublisher(sqs, url, clock=lambda: NOW).publish(tenant, charge, ["charge.paid"])
        [msg] = sqs.receive_message(QueueUrl=url)["Messages"]
        body = json.loads(msg["Body"])
        assert body["callbackUrl"] == "https://b.mx/cb"
        assert body["events"] == ["charge.paid"]
        assert body["charge"]["status"] == "PAID"
        assert body["charge"]["amount"] == "150.50"
        assert "phone" not in json.dumps(body)  # no se manda el celular al sitio

    def test_sin_eventos_no_encola(self, aws):
        sqs = boto3.client("sqs", region_name=REGION)
        url = sqs.create_queue(QueueName="avisos")["QueueUrl"]
        tenant = Tenant(id="tn_1", name="B", callback_url="https://b.mx/cb")
        SqsEventPublisher(sqs, url).publish(tenant, make_charge(), [])
        assert "Messages" not in sqs.receive_message(QueueUrl=url)


def test_flujo_completo_con_dynamodb(aws):
    """Crear cobro → aviso de pago → pagado, usando la tabla real (simulada)."""
    tenants = DynamoTenantRepository(aws, TABLE)
    tenants.put(Tenant(id="tn_1", name="Barbería", callback_url="https://b.mx/cb"))
    charges = DynamoChargeRepository(aws, TABLE)
    events_log = DynamoProcessedEventLog(aws, TABLE)
    provider = FakeProvider()

    class Secrets:
        def tenant_secrets(self, tenant_id):
            from citas_cobros.application.ports import TenantSecrets

            return TenantSecrets("k", "w", "s")

    class Publisher:
        def __init__(self):
            self.sent = []

        def publish(self, tenant, charge, events):
            self.sent.append(events)

    publisher = Publisher()
    create = CreateCharge(
        tenants=tenants,
        secrets=Secrets(),
        charges=charges,
        provider=provider,
        publisher=publisher,
        clock=FakeClock(NOW),
        ids=SequentialIds(),
    )
    view = create.execute(
        CreateChargeCommand(
            tenant_id="tn_1",
            booking_ref="bk_9",
            amount="200",
            method="QR",
            concept="Anticipo",
            expires_in_seconds=600,
            idempotency_key="k-9",
        )
    )
    provider.next_notification = PaymentNotification(
        event_id="msg_1",
        event_type="codi.qr.payment_received",
        provider_charge_id="pey_qr_1",
        transaction_id="tx_1",
        amount=Money.of("200"),
        paid_at=NOW + timedelta(minutes=1),
    )
    handle = HandlePaymentWebhook(
        tenants=tenants,
        secrets=Secrets(),
        charges=charges,
        provider=provider,
        events_log=events_log,
        publisher=publisher,
    )
    assert handle.execute("tn_1", {}, b"{}").outcome == "processed"
    assert handle.execute("tn_1", {}, b"{}").outcome == "duplicate"
    assert charges.get("tn_1", view.id).status is ChargeStatus.PAID
    assert publisher.sent == [["charge.paid"]]
