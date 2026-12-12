"""Flujo completo del conector con Shopify y motor falsos, y DynamoDB/SSM simulados (moto)."""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import boto3
import pytest
from moto import mock_aws

from citas_cobros.adapters import standard_webhooks
from citas_cobros.adapters.dynamodb import DynamoTenantRepository
from citas_shopify.clients import ShopifyOrder
from citas_shopify.security import read_pay_token
from citas_shopify.service import (
    TAG_EXPIRED,
    TAG_PAID,
    TAG_PENDING,
    TAG_TEST,
    Config,
    NotConfigured,
    OrderNotPayable,
    ShopifyConnector,
)
from citas_shopify.store import ShopStore, tenant_id_for

TABLE = "citas-cobros-test"
REGION = "us-east-1"
SHOP = "tienda-demo.myshopify.com"
NOW = datetime(2026, 12, 9, 18, 0, tzinfo=UTC)
TEMPLATE = "/citas-cobros/test/tenants/{tenant_id}/secrets"


class FakeAdmin:
    def __init__(self):
        self.orders: dict[str, ShopifyOrder] = {}
        self.marked: list[str] = []
        self.tags: list[tuple[str, list[str]]] = []
        self.metafields: list[tuple[str, dict]] = []

    def shop_info(self):
        return "Tienda Demo", "MXN"

    def get_order(self, order_id):
        return self.orders.get(str(order_id).rsplit("/", 1)[-1])

    def mark_as_paid(self, order_id):
        self.marked.append(order_id)
        o = self.orders[order_id]
        self.orders[order_id] = replace(
            o, financial_status="PAID", can_mark_as_paid=False, outstanding=Decimal("0")
        )

    def add_tags(self, order_id, tags):
        self.tags.append((order_id, tags))

    def set_metafields(self, order_id, values):
        self.metafields.append((order_id, values))


class FakeEngine:
    def __init__(self):
        self.charges: dict[str, dict] = {}
        self.created: list[tuple[dict, str]] = []
        self.canceled: list[str] = []

    def create_charge(self, payload, idem):
        self.created.append((payload, idem))
        cid = f"ch_{len(self.charges) + 1}"
        self.charges[cid] = {
            "id": cid,
            "booking_ref": payload["bookingRef"],
            "status": "PENDING",
            "method": payload["method"],
            "amount": payload["amount"],
            "expires_at": (NOW + timedelta(minutes=30)).isoformat(),
            "qr_string": '{"PRUEBA":1}' if payload["method"] == "QR" else None,
            "payment_url": "https://pay.example/l" if payload["method"] == "LINK" else None,
            "livemode": payload["mode"] == "live",
            "tracking_key": None,
        }
        return dict(self.charges[cid])

    def get_charge(self, cid):
        return dict(self.charges[cid])

    def cancel_charge(self, cid, reason):
        self.canceled.append(cid)
        self.charges[cid]["status"] = "CANCELED"
        return dict(self.charges[cid])

    def simulate_payment(self, cid):
        self.charges[cid].update(status="PAID", tracking_key="PRUEBA123")
        return dict(self.charges[cid])


def order(**overrides) -> ShopifyOrder:
    data = dict(
        gid="gid://shopify/Order/1001",
        name="#1001",
        outstanding=Decimal("150.0"),
        currency="MXN",
        gateways=("CoDi",),
        financial_status="PENDING",
        can_mark_as_paid=True,
        cancelled=False,
        test=False,
    )
    data.update(overrides)
    return ShopifyOrder(**data)


@pytest.fixture
def env(monkeypatch):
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
        ssm = boto3.client("ssm", region_name=REGION)
        ssm.put_parameter(
            Name="/citas-cobros/test/shopify/app",
            Type="SecureString",
            Value=json.dumps({"client_id": "client123", "client_secret": "shpss_x"}),
        )
        store = ShopStore(
            ddb, TABLE, ssm, env_name="test", tenant_secrets_template=TEMPLATE, clock=lambda: NOW
        )
        admin, engine = FakeAdmin(), FakeEngine()
        admin.orders["1001"] = order()
        exchanges = []
        connector = ShopifyConnector(
            store,
            DynamoTenantRepository(ddb, TABLE),
            Config(
                client_id="client123",
                engine_url="https://engine.example/dev/",
                public_url="https://shop-api.example/dev",
            ),
            token_exchanger=lambda shop, tok: exchanges.append(shop) or "shpat_token",
            admin_factory=lambda shop, tok: admin,
            engine_factory=lambda tenant, secret: engine,
            clock=lambda: NOW,
        )
        yield type(
            "Env",
            (),
            dict(
                connector=connector,
                store=store,
                admin=admin,
                engine=engine,
                ddb=ddb,
                exchanges=exchanges,
            ),
        )


