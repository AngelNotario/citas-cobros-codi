"""Pruebas de las Lambdas con eventos reales de API Gateway / SQS.

Se usa el adaptador REAL de pey (con transporte HTTP falso) y firmas reales,
para probar el camino completo: WordPress → API → pey → webhook → aviso al sitio.
"""

import base64
import json
import time
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from citas_cobros.adapters import standard_webhooks as sw
from citas_cobros.adapters.pey import HttpResponse, PeyPaymentProvider
from citas_cobros.adapters.simulated import SimulatedPaymentProvider
from citas_cobros.adapters.ssm_secrets import SecretsNotConfigured
from citas_cobros.application.ports import TenantSecrets
from citas_cobros.domain.tenant import Tenant
from citas_cobros.entrypoints import (
    api_handler,
    container,
    notifier_handler,
    site_auth,
    webhook_handler,
)

from ..application.fakes import (
    InMemoryCharges,
    InMemoryEventLog,
    InMemoryTenants,
    RecordingPublisher,
)

SITE_SECRET = base64.b64encode(b"secreto-del-sitio-de-32-bytes!!!").decode()
PEY_WEBHOOK_SECRET = "whsec_" + base64.b64encode(b"secreto-webhook-pey-de-32-bytes!").decode()
CTX = SimpleNamespace(aws_request_id="req-123")


class Secrets:
    def tenant_secrets(self, tenant_id):
        if tenant_id != "tn_1":
            raise SecretsNotConfigured("no")
        return TenantSecrets("sk_live_x", PEY_WEBHOOK_SECRET, SITE_SECRET)


class PeyTransport:
    """Simula a pey: crea QR y responde consultas de transacciones."""

    def __init__(self):
        self.calls = []
        self.transaction = {
            "id": "01TX",
            "status": "PAID",
            "amount": 150,
            "amountBreakdown": {"base": 150},
            "payableId": "IDC777",
            "datePaid": int(time.time()),
            "metadata": {"trackingKey": "2026120940014CODI0000000001"},
        }

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, json.loads(body) if body else None))
        if method == "GET" and "/transaction/" in url:
            if self.transaction is None:
                return HttpResponse(404, b'{"error":{"message":"not found"}}')
            return HttpResponse(200, json.dumps(self.transaction).encode())
        return HttpResponse(201, json.dumps({"id": "IDC777", "qrString": "codi://qr"}).encode())


@pytest.fixture
def deps():
    publisher = RecordingPublisher()
    pey = PeyTransport()
    c = container.Container(
        tenants=InMemoryTenants(Tenant(id="tn_1", name="B", callback_url="https://b.mx/cb")),
        charges=InMemoryCharges(),
        events_log=InMemoryEventLog(),
        secrets=Secrets(),
        provider=PeyPaymentProvider(transport=pey),
        publisher=publisher,
    )
    container.override(c)
    yield SimpleNamespace(container=c, publisher=publisher, pey=pey)
    container.override(None)


def site_event(
    method,
    path,
    resource,
    body=None,
    *,
    tenant="tn_1",
    secret=SITE_SECRET,
    path_params=None,
    idem="idem-1",
    ts=None,
    sign_path=None,
):
    raw = json.dumps(body).encode() if body is not None else b""
    ts = ts or int(time.time())
    signature = site_auth.sign(secret, "rq-1", ts, method, sign_path or path, raw)
    headers = {
        "X-Citas-Tenant": tenant,
        "X-Citas-Request-Id": "rq-1",
        "X-Citas-Timestamp": str(ts),
        "X-Citas-Signature": signature,
    }
    if idem:
        headers["Idempotency-Key"] = idem
    return {
        "httpMethod": method,
        "path": path,
        "resource": resource,
        "headers": headers,
        "body": raw.decode() if raw else None,
        "pathParameters": path_params,
        "isBase64Encoded": False,
    }


