"""Rutas de la Lambda de Shopify: autenticación, páginas y errores."""

import base64
import hashlib
import hmac
import json

import pytest

from citas_shopify import handler as h
from citas_shopify.service import OrderNotPayable

from .test_connector import SHOP, configure, env, pay_token  # noqa: F401 (fixture)
from .test_security import make_token

CTX = {"domainName": "shop-api.example", "stage": "dev"}


def event(method, resource, *, path_params=None, query=None, headers=None, body=b""):
    return {
        "httpMethod": method,
        "resource": resource,
        "pathParameters": path_params,
        "queryStringParameters": query,
        "headers": headers or {},
        "body": body.decode() if isinstance(body, bytes) else body,
        "isBase64Encoded": False,
        "requestContext": CTX,
    }


@pytest.fixture
def app(env):  # noqa: F811
    # El token de sesión de prueba se firma con "shpss_test_secret": la app usa ese secreto.
    env.store._ssm.put_parameter(
        Name="/citas-cobros/test/shopify/app",
        Type="SecureString",
        Value=json.dumps({"client_id": "client123", "client_secret": "shpss_test_secret"}),
        Overwrite=True,
    )
    env.store._app = None
    h.set_connector_factory(lambda public_url: env.connector)
    yield env
    h.set_connector_factory(None)


def bearer():
    # make_token firma con la misma hora fija (NOW) que usa el conector en las pruebas.
    return {"Authorization": "Bearer " + make_token()}


def test_settings_requires_valid_session_token(app):
    assert h.handler(event("GET", "/shopify/api/settings"), None)["statusCode"] == 401
    bad = {"Authorization": "Bearer abc.def.ghi"}
    assert h.handler(event("GET", "/shopify/api/settings", headers=bad), None)["statusCode"] == 401


def test_settings_roundtrip(app):
    app.connector.ensure_installed(SHOP, "id-token")
    r = h.handler(
        event(
            "POST",
            "/shopify/api/settings",
            headers=bearer(),
            body=json.dumps(
                {"peyApiKey": "k", "peyWebhookSecret": "whsec_" + "A" * 44, "testMode": True}
            ),
        ),
        None,
    )
    assert r["statusCode"] == 200
    data = json.loads(r["body"])
    assert data["configured"] is True and data["settings"]["test_mode"] is True


def test_admin_page_needs_id_token_and_sets_frame_ancestors(app):
    r = h.handler(event("GET", "/shopify/app"), None)
    assert "Abre esta app" in r["body"]
    token = bearer()["Authorization"].split()[1]
    r = h.handler(event("GET", "/shopify/app", query={"id_token": token, "shop": SHOP}), None)
    assert r["statusCode"] == 200
    assert r["headers"]["Content-Security-Policy"] == (
        f"frame-ancestors https://{SHOP} https://admin.shopify.com;"
    )
    assert 'content="client123"' in r["body"]


def test_shopify_webhook_hmac(app):
    configure(app)
    body = json.dumps(
        {"id": 1001, "payment_gateway_names": ["CoDi"], "financial_status": "pending"}
    ).encode()
    sig = base64.b64encode(hmac.new(b"shpss_test_secret", body, hashlib.sha256).digest()).decode()
    headers = {
        "X-Shopify-Hmac-Sha256": sig,
        "X-Shopify-Topic": "orders/create",
        "X-Shopify-Shop-Domain": SHOP,
    }
    r = h.handler(event("POST", "/shopify/webhooks", headers=headers, body=body), None)
    assert r["statusCode"] == 200 and json.loads(r["body"])["outcome"] == "processed"
    headers["X-Shopify-Hmac-Sha256"] = "AAAA"
    assert (
        h.handler(event("POST", "/shopify/webhooks", headers=headers, body=body), None)[
            "statusCode"
        ]
        == 401
    )


def test_pay_start_redirects_to_signed_link(app):
    r = h.handler(
        event(
            "GET",
            "/shopify/pay/start",
            query={"shop": SHOP, "order": "gid://shopify/OrderIdentity/1001"},
        ),
        None,
    )
    assert r["statusCode"] == 302
    assert r["headers"]["Location"].startswith("https://shop-api.example/dev/shopify/pay/")
    bad = h.handler(
        event("GET", "/shopify/pay/start", query={"shop": "evil.com", "order": "1"}), None
    )
    assert bad["statusCode"] == 401


def test_pay_page_flow(app):
    configure(app)
    token = pay_token(app)
    page = h.handler(event("GET", "/shopify/pay/{token}", path_params={"token": token}), None)
    assert page["statusCode"] == 200 and "Pedido" in page["body"] and "#1001" in page["body"]
    r = h.handler(
        event(
            "POST",
            "/shopify/pay/{token}/charge",
            path_params={"token": token},
            body=json.dumps({"method": "QR"}),
        ),
        None,
    )
    assert r["statusCode"] == 201 and json.loads(r["body"])["charge"]["method"] == "QR"
    s = h.handler(event("GET", "/shopify/pay/{token}/state", path_params={"token": token}), None)
    assert json.loads(s["body"])["charge"]["status"] == "PENDING"
    forged = h.handler(event("GET", "/shopify/pay/{token}", path_params={"token": "x.y"}), None)
    assert forged["statusCode"] == 404 and "no es válido" in forged["body"]


def test_simulate_only_in_test_mode(app):
    configure(app, testMode=False)
    r = h.handler(
        event(
            "POST",
            "/shopify/api/orders/{orderId}/simulate",
            path_params={"orderId": "1001"},
            headers=bearer(),
        ),
        None,
    )
    assert r["statusCode"] == 409


def test_static_whitelist_and_unknown_route(app):
    ok = h.handler(event("GET", "/shopify/static/{name}", path_params={"name": "qrcode.js"}), None)
    assert ok["statusCode"] == 200 and "QR Code Generator" in ok["body"]
    nope = h.handler(
        event("GET", "/shopify/static/{name}", path_params={"name": "../handler.py"}), None
    )
    assert nope["statusCode"] == 404
    assert h.handler(event("GET", "/shopify/otra"), None)["statusCode"] == 404


def test_missing_app_credentials_return_503_and_static_still_works(app):
    app.store._ssm.delete_parameter(Name="/citas-cobros/test/shopify/app")
    app.store._app = None
    ok = h.handler(event("GET", "/shopify/static/{name}", path_params={"name": "qrcode.js"}), None)
    assert ok["statusCode"] == 200
    r = h.handler(event("GET", "/shopify/pay/{token}/state", path_params={"token": "a.b"}), None)
    assert r["statusCode"] == 503
    assert json.loads(r["body"])["error"]["type"] == "APP_NOT_CONFIGURED"


def test_static_does_not_build_the_connector(monkeypatch):
    def fail(public_url):
        raise AssertionError("no debía crear el conector")

    h.set_connector_factory(fail)
    try:
        r = h.handler(
            event("GET", "/shopify/static/{name}", path_params={"name": "qrcode.js"}), None
        )
        assert r["statusCode"] == 200
    finally:
        h.set_connector_factory(None)


def test_order_errors_map_to_409(app, monkeypatch):
    configure(app)

    def boom(*a, **k):
        raise OrderNotPayable("Este pedido ya está pagado.", "PAID")

    monkeypatch.setattr(app.connector, "start_charge", boom)
    r = h.handler(
        event("POST", "/shopify/pay/{token}/charge", path_params={"token": "t"}, body="{}"), None
    )
    assert r["statusCode"] == 409 and json.loads(r["body"])["error"]["type"] == "PAID"