def configure(env, **settings):
    env.connector.ensure_installed(SHOP, "id-token")
    data = {"peyApiKey": "pey_live_x", "peyWebhookSecret": "whsec_" + "A" * 44, **settings}
    return env.connector.save_settings(SHOP, data)


def pay_token(env):
    return env.connector.pay_url(SHOP, "1001").rsplit("/", 1)[-1]


def test_install_creates_shop_once(env):
    rec = env.connector.ensure_installed(SHOP, "id-token")
    env.connector.ensure_installed(SHOP, "id-token")
    assert rec.name == "Tienda Demo" and rec.tenant_id == tenant_id_for(SHOP)
    assert env.exchanges == [SHOP]
    assert env.store.access_token(SHOP) == "shpat_token"


def test_settings_create_engine_tenant_and_never_return_secrets(env):
    view = configure(env, methods=["QR", "LINK"], testMode=True)
    tid = tenant_id_for(SHOP)
    assert view["configured"] is True
    assert view["peyWebhookUrl"] == f"https://engine.example/dev/webhooks/pey/{tid}"
    assert "pey_live_x" not in json.dumps(view)
    tenant = DynamoTenantRepository(env.ddb, TABLE).get(tid)
    assert tenant.callback_url == f"https://shop-api.example/dev/shopify/engine-callback/{tid}"
    secrets = env.store.tenant_secrets(tid)
    assert secrets["pey_api_key"] == "pey_live_x"
    assert secrets["site_signing_secret"].startswith("whsec_")
    # Guardar otra vez sin llaves conserva las existentes y el secreto del sitio.
    first = secrets["site_signing_secret"]
    env.connector.save_settings(SHOP, {"expiresMinutes": 15})
    assert env.store.tenant_secrets(tid)["site_signing_secret"] == first
    assert env.store.tenant_secrets(tid)["pey_api_key"] == "pey_live_x"


def test_settings_validation(env):
    env.connector.ensure_installed(SHOP, "id-token")
    with pytest.raises(ValueError):
        env.connector.save_settings(SHOP, {"peyWebhookSecret": "no-whsec"})
    with pytest.raises(ValueError):
        env.connector.save_settings(SHOP, {"methods": []})
    with pytest.raises(ValueError):
        env.connector.save_settings(SHOP, {"expiresMinutes": 2})


def test_pay_requires_configuration(env):
    env.connector.ensure_installed(SHOP, "id-token")
    with pytest.raises(NotConfigured):
        env.connector.order_state(pay_token(env))


def test_full_flow_qr_then_paid_by_engine_callback(env):
    configure(env, testMode=False)
    token = pay_token(env)
    assert read_pay_token(token, "shpss_x") == (SHOP, "1001")

    state = env.connector.order_state(token)
    assert state["orderName"] == "#1001" and state["amount"] == "150.00" and state["charge"] is None

    state = env.connector.start_charge(token, "QR", None)
    payload, idem = env.engine.created[0]
    assert payload == {
        "bookingRef": "shopify:1001",
        "amount": "150.00",
        "method": "QR",
        "concept": "Pedido #1001 Tienda Demo",
        "expiresInSeconds": 1800,
        "mode": "live",
    }
    assert idem == "shopify-1001-1"
    assert state["charge"]["qrString"]

    # El motor avisa que el cobro se pagó.
    tid = tenant_id_for(SHOP)
    secret = env.store.tenant_secrets(tid)["site_signing_secret"]
    body = json.dumps(
        {
            "type": "charge.updated",
            "charge": {
                "id": "ch_1",
                "bookingRef": "shopify:1001",
                "status": "PAID",
                "livemode": True,
                "trackingKey": "2026120940014CODI0000000001",
                "version": 2,
            },
        }
    ).encode()
    ts = int(NOW.timestamp())
    headers = {
        "webhook-id": "ch_1.v2",
        "webhook-timestamp": str(ts),
        "webhook-signature": standard_webhooks.sign(secret, "ch_1.v2", ts, body),
    }
    assert env.connector.handle_engine_callback(tid, headers, body) == "processed"
    assert env.admin.marked == ["1001"]
    assert ("1001", [TAG_PAID]) in env.admin.tags
    assert (
        "1001",
        {"tracking_key": "2026120940014CODI0000000001", "charge_id": "ch_1"},
    ) in env.admin.metafields
    assert env.store.get_order(SHOP, "1001").status == "PAID"

    # Aviso repetido: no vuelve a marcar el pedido.
    env.connector.handle_engine_callback(tid, headers, body)
    assert env.admin.marked == ["1001"]
    assert env.connector.order_state(token)["paid"] is True