def create_event(**kw):
    body = {
        "bookingRef": "bk_1",
        "amount": "150",
        "method": "qr",
        "concept": "Anticipo",
        "expiresInSeconds": 600,
    }
    return site_event("POST", "/v1/charges", "/v1/charges", body, **kw)


def body_of(response):
    return json.loads(response["body"])


class TestApi:
    def test_crea_cobro_firmado(self, deps):
        response = api_handler.handler(create_event(), CTX)
        assert response["statusCode"] == 201
        data = body_of(response)
        assert data["status"] == "PENDING"
        assert data["qr_string"] == "codi://qr"
        assert deps.pey.calls[0][1] == "https://api.pey.mx/codi/qr"
        assert response["headers"]["X-Request-Id"] == "req-123"

    def test_firma_con_otro_secreto_es_401(self, deps):
        other = base64.b64encode(b"x" * 32).decode()
        response = api_handler.handler(create_event(secret=other), CTX)
        assert response["statusCode"] == 401
        assert deps.pey.calls == []

    def test_firma_de_otra_ruta_no_sirve(self, deps):
        event = create_event(sign_path="/v1/otra")
        assert api_handler.handler(event, CTX)["statusCode"] == 401

    def test_negocio_desconocido_es_401_sin_revelar_nada(self, deps):
        response = api_handler.handler(create_event(tenant="tn_x"), CTX)
        assert response["statusCode"] == 401

    def test_peticion_vieja_es_401(self, deps):
        response = api_handler.handler(create_event(ts=int(time.time()) - 600), CTX)
        assert response["statusCode"] == 401

    def test_sin_llave_de_idempotencia_es_400(self, deps):
        response = api_handler.handler(create_event(idem=None), CTX)
        assert response["statusCode"] == 400

    def test_campo_faltante_es_400(self, deps):
        event = site_event("POST", "/v1/charges", "/v1/charges", {"amount": "1"})
        response = api_handler.handler(event, CTX)
        assert response["statusCode"] == 400
        assert "bookingRef" in body_of(response)["error"]["message"]

    def test_consulta_y_cancela(self, deps):
        charge_id = body_of(api_handler.handler(create_event(), CTX))["id"]
        get = site_event(
            "GET",
            f"/v1/charges/{charge_id}",
            "/v1/charges/{chargeId}",
            path_params={"chargeId": charge_id},
            idem=None,
        )
        assert body_of(api_handler.handler(get, CTX))["status"] == "PENDING"
        cancel = site_event(
            "POST",
            f"/v1/charges/{charge_id}/cancel",
            "/v1/charges/{chargeId}/cancel",
            {"reason": "abandonó"},
            path_params={"chargeId": charge_id},
            idem=None,
        )
        assert body_of(api_handler.handler(cancel, CTX))["status"] == "CANCELED"
        again = api_handler.handler(cancel, CTX)
        assert again["statusCode"] == 409

    def test_cobro_inexistente_es_404(self, deps):
        get = site_event(
            "GET",
            "/v1/charges/nada",
            "/v1/charges/{chargeId}",
            path_params={"chargeId": "nada"},
            idem=None,
        )
        assert api_handler.handler(get, CTX)["statusCode"] == 404

    def test_error_de_pey_es_502_con_detalle(self, deps):
        def failing(method, url, headers, body, timeout):
            err = {
                "error": {
                    "message": "API key does not have CoDi enabled",
                    "type": "INVALID_STATE",
                    "requestId": "IGZ",
                }
            }
            return HttpResponse(400, json.dumps(err).encode())

        deps.container.provider = PeyPaymentProvider(transport=failing)
        response = api_handler.handler(create_event(), CTX)
        assert response["statusCode"] == 502
        error = body_of(response)["error"]
        assert "CoDi enabled" in error["message"] and error["retryable"] is False

    def test_modo_prueba_y_simular_pago(self, deps):
        deps.container.test_provider = SimulatedPaymentProvider()
        body = {
            "bookingRef": "bk_t",
            "amount": "150",
            "method": "QR",
            "concept": "Prueba",
            "expiresInSeconds": 600,
            "mode": "test",
        }
        created = body_of(
            api_handler.handler(
                site_event("POST", "/v1/charges", "/v1/charges", body, idem="idem-t"), CTX
            )
        )
        assert created["livemode"] is False
        assert "PRUEBA" in created["qr_string"]
        assert deps.pey.calls == []  # nunca toca pey
        sim = site_event(
            "POST",
            f"/v1/charges/{created['id']}/simulate",
            "/v1/charges/{chargeId}/simulate",
            {},
            path_params={"chargeId": created["id"]},
            idem=None,
        )
        paid = body_of(api_handler.handler(sim, CTX))
        assert paid["status"] == "PAID"
        assert deps.publisher.published[-1][2] == ["charge.paid"]

    def test_no_se_puede_simular_un_cobro_real(self, deps):
        real = body_of(api_handler.handler(create_event(), CTX))
        sim = site_event(
            "POST",
            f"/v1/charges/{real['id']}/simulate",
            "/v1/charges/{chargeId}/simulate",
            {},
            path_params={"chargeId": real["id"]},
            idem=None,
        )
        response = api_handler.handler(sim, CTX)
        assert response["statusCode"] == 409
        assert body_of(response)["error"]["type"] == "NOT_IN_TEST_MODE"

    def test_modo_desconocido_es_400(self, deps):
        body = {"bookingRef": "b", "amount": "1", "method": "QR", "mode": "demo"}
        event = site_event("POST", "/v1/charges", "/v1/charges", body, idem="idem-x")
        assert api_handler.handler(event, CTX)["statusCode"] == 400

    def test_cuerpo_demasiado_grande(self, deps):
        event = create_event()
        event["body"] = "x" * (17 * 1024)
        assert api_handler.handler(event, CTX)["statusCode"] == 413


