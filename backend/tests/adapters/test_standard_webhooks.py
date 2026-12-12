import base64
from datetime import UTC, datetime, timedelta

import pytest

from citas_cobros.adapters import standard_webhooks as sw
from citas_cobros.application.errors import InvalidWebhookSignature

SECRET = "whsec_" + base64.b64encode(b"secreto-de-prueba-de-32-bytes!!!").decode()
OTHER_SECRET = "whsec_" + base64.b64encode(b"otro-secreto-de-prueba-32-bytes!").decode()
NOW = datetime(2026, 12, 10, 16, 0, tzinfo=UTC)
TS = int(NOW.timestamp())
BODY = b'{"type":"codi.qr.payment_received","amount":150}'


def headers(signature: str, *, msg_id: str = "msg_1", ts: int = TS) -> dict[str, str]:
    return {"webhook-id": msg_id, "webhook-timestamp": str(ts), "webhook-signature": signature}


def test_vector_conocido_del_estandar():
    # Vector de ejemplo publicado por las librerías oficiales de Standard Webhooks.
    secret = "whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw"
    msg_id = "msg_p5jXN8AQM9LWM0D4loKWxJek"
    ts = 1614265330
    body = b'{"test": 2432232314}'
    expected = "v1,g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE="
    assert sw.sign(secret, msg_id, ts, body) == expected


def test_firma_valida():
    sig = sw.sign(SECRET, "msg_1", TS, BODY)
    msg = sw.verify(headers(sig), BODY, SECRET, now=NOW)
    assert msg.webhook_id == "msg_1"
    assert msg.body == BODY


def test_encabezados_con_mayusculas():
    sig = sw.sign(SECRET, "msg_1", TS, BODY)
    hdrs = {"Webhook-Id": "msg_1", "Webhook-Timestamp": str(TS), "Webhook-Signature": sig}
    assert sw.verify(hdrs, BODY, SECRET, now=NOW).webhook_id == "msg_1"


def test_cuerpo_alterado_se_rechaza():
    sig = sw.sign(SECRET, "msg_1", TS, BODY)
    with pytest.raises(InvalidWebhookSignature):
        sw.verify(headers(sig), BODY.replace(b"150", b"999"), SECRET, now=NOW)


def test_secreto_equivocado_se_rechaza():
    sig = sw.sign(OTHER_SECRET, "msg_1", TS, BODY)
    with pytest.raises(InvalidWebhookSignature):
        sw.verify(headers(sig), BODY, SECRET, now=NOW)


def test_id_cambiado_se_rechaza():
    sig = sw.sign(SECRET, "msg_1", TS, BODY)
    with pytest.raises(InvalidWebhookSignature):
        sw.verify(headers(sig, msg_id="msg_2"), BODY, SECRET, now=NOW)


def test_aviso_viejo_se_rechaza():
    old = TS - 301
    sig = sw.sign(SECRET, "msg_1", old, BODY)
    with pytest.raises(InvalidWebhookSignature, match="margen"):
        sw.verify(headers(sig, ts=old), BODY, SECRET, now=NOW)


def test_aviso_del_futuro_se_rechaza():
    future = TS + 301
    sig = sw.sign(SECRET, "msg_1", future, BODY)
    with pytest.raises(InvalidWebhookSignature):
        sw.verify(headers(sig, ts=future), BODY, SECRET, now=NOW)


def test_dentro_del_margen_se_acepta():
    ts = TS - 299
    sig = sw.sign(SECRET, "msg_1", ts, BODY)
    sw.verify(headers(sig, ts=ts), BODY, SECRET, now=NOW)


def test_varias_firmas_por_rotacion_de_secreto():
    good = sw.sign(SECRET, "msg_1", TS, BODY)
    bad = sw.sign(OTHER_SECRET, "msg_1", TS, BODY)
    sw.verify(headers(f"{bad} {good}"), BODY, SECRET, now=NOW)


def test_version_desconocida_no_cuenta():
    good = sw.sign(SECRET, "msg_1", TS, BODY).split(",", 1)[1]
    with pytest.raises(InvalidWebhookSignature):
        sw.verify(headers(f"v2,{good}"), BODY, SECRET, now=NOW)


@pytest.mark.parametrize("missing", ["webhook-id", "webhook-timestamp", "webhook-signature"])
def test_falta_encabezado(missing):
    hdrs = headers(sw.sign(SECRET, "msg_1", TS, BODY))
    del hdrs[missing]
    with pytest.raises(InvalidWebhookSignature, match="Falta"):
        sw.verify(hdrs, BODY, SECRET, now=NOW)


def test_secreto_mal_formado():
    with pytest.raises(InvalidWebhookSignature):
        sw.verify(headers("v1,abc"), BODY, "whsec_%%%no-es-base64", now=NOW)


def test_marca_de_tiempo_no_numerica():
    with pytest.raises(InvalidWebhookSignature):
        sw.verify(
            {"webhook-id": "m", "webhook-timestamp": "ayer", "webhook-signature": "v1,x"},
            BODY,
            SECRET,
            now=NOW,
        )


def test_sin_tiempo_explicito_usa_reloj_real():
    ts = int((datetime.now(UTC) - timedelta(seconds=5)).timestamp())
    sig = sw.sign(SECRET, "msg_1", ts, BODY)
    sw.verify(headers(sig, ts=ts), BODY, SECRET)