def test_engine_callback_with_bad_signature_is_rejected(env):
    configure(env)
    tid = tenant_id_for(SHOP)
    body = b'{"charge":{"id":"ch_1","bookingRef":"shopify:1001","status":"PAID"}}'
    ts = int(NOW.timestamp())
    headers = {
        "webhook-id": "x",
        "webhook-timestamp": str(ts),
        "webhook-signature": standard_webhooks.sign("whsec_" + "B" * 44, "x", ts, body),
    }
    with pytest.raises(Exception):  # noqa: B017
        env.connector.handle_engine_callback(tid, headers, body)
    assert env.admin.marked == []


def test_changing_method_cancels_previous_charge(env):
    configure(env)
    token = pay_token(env)
    env.connector.start_charge(token, "QR", None)
    same = env.connector.start_charge(token, "QR", None)
    assert len(env.engine.created) == 1 and same["charge"]["id"] == "ch_1"
    state = env.connector.start_charge(token, "PUSH", "+52 916 123 4567")
    assert env.engine.canceled == ["ch_1"]
    payload, idem = env.engine.created[1]
    assert payload["phone"] == "9161234567" and idem == "shopify-1001-2"
    assert state["charge"]["method"] == "PUSH"
    # Un aviso tardío de "cancelado" del primer intento no marca el pedido como vencido.
    env.connector.apply_charge(SHOP, "1001", {"id": "ch_1", "status": "CANCELED"})
    assert not any(TAG_EXPIRED in t for _, t in env.admin.tags)


def test_rules_for_payable_orders(env):
    configure(env)
    token = pay_token(env)
    with pytest.raises(ValueError):
        env.connector.start_charge(token, "PUSH", "123")
    env.connector.save_settings(SHOP, {"methods": ["QR"]})
    with pytest.raises(ValueError):
        env.connector.start_charge(token, "LINK", None)
    for bad, code in [
        (dict(gateways=("Transferencia",)), "GATEWAY"),
        (dict(currency="USD"), "CURRENCY"),
        (dict(cancelled=True), "CANCELLED"),
        (dict(financial_status="PAID"), "PAID"),
    ]:
        env.admin.orders["1001"] = order(**bad)
        with pytest.raises(OrderNotPayable) as exc:
            env.connector.start_charge(token, "QR", None)
        assert exc.value.code == code
    env.admin.orders.pop("1001")
    assert env.connector.order_state(token)["problemCode"] == "NOT_FOUND"


def test_test_mode_simulation_marks_order_paid_with_test_tag(env):
    configure(env, testMode=True)
    token = pay_token(env)
    env.connector.start_charge(token, "LINK", None)
    payload, _ = env.engine.created[0]
    assert payload["mode"] == "test" and payload["successUrl"].endswith(token)
    env.connector.simulate(SHOP, "1001")
    assert env.admin.marked == ["1001"]
    assert ("1001", [TAG_PAID, TAG_TEST]) in env.admin.tags


def test_shopify_webhooks(env):
    configure(env)
    out = env.connector.handle_shopify_webhook(
        "orders/create",
        SHOP,
        {"id": 1001, "payment_gateway_names": ["CoDi"], "financial_status": "pending"},
    )
    assert out == "processed"
    assert ("1001", [TAG_PENDING]) in env.admin.tags
    meta = [v for oid, v in env.admin.metafields if "pay_url" in v][0]
    assert meta["pay_url"].startswith("https://shop-api.example/dev/shopify/pay/")
    assert (
        env.connector.handle_shopify_webhook(
            "orders/create",
            SHOP,
            {"id": 5, "payment_gateway_names": ["Efectivo"], "financial_status": "pending"},
        )
        == "ignored"
    )

    env.connector.handle_shopify_webhook("app/uninstalled", SHOP, {})
    assert env.store.access_token(SHOP) is None
    assert env.store.get_shop(SHOP).installed is False
    env.connector.handle_shopify_webhook("shop/redact", SHOP, {})
    assert env.store.get_shop(SHOP) is None