def pey_webhook_event(payload, *, tenant="tn_1", secret=PEY_WEBHOOK_SECRET, msg_id="msg_1"):
    raw = json.dumps(payload).encode()
    ts = int(time.time())
    return {
        "httpMethod": "POST",
        "path": f"/webhooks/pey/{tenant}",
        "resource": "/webhooks/pey/{tenantId}",
        "pathParameters": {"tenantId": tenant},
        "headers": {
            "webhook-id": msg_id,
            "webhook-timestamp": str(ts),
            "webhook-signature": sw.sign(secret, msg_id, ts, raw),
        },
        "body": raw.decode(),
        "isBase64Encoded": False,
    }


def paid_payload(codi_id="IDC777", amount=150):
    return {
        "type": "codi.qr.payment_received",
        "codiQrId": codi_id,
        "transactionId": "01TX",
        "amount": amount,
        "datePaid": int(time.time()),
    }


class TestWebhook:
    def test_consulta_a_pey_con_get(self, deps):
        """Regresión: la confirmación debe ser GET /transaction/{id}, nunca POST."""
        api_handler.handler(create_event(), CTX)
        webhook_handler.handler(pey_webhook_event(paid_payload()), CTX)
        lookups = [c for c in deps.pey.calls if "/transaction/" in c[1]]
        assert lookups == [("GET", "https://api.pey.mx/transaction/01TX", None)]

    def test_pey_aun_no_confirma_pide_reintento(self, deps):
        api_handler.handler(create_event(), CTX)
        deps.pey.transaction = None
        response = webhook_handler.handler(pey_webhook_event(paid_payload()), CTX)
        assert response["statusCode"] == 409
        assert deps.publisher.published == []

    def test_guarda_clave_de_rastreo(self, deps):
        charge_id = body_of(api_handler.handler(create_event(), CTX))["id"]
        webhook_handler.handler(pey_webhook_event(paid_payload()), CTX)
        stored = deps.container.charges.get("tn_1", charge_id)
        assert stored.tracking_key == "2026120940014CODI0000000001"

    def test_pago_completo_de_punta_a_punta(self, deps):
        charge_id = body_of(api_handler.handler(create_event(), CTX))["id"]
        response = webhook_handler.handler(pey_webhook_event(paid_payload()), CTX)
        assert response["statusCode"] == 200
        assert body_of(response)["outcome"] == "processed"
        assert deps.publisher.published == [("tn_1", charge_id, ["charge.paid"])]
        again = webhook_handler.handler(pey_webhook_event(paid_payload()), CTX)
        assert body_of(again)["outcome"] == "duplicate"

    def test_firma_falsa_es_401(self, deps):
        api_handler.handler(create_event(), CTX)
        fake = "whsec_" + base64.b64encode(b"z" * 32).decode()
        response = webhook_handler.handler(pey_webhook_event(paid_payload(), secret=fake), CTX)
        assert response["statusCode"] == 401
        assert deps.publisher.published == []

    def test_cobro_desconocido_pide_reintento(self, deps):
        response = webhook_handler.handler(pey_webhook_event(paid_payload("OTRO")), CTX)
        assert response["statusCode"] == 409

    def test_negocio_desconocido_es_401(self, deps):
        response = webhook_handler.handler(pey_webhook_event(paid_payload(), tenant="tn_x"), CTX)
        assert response["statusCode"] == 401


