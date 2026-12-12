import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime

import pytest

from citas_shopify.security import (
    SecurityError,
    order_gid,
    pay_token,
    read_pay_token,
    valid_shop,
    verify_session_token,
    verify_webhook,
)

SECRET = "shpss_test_secret"
CLIENT_ID = "client123"
NOW = datetime(2026, 12, 9, 18, 0, tzinfo=UTC)


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_token(secret=SECRET, alg="HS256", **overrides) -> str:
    ts = int(NOW.timestamp())
    claims = {
        "iss": "https://tienda-demo.myshopify.com/admin",
        "dest": "https://tienda-demo.myshopify.com",
        "aud": CLIENT_ID,
        "sub": "42",
        "exp": ts + 60,
        "nbf": ts - 5,
        "iat": ts - 5,
        "jti": "x",
        "sid": "y",
    }
    claims.update(overrides)
    head = b64url(json.dumps({"alg": alg, "typ": "JWT"}).encode())
    body = b64url(json.dumps(claims).encode())
    sig = b64url(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
    return f"{head}.{body}.{sig}"


def verify(token):
    return verify_session_token(token, client_id=CLIENT_ID, client_secret=SECRET, now=NOW)


def test_valid_session_token_returns_shop():
    assert verify(make_token()).shop == "tienda-demo.myshopify.com"


@pytest.mark.parametrize(
    "token",
    [
        make_token(secret="otro"),
        make_token(alg="none"),
        make_token(aud="otra-app"),
        make_token(exp=int(NOW.timestamp()) - 60),
        make_token(nbf=int(NOW.timestamp()) + 60),
        make_token(iss="https://otra.myshopify.com/admin"),
        make_token(dest="https://evil.example.com"),
        "no-es-un-jwt",
    ],
)
def test_invalid_session_tokens_are_rejected(token):
    with pytest.raises(SecurityError):
        verify(token)


def test_webhook_hmac():
    body = b'{"id":1}'
    good = base64.b64encode(hmac.new(SECRET.encode(), body, hashlib.sha256).digest()).decode()
    verify_webhook(body, good, SECRET)
    with pytest.raises(SecurityError):
        verify_webhook(body + b" ", good, SECRET)
    with pytest.raises(SecurityError):
        verify_webhook(body, None, SECRET)


def test_pay_token_roundtrip_and_tamper():
    token = pay_token("tienda-demo.myshopify.com", "gid://shopify/Order/123", SECRET)
    assert read_pay_token(token, SECRET) == ("tienda-demo.myshopify.com", "123")
    payload, sig = token.split(".")
    forged = b64url(b"tienda-demo.myshopify.com|124") + "." + sig
    with pytest.raises(SecurityError):
        read_pay_token(forged, SECRET)
    with pytest.raises(SecurityError):
        read_pay_token(token, "otro-secreto")


@pytest.mark.parametrize("shop", ["evil.com", "x.myshopify.com.evil.com", "", "../x.myshopify.com"])
def test_invalid_shop_domains(shop):
    with pytest.raises(SecurityError):
        valid_shop(shop)


def test_order_gid_normalizes():
    assert order_gid("gid://shopify/OrderIdentity/77") == "gid://shopify/Order/77"
    with pytest.raises(SecurityError):
        order_gid("gid://shopify/Order/abc")
