import base64
import json
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from citas_cobros.adapters import standard_webhooks as sw
from citas_cobros.adapters.pey import HttpResponse, PeyPaymentProvider
from citas_cobros.application.errors import InvalidWebhookSignature, PaymentProviderError
from citas_cobros.application.ports import ProviderChargeRequest
from citas_cobros.domain import Money, PhoneNumber

SECRET = "whsec_" + base64.b64encode(b"secreto-de-prueba-de-32-bytes!!!").decode()
NOW = datetime(2026, 12, 10, 16, 0, tzinfo=UTC)
API_KEY = "sk_live_prueba"


class FakeTransport:
    def __init__(self, status: int = 200, body: dict | bytes | None = None, exc=None):
        self.status, self.body, self.exc = status, body, exc
        self.requests: list[dict] = []

    def __call__(self, method, url, headers, body, timeout):
        self.requests.append(
            {
                "method": method,
                "url": url,
                "headers": dict(headers),
                "json": json.loads(body) if body else None,
                "timeout": timeout,
            }
        )
        if self.exc:
            raise self.exc
        raw = self.body if isinstance(self.body, bytes) else json.dumps(self.body or {}).encode()
        return HttpResponse(self.status, raw)


def request(**overrides) -> ProviderChargeRequest:
    params = {
        "amount": Money.of("150"),
        "concept": "Anticipo cita",
        "expires_in_seconds": 600,
        "metadata": {"tenantId": "tn_1", "chargeId": "ch_1", "bookingRef": "bk_1"},
    }
    params.update(overrides)
    return ProviderChargeRequest(**params)


def provider(transport) -> PeyPaymentProvider:
    return PeyPaymentProvider(transport=transport, clock=lambda: NOW)


# ── Crear cobros ────────────────────────────────────────────────────────────


class TestCrearCobros:
    def test_qr_envia_lo_que_pide_pey(self):
        t = FakeTransport(201, {"id": "IDC123", "qrString": "codi://abc", "qrImage": None})
        result = provider(t).create_qr(API_KEY, request(bank_account_id="01BANK"))
        sent = t.requests[0]
        assert sent["method"] == "POST"
        assert sent["url"] == "https://api.pey.mx/codi/qr"
        assert sent["headers"]["Authorization"] == f"Bearer {API_KEY}"
        assert sent["json"] == {
            "amount": 150.0,
            "concept": "Anticipo cita",
            "expiration": 600,
            "metadata": {"tenantId": "tn_1", "chargeId": "ch_1", "bookingRef": "bk_1"},
            "bankAccountId": "01BANK",
        }
        assert result.provider_charge_id == "IDC123"
        assert result.qr_string == "codi://abc"

    def test_qr_sin_cuenta_no_manda_bank_account(self):
        t = FakeTransport(201, {"id": "IDC1", "qrString": "x"})
        provider(t).create_qr(API_KEY, request())
        assert "bankAccountId" not in t.requests[0]["json"]

    def test_push_usa_transaction_id_como_referencia(self):
        t = FakeTransport(200, {"transactionId": "01TX", "codiId": "12345678901234567890"})
        result = provider(t).create_push(API_KEY, request(phone=PhoneNumber.of("9161234567")))
        assert t.requests[0]["url"].endswith("/codi/pn")
        assert t.requests[0]["json"]["phoneNumber"] == "9161234567"
        assert result.provider_charge_id == "01TX"

    def test_link_devuelve_url(self):
        t = FakeTransport(200, {"id": "01LINK", "url": "https://pay.pey.mx/01LINK"})
        result = provider(t).create_link(
            API_KEY, request(success_url="https://s.mx/ok", back_url="https://s.mx/back")
        )
        body = t.requests[0]["json"]
        assert t.requests[0]["url"].endswith("/payment-link/create")
        assert body["successUrl"] == "https://s.mx/ok"
        assert body["clientReferenceId"] == "ch_1"
        assert result.payment_url == "https://pay.pey.mx/01LINK"

    def test_centavos_se_envian_exactos(self):
        t = FakeTransport(201, {"id": "IDC1", "qrString": "x"})
        provider(t).create_qr(API_KEY, request(amount=Money.of("0.01")))
        assert t.requests[0]["json"]["amount"] == 0.01


