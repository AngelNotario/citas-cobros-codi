"""Clientes HTTP del conector: API de administración de Shopify y API del motor.

Los dos reciben el transporte inyectado (en pruebas, una función falsa).
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode, urlparse

from citas_cobros.adapters.pey import HttpResponse, Transport, urllib_transport
from citas_cobros.entrypoints import site_auth

from .security import order_gid

SHOPIFY_API_VERSION = "2026-10"
TIMEOUT_SECONDS = 10.0


class ShopifyError(RuntimeError):
    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class EngineError(RuntimeError):
    def __init__(self, message: str, *, status: int, error_type: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.error_type = error_type


# ── Shopify ─────────────────────────────────────────────────────────────────


def exchange_token(
    shop: str,
    id_token: str,
    *,
    client_id: str,
    client_secret: str,
    transport: Transport = urllib_transport,
) -> str:
    """Cambia el token de sesión por un token de acceso offline (token exchange)."""
    body = urlencode(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
            "subject_token": id_token,
            "subject_token_type": "urn:ietf:params:oauth:token-type:id_token",
            "requested_token_type": "urn:shopify:params:oauth:token-type:offline-access-token",
        }
    ).encode()
    response = transport(
        "POST",
        f"https://{shop}/admin/oauth/access_token",
        {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        body,
        TIMEOUT_SECONDS,
    )
    if response.status != 200:
        raise ShopifyError("Shopify rechazó el intercambio de token.", status=response.status)
    token = json.loads(response.body).get("access_token")
    if not token:
        raise ShopifyError("Shopify no devolvió token de acceso.")
    return str(token)


@dataclass(frozen=True, slots=True)
class ShopifyOrder:
    gid: str
    name: str  # p. ej. "#1001"
    outstanding: Decimal
    currency: str
    gateways: tuple[str, ...]
    financial_status: str  # PENDING, PAID, ...
    can_mark_as_paid: bool
    cancelled: bool
    test: bool

    @property
    def number(self) -> str:
        return self.gid.rsplit("/", 1)[-1]


_ORDER_QUERY = """
query Order($id: ID!) {
  order(id: $id) {
    id name test cancelledAt canMarkAsPaid displayFinancialStatus paymentGatewayNames
    totalOutstandingSet { shopMoney { amount currencyCode } }
  }
}
"""

_MARK_PAID = """
mutation MarkPaid($input: OrderMarkAsPaidInput!) {
  orderMarkAsPaid(input: $input) {
    order { id displayFinancialStatus }
    userErrors { field message }
  }
}
"""

_TAGS_ADD = """
mutation Tags($id: ID!, $tags: [String!]!) {
  tagsAdd(id: $id, tags: $tags) { userErrors { field message } }
}
"""

_METAFIELDS_SET = """
mutation Meta($metafields: [MetafieldsSetInput!]!) {
  metafieldsSet(metafields: $metafields) { userErrors { field message } }
}
"""

_SHOP_QUERY = "query { shop { name currencyCode } }"

METAFIELD_NAMESPACE = "codi"


class ShopifyAdmin:
    def __init__(self, shop: str, access_token: str, *, transport: Transport = urllib_transport):
        self._url = f"https://{shop}/admin/api/{SHOPIFY_API_VERSION}/graphql.json"
        self._token = access_token
        self._transport = transport

    def graphql(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        body = json.dumps({"query": query, "variables": variables or {}}).encode()
        response = self._transport(
            "POST",
            self._url,
            {
                "Content-Type": "application/json",
                "Accept": "application/json",
                "X-Shopify-Access-Token": self._token,
            },
            body,
            TIMEOUT_SECONDS,
        )
        if response.status == 401:
            raise ShopifyError("La tienda revocó el acceso de la app.", status=401)
        if response.status != 200:
            raise ShopifyError(f"Shopify respondió {response.status}.", status=response.status)
        data = json.loads(response.body)
        if data.get("errors"):
            raise ShopifyError(f"Error de GraphQL: {data['errors']}")
        return data["data"]

    def shop_info(self) -> tuple[str, str]:
        shop = self.graphql(_SHOP_QUERY)["shop"]
        return str(shop["name"]), str(shop["currencyCode"])

    def get_order(self, order_id: str) -> ShopifyOrder | None:
        node = self.graphql(_ORDER_QUERY, {"id": order_gid(order_id)}).get("order")
        if not node:
            return None
        money = node["totalOutstandingSet"]["shopMoney"]
        return ShopifyOrder(
            gid=node["id"],
            name=node["name"],
            outstanding=Decimal(str(money["amount"])),
            currency=money["currencyCode"],
            gateways=tuple(node.get("paymentGatewayNames") or ()),
            financial_status=str(node.get("displayFinancialStatus") or ""),
            can_mark_as_paid=bool(node.get("canMarkAsPaid")),
            cancelled=bool(node.get("cancelledAt")),
            test=bool(node.get("test")),
        )

    def mark_as_paid(self, order_id: str) -> None:
        result = self.graphql(_MARK_PAID, {"input": {"id": order_gid(order_id)}})
        _raise_user_errors(result["orderMarkAsPaid"])

    def add_tags(self, order_id: str, tags: list[str]) -> None:
        result = self.graphql(_TAGS_ADD, {"id": order_gid(order_id), "tags": tags})
        _raise_user_errors(result["tagsAdd"])

    def set_metafields(self, order_id: str, values: dict[str, str]) -> None:
        metafields = [
            {
                "ownerId": order_gid(order_id),
                "namespace": METAFIELD_NAMESPACE,
                "key": key,
                "type": "url" if key.endswith("_url") else "single_line_text_field",
                "value": value,
            }
            for key, value in values.items()
            if value
        ]
        if metafields:
            _raise_user_errors(
                self.graphql(_METAFIELDS_SET, {"metafields": metafields})["metafieldsSet"]
            )


def _raise_user_errors(payload: dict[str, Any]) -> None:
    errors = payload.get("userErrors") or []
    if errors:
        raise ShopifyError("; ".join(str(e.get("message")) for e in errors))


# ── Motor de cobros ─────────────────────────────────────────────────────────


class EngineClient:
    """Llama a la API del motor firmando igual que el plugin de WordPress (site_auth v1)."""

    def __init__(
        self,
        base_url: str,
        tenant_id: str,
        signing_secret: str,
        *,
        transport: Transport = urllib_transport,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        request_ids: Callable[[], str] = lambda: uuid.uuid4().hex,
    ) -> None:
        if not base_url.startswith("https://"):
            raise ValueError("La URL del motor debe usar HTTPS.")
        self._base = base_url.rstrip("/")
        # La firma usa la ruta sin la etapa de API Gateway (p. ej. /v1/charges, no /dev/v1/...).
        self._stage_prefix = urlparse(self._base).path.rstrip("/")
        self._tenant = tenant_id
        self._secret = signing_secret
        self._transport = transport
        self._clock = clock
        self._ids = request_ids

    def create_charge(self, payload: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        return self._request("POST", "/v1/charges", payload, {"Idempotency-Key": idempotency_key})

    def get_charge(self, charge_id: str) -> dict[str, Any]:
        return self._request("GET", f"/v1/charges/{_charge_id(charge_id)}")

    def cancel_charge(self, charge_id: str, reason: str) -> dict[str, Any]:
        return self._request(
            "POST", f"/v1/charges/{_charge_id(charge_id)}/cancel", {"reason": reason[:200]}
        )

    def simulate_payment(self, charge_id: str) -> dict[str, Any]:
        return self._request("POST", f"/v1/charges/{_charge_id(charge_id)}/simulate", {})

    def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        body = b"" if payload is None else json.dumps(payload, separators=(",", ":")).encode()
        request_id = self._ids()
        timestamp = int(self._clock().timestamp())
        headers = {
            "Accept": "application/json",
            "X-Citas-Tenant": self._tenant,
            "X-Citas-Request-Id": request_id,
            "X-Citas-Timestamp": str(timestamp),
            "X-Citas-Signature": site_auth.sign(
                self._secret, request_id, timestamp, method, path, body
            ),
            **(extra_headers or {}),
        }
        if payload is not None:
            headers["Content-Type"] = "application/json"
        response: HttpResponse = self._transport(
            method,
            self._base + path,
            headers,
            body if payload is not None else None,
            TIMEOUT_SECONDS,
        )
        try:
            data = json.loads(response.body or b"{}")
        except json.JSONDecodeError:
            data = {}
        if not 200 <= response.status < 300:
            err = data.get("error") or {}
            raise EngineError(
                str(err.get("message") or f"El motor respondió {response.status}."),
                status=response.status,
                error_type=err.get("type"),
            )
        return data


def _charge_id(charge_id: str) -> str:
    if not _CHARGE_ID_RE.fullmatch(charge_id or ""):
        raise ValueError("Id de cobro inválido.")
    return charge_id


_CHARGE_ID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,80}$")
