"""Verificaciones de seguridad del conector de Shopify (solo librería estándar).

- Token de sesión (id_token) de App Bridge: JWT HS256 firmado con el secreto de la app.
- Webhooks de Shopify: X-Shopify-Hmac-Sha256 = base64(HMAC-SHA256(secreto, cuerpo)).
- Links de pago: tokens propios firmados con HMAC, para que nadie pueda inventar
  el link de pago de un pedido ajeno.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlparse

SHOP_RE = re.compile(r"^[a-z0-9][a-z0-9\-]*\.myshopify\.com$")
LEEWAY_SECONDS = 10


class SecurityError(Exception):
    """Firma, token o dato de origen inválido. Se responde 401 sin dar detalles."""


def valid_shop(shop: str | None) -> str:
    shop = (shop or "").strip().lower()
    if not SHOP_RE.fullmatch(shop):
        raise SecurityError("Dominio de tienda inválido.")
    return shop


def _b64url_decode(part: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))
    except (binascii.Error, ValueError) as exc:
        raise SecurityError("Token mal formado.") from exc


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


@dataclass(frozen=True, slots=True)
class SessionToken:
    shop: str
    user_id: str | None


def verify_session_token(
    token: str, *, client_id: str, client_secret: str, now: datetime | None = None
) -> SessionToken:
    """Valida el id_token que App Bridge entrega a la app embebida."""
    try:
        header_b64, payload_b64, signature_b64 = token.split(".")
    except (AttributeError, ValueError) as exc:
        raise SecurityError("Token mal formado.") from exc
    try:
        header = json.loads(_b64url_decode(header_b64))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise SecurityError("Token mal formado.") from exc
    if not isinstance(header, dict) or header.get("alg") != "HS256":
        raise SecurityError("Algoritmo de token no permitido.")
    expected = hmac.new(
        client_secret.encode(), f"{header_b64}.{payload_b64}".encode(), hashlib.sha256
    ).digest()
    if not hmac.compare_digest(expected, _b64url_decode(signature_b64)):
        raise SecurityError("Firma del token inválida.")
    try:
        claims = json.loads(_b64url_decode(payload_b64))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise SecurityError("Token mal formado.") from exc
    if not isinstance(claims, dict):
        raise SecurityError("Token mal formado.")

    current = int((now or datetime.now(UTC)).timestamp())
    if int(claims.get("exp", 0)) < current - LEEWAY_SECONDS:
        raise SecurityError("Token vencido.")
    if int(claims.get("nbf", 0)) > current + LEEWAY_SECONDS:
        raise SecurityError("Token todavía no válido.")
    aud = claims.get("aud")
    if aud != client_id and not (isinstance(aud, list) and client_id in aud):
        raise SecurityError("El token es de otra app.")
    shop = valid_shop(urlparse(str(claims.get("dest", ""))).hostname)
    if urlparse(str(claims.get("iss", ""))).hostname != shop:
        raise SecurityError("Emisor del token inválido.")
    return SessionToken(shop=shop, user_id=str(claims["sub"]) if claims.get("sub") else None)


def verify_webhook(body: bytes, hmac_header: str | None, client_secret: str) -> None:
    if not hmac_header:
        raise SecurityError("Falta la firma del webhook.")
    expected = base64.b64encode(hmac.new(client_secret.encode(), body, hashlib.sha256).digest())
    if not hmac.compare_digest(expected, hmac_header.strip().encode()):
        raise SecurityError("Firma del webhook inválida.")


# ── Links de pago ─────────────────────────────────────────────────────────────
_PAY_PREFIX = b"codi-pay-v1:"


def pay_token(shop: str, order_id: str, secret: str) -> str:
    payload = f"{valid_shop(shop)}|{_numeric(order_id)}".encode()
    sig = hmac.new(secret.encode(), _PAY_PREFIX + payload, hashlib.sha256).digest()[:16]
    return f"{_b64url(payload)}.{_b64url(sig)}"


def read_pay_token(token: str, secret: str) -> tuple[str, str]:
    """Devuelve (tienda, id numérico del pedido) o lanza SecurityError."""
    try:
        payload_b64, sig_b64 = token.split(".")
    except ValueError as exc:
        raise SecurityError("Link de pago inválido.") from exc
    payload = _b64url_decode(payload_b64)
    expected = hmac.new(secret.encode(), _PAY_PREFIX + payload, hashlib.sha256).digest()[:16]
    if not hmac.compare_digest(expected, _b64url_decode(sig_b64)):
        raise SecurityError("Link de pago inválido.")
    shop, _, order_id = payload.decode().partition("|")
    return valid_shop(shop), _numeric(order_id)


def _numeric(order_id: str) -> str:
    """Acepta '123' o 'gid://shopify/Order/123' y devuelve '123'."""
    value = str(order_id).rsplit("/", 1)[-1]
    if not value.isdigit():
        raise SecurityError("Id de pedido inválido.")
    return value


def order_numeric_id(order_id: str) -> str:
    return _numeric(order_id)


def order_gid(order_id: str) -> str:
    return f"gid://shopify/Order/{_numeric(order_id)}"