class TestNotificador:
    def message(self):
        return {
            "tenantId": "tn_1",
            "callbackUrl": "https://b.mx/cb",
            "events": ["charge.paid"],
            "occurredAt": "2026-12-10T16:00:00+00:00",
            "charge": {
                "id": "ch_1",
                "bookingRef": "bk_1",
                "status": "PAID",
                "method": "QR",
                "amount": "150.00",
                "paidAt": None,
                "reviewReason": None,
                "version": 2,
            },
        }

    def test_entrega_firmada_que_el_sitio_puede_verificar(self, deps, monkeypatch):
        sent = []

        def site(method, url, headers, body, timeout):
            sent.append((url, headers, body))
            return HttpResponse(200, b"ok")

        monkeypatch.setattr(notifier_handler, "transport", site)
        event = {"Records": [{"messageId": "m1", "body": json.dumps(self.message())}]}
        assert notifier_handler.handler(event, CTX) == {"batchItemFailures": []}
        url, headers, body = sent[0]
        assert url == "https://b.mx/cb"
        assert headers["webhook-id"] == "ch_1.v2"
        # El sitio verifica con el mismo secreto: debe pasar.
        sw.verify(headers, body, SITE_SECRET, now=datetime.now(UTC))
        assert json.loads(body)["events"] == ["charge.paid"]

    def test_sitio_caido_marca_solo_ese_mensaje(self, deps, monkeypatch):
        calls = iter([HttpResponse(500, b""), HttpResponse(200, b"")])
        monkeypatch.setattr(notifier_handler, "transport", lambda *a: next(calls))
        event = {
            "Records": [
                {"messageId": "m1", "body": json.dumps(self.message())},
                {"messageId": "m2", "body": json.dumps(self.message())},
            ]
        }
        assert notifier_handler.handler(event, CTX) == {
            "batchItemFailures": [{"itemIdentifier": "m1"}]
        }

    def test_mensaje_corrupto_no_detiene_el_lote(self, deps, monkeypatch):
        monkeypatch.setattr(notifier_handler, "transport", lambda *a: HttpResponse(200, b""))
        event = {
            "Records": [
                {"messageId": "bad", "body": "{no-json"},
                {"messageId": "ok", "body": json.dumps(self.message())},
            ]
        }
        result = notifier_handler.handler(event, CTX)
        assert result == {"batchItemFailures": [{"itemIdentifier": "bad"}]}