class TestErroresDePey:
    def test_error_400_no_se_reintenta_y_trae_request_id(self):
        body = {
            "error": {
                "message": "Datos inválidos",
                "type": "INVALID_PARAMETERS",
                "requestId": "req-9",
            }
        }
        with pytest.raises(PaymentProviderError) as info:
            provider(FakeTransport(400, body)).create_qr(API_KEY, request())
        assert info.value.retryable is False
        assert "req-9" in str(info.value) and "INVALID_PARAMETERS" in str(info.value)

    def test_limite_de_llamadas(self):
        body = {
            "error": {
                "message": "API call limit reached for the current period",
                "type": "CALL_LIMIT_REACHED",
                "requestId": "r",
            }
        }
        with pytest.raises(PaymentProviderError, match="CALL_LIMIT_REACHED"):
            provider(FakeTransport(429, body)).create_qr(API_KEY, request())

    def test_error_503_si_se_puede_reintentar(self):
        with pytest.raises(PaymentProviderError) as info:
            provider(FakeTransport(503, b"")).create_qr(API_KEY, request())
        assert info.value.retryable is True

    def test_tiempo_agotado(self):
        with pytest.raises(PaymentProviderError) as info:
            provider(FakeTransport(exc=TimeoutError())).create_qr(API_KEY, request())
        assert info.value.retryable is True

    def test_sin_conexion(self):
        with pytest.raises(PaymentProviderError) as info:
            provider(FakeTransport(exc=OSError("dns"))).create_qr(API_KEY, request())
        assert info.value.retryable is True

    def test_respuesta_incompleta(self):
        with pytest.raises(PaymentProviderError, match="qrString"):
            provider(FakeTransport(201, {"id": "IDC1"})).create_qr(API_KEY, request())

    def test_la_llave_nunca_aparece_en_el_error(self):
        with pytest.raises(PaymentProviderError) as info:
            provider(FakeTransport(400, {"error": {"message": "x"}})).create_qr(API_KEY, request())
        assert API_KEY not in str(info.value)

    def test_sin_llave(self):
        with pytest.raises(PaymentProviderError):
            provider(FakeTransport()).create_qr("", request())

    def test_rechaza_url_sin_https(self):
        with pytest.raises(ValueError):
            PeyPaymentProvider(base_url="http://api.pey.mx")


# ── Webhooks ────────────────────────────────────────────────────────────────


def signed(event: dict, msg_id: str = "msg_1") -> tuple[dict, bytes]:
    body = json.dumps(event).encode()
    ts = int(NOW.timestamp())
    return (
        {
            "webhook-id": msg_id,
            "webhook-timestamp": str(ts),
            "webhook-signature": sw.sign(SECRET, msg_id, ts, body),
        },
        body,
    )


class TestWebhooks:
    def test_qr_pagado(self):
        hdrs, body = signed(
            {
                "type": "codi.qr.payment_received",
                "amount": 150.5,
                "codiQrId": "IDC123",
                "transactionId": "01TX",
                "datePaid": int(NOW.timestamp()),
                "numRef": "1",
            }
        )
        n = provider(FakeTransport()).parse_webhook(hdrs, body, SECRET)
        assert n.event_id == "msg_1"
        assert n.provider_charge_id == "IDC123"
        assert n.transaction_id == "01TX"
        assert n.amount == Money.of("150.50")
        assert n.paid_at == NOW

    def test_monto_no_pasa_por_float(self):
        hdrs, body = signed(
            {
                "type": "codi.qr.payment_received",
                "amount": 0.1,
                "codiQrId": "I",
                "transactionId": "T",
                "datePaid": int(NOW.timestamp()),
            }
        )
        n = provider(FakeTransport()).parse_webhook(hdrs, body, SECRET)
        assert n.amount.amount == Decimal("0.10")

    def test_push_pagado_se_relaciona_por_transaction_id(self):
        hdrs, body = signed(
            {
                "type": "codi.pn.payment_received",
                "amount": 100,
                "transactionId": "01TXPN",
                "datePaid": int(NOW.timestamp()),
            }
        )
        n = provider(FakeTransport()).parse_webhook(hdrs, body, SECRET)
        assert n.provider_charge_id == "01TXPN"

    def test_link_pagado_usa_monto_base_sin_propina(self):
        hdrs, body = signed(
            {
                "type": "payment_link.status_updated",
                "paymentLinkId": "01LINK",
                "status": "PAID",
                "remainingAmount": 0,
                "transactions": [
                    {
                        "transactionId": "T1",
                        "datePaid": 100,
                        "amount": 170,
                        "amountBreakdown": {"base": 150, "tip": 20, "fee": 0},
                    },
                ],
            }
        )
        n = provider(FakeTransport()).parse_webhook(hdrs, body, SECRET)
        assert n.provider_charge_id == "01LINK"
        assert n.amount == Money.of("150")
        assert n.transaction_id == "T1"

    @pytest.mark.parametrize("status", ["PROCESSING", "PARTIAL"])
    def test_link_no_pagado_se_ignora(self, status):
        hdrs, body = signed(
            {
                "type": "payment_link.status_updated",
                "paymentLinkId": "L",
                "status": status,
                "transactions": [],
            }
        )
        assert provider(FakeTransport()).parse_webhook(hdrs, body, SECRET) is None

    def test_evento_desconocido_se_ignora(self):
        hdrs, body = signed({"type": "algo.nuevo"})
        assert provider(FakeTransport()).parse_webhook(hdrs, body, SECRET) is None

    def test_firma_mala_se_rechaza_antes_de_leer(self):
        hdrs, body = signed({"type": "codi.qr.payment_received"})
        hdrs["webhook-signature"] = "v1,AAAA"
        with pytest.raises(InvalidWebhookSignature):
            provider(FakeTransport()).parse_webhook(hdrs, body, SECRET)

    def test_aviso_firmado_pero_incompleto(self):
        hdrs, body = signed({"type": "codi.qr.payment_received", "amount": 10})
        with pytest.raises(InvalidWebhookSignature):
            provider(FakeTransport()).parse_webhook(hdrs, body, SECRET)


class TestConsultaDeTransacciones:
    TX = {
        "id": "01M9DV6E07S2JBB1B2CVAQA879",
        "status": "PAID",
        "amount": 0.01,
        "amountBreakdown": {"base": 0.01},
        "paymentMethod": "CODI",
        "payableType": "API_CODI_QR",
        "payableId": "35ff25b12f",
        "datePaid": 1796834801,
        "metadata": {
            "trackingKey": "2026120940014CODI0000494765970",
            "externalMetadata": {"chargeId": "ch_da2", "tenantId": "tn_demo"},
        },
    }

    def test_lee_la_transaccion_real_de_pey(self):
        # Estructura tomada del pago real del 9 dic 2026 (sin datos personales).
        t = FakeTransport(200, self.TX)
        tx = provider(t).fetch_transaction(API_KEY, "01M9DV6E07S2JBB1B2CVAQA879")
        sent = t.requests[0]
        assert sent["method"] == "GET"
        assert sent["url"] == "https://api.pey.mx/transaction/01M9DV6E07S2JBB1B2CVAQA879"
        assert sent["json"] is None
        assert "Content-Type" not in sent["headers"]
        assert tx.status == "PAID"
        assert tx.amount == Money.of("0.01")
        assert tx.payable_id == "35ff25b12f"
        assert tx.charge_ref == "ch_da2"
        assert tx.tracking_key == "2026120940014CODI0000494765970"

    def test_404_es_none(self):
        assert (
            provider(FakeTransport(404, {"error": {"message": "x"}})).fetch_transaction(
                API_KEY, "nada"
            )
            is None
        )

    def test_id_con_diagonal_se_rechaza(self):
        with pytest.raises(ValueError):
            provider(FakeTransport()).fetch_transaction(API_KEY, "../bank-account")

    def test_aviso_trae_clave_de_rastreo(self):
        hdrs, body = signed(
            {
                "type": "codi.qr.payment_received",
                "amount": 1,
                "codiQrId": "I",
                "transactionId": "T",
                "datePaid": int(NOW.timestamp()),
                "metadata": {"trackingKey": "RASTREO9"},
            }
        )
        assert (
            provider(FakeTransport()).parse_webhook(hdrs, body, SECRET).tracking_key == "RASTREO9"
        )
