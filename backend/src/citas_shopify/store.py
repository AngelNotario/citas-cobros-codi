"""Datos del conector de Shopify.

DynamoDB (misma tabla del motor, patrón de una sola tabla):

| Registro                   | PK                 | SK              |
|----------------------------|--------------------|-----------------|
| Tienda                     | SHOP#{shop}        | PROFILE         |
| Pedido → cobro             | SHOP#{shop}        | ORDER#{orderId} |
| Negocio del motor → tienda | TENANT#{tenantId}  | SHOPIFY         |

SSM Parameter Store (SecureString, llave administrada aws/ssm):
- /citas-cobros/{env}/shopify/app                    → {"client_id": ..., "client_secret": ...}
- /citas-cobros/{env}/shopify/shops/{shop}/token     → token de acceso offline de la tienda
- /citas-cobros/{env}/tenants/{tenantId}/secrets     → llaves del negocio (las lee el motor)
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets as pysecrets
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from .security import valid_shop

VALID_METHODS = ("QR", "PUSH", "LINK")


class AppNotConfigured(RuntimeError):
    """Todavía no se guardaron el Client ID y el secreto de la app de Shopify en SSM."""


def tenant_id_for(shop: str) -> str:
    """Id estable y sin datos de la tienda: shp_ + 20 hex del SHA-256 del dominio."""
    return "shp_" + hashlib.sha256(valid_shop(shop).encode()).hexdigest()[:20]


def new_signing_secret() -> str:
    return "whsec_" + base64.b64encode(pysecrets.token_bytes(32)).decode()


@dataclass(slots=True)
class ShopSettings:
    test_mode: bool = True
    methods: list[str] = field(default_factory=lambda: list(VALID_METHODS))
    expires_minutes: int = 30
    gateway_name: str = "CoDi"

    def validate(self) -> ShopSettings:
        methods = [m for m in VALID_METHODS if m in {str(x).upper() for x in self.methods}]
        if not methods:
            raise ValueError("Elige al menos una forma de pago CoDi.")
        if not 6 <= int(self.expires_minutes) <= 1440:
            raise ValueError("El tiempo para pagar debe estar entre 6 y 1440 minutos.")
        name = str(self.gateway_name).strip()
        if not 1 <= len(name) <= 60:
            raise ValueError("Escribe el nombre de la forma de pago manual (máx. 60 caracteres).")
        return ShopSettings(bool(self.test_mode), methods, int(self.expires_minutes), name)


@dataclass(slots=True)
class ShopRecord:
    shop: str
    tenant_id: str
    name: str = ""
    installed: bool = True
    configured: bool = False  # ya tiene llave de pey y secreto de webhook
    settings: ShopSettings = field(default_factory=ShopSettings)
    updated_at: str = ""


@dataclass(slots=True)
class OrderLink:
    shop: str
    order_id: str
    order_name: str
    charge_id: str
    method: str
    amount: str
    livemode: bool
    status: str = "PENDING"
    attempt: int = 1
    created_at: str = ""


class ShopStore:
    def __init__(
        self,
        ddb: Any,
        table: str,
        ssm: Any,
        *,
        env_name: str,
        tenant_secrets_template: str,
        clock=lambda: datetime.now(UTC),
    ) -> None:
        self._ddb = ddb
        self._table = table
        self._ssm = ssm
        self._root = f"/citas-cobros/{env_name}/shopify"
        self._tenant_template = tenant_secrets_template
        self._clock = clock
        self._app: tuple[float, dict[str, str]] | None = None

    # ── Tiendas ─────────────────────────────────────────────────────────────
    def get_shop(self, shop: str) -> ShopRecord | None:
        item = self._get(f"SHOP#{valid_shop(shop)}", "PROFILE")
        if not item:
            return None
        s = json.loads(item["settings"]["S"])
        return ShopRecord(
            shop=shop,
            tenant_id=item["tenant_id"]["S"],
            name=item.get("name", {}).get("S", ""),
            installed=item["installed"]["BOOL"],
            configured=item["configured"]["BOOL"],
            settings=ShopSettings(**s),
            updated_at=item.get("updated_at", {}).get("S", ""),
        )

    def put_shop(self, record: ShopRecord) -> None:
        now = self._clock().isoformat()
        s = record.settings
        self._ddb.transact_write_items(
            TransactItems=[
                {
                    "Put": {
                        "TableName": self._table,
                        "Item": {
                            "PK": {"S": f"SHOP#{valid_shop(record.shop)}"},
                            "SK": {"S": "PROFILE"},
                            "type": {"S": "SHOPIFY_SHOP"},
                            "tenant_id": {"S": record.tenant_id},
                            "name": {"S": record.name or record.shop},
                            "installed": {"BOOL": record.installed},
                            "configured": {"BOOL": record.configured},
                            "settings": {
                                "S": json.dumps(
                                    {
                                        "test_mode": s.test_mode,
                                        "methods": s.methods,
                                        "expires_minutes": s.expires_minutes,
                                        "gateway_name": s.gateway_name,
                                    }
                                )
                            },
                            "updated_at": {"S": now},
                        },
                    }
                },
                {
                    "Put": {
                        "TableName": self._table,
                        "Item": {
                            "PK": {"S": f"TENANT#{record.tenant_id}"},
                            "SK": {"S": "SHOPIFY"},
                            "type": {"S": "SHOPIFY_TENANT_MAP"},
                            "shop": {"S": record.shop},
                        },
                    }
                },
            ]
        )

    def shop_for_tenant(self, tenant_id: str) -> str | None:
        item = self._get(f"TENANT#{tenant_id}", "SHOPIFY")
        return item["shop"]["S"] if item else None

    # ── Pedidos ─────────────────────────────────────────────────────────────
    def get_order(self, shop: str, order_id: str) -> OrderLink | None:
        item = self._get(f"SHOP#{valid_shop(shop)}", f"ORDER#{order_id}")
        return _item_to_order(shop, item) if item else None

    def put_order(self, link: OrderLink) -> None:
        self._ddb.put_item(
            TableName=self._table,
            Item={
                "PK": {"S": f"SHOP#{valid_shop(link.shop)}"},
                "SK": {"S": f"ORDER#{link.order_id}"},
                "type": {"S": "SHOPIFY_ORDER"},
                "order_name": {"S": link.order_name},
                "charge_id": {"S": link.charge_id},
                "method": {"S": link.method},
                "amount": {"S": link.amount},
                "livemode": {"BOOL": link.livemode},
                "status": {"S": link.status},
                "attempt": {"N": str(link.attempt)},
                "created_at": {"S": link.created_at or self._clock().isoformat()},
            },
        )

    def recent_orders(self, shop: str, limit: int = 20) -> list[OrderLink]:
        response = self._ddb.query(
            TableName=self._table,
            KeyConditionExpression="PK = :pk AND begins_with(SK, :sk)",
            ExpressionAttributeValues={
                ":pk": {"S": f"SHOP#{valid_shop(shop)}"},
                ":sk": {"S": "ORDER#"},
            },
        )
        orders = [_item_to_order(shop, item) for item in response.get("Items", [])]
        return sorted(orders, key=lambda o: o.created_at, reverse=True)[:limit]

    def delete_shop_data(self, shop: str) -> None:
        """Borra todo lo de la tienda (webhook shop/redact o desinstalación definitiva)."""
        pk = f"SHOP#{valid_shop(shop)}"
        response = self._ddb.query(
            TableName=self._table,
            KeyConditionExpression="PK = :pk",
            ExpressionAttributeValues={":pk": {"S": pk}},
        )
        for item in response.get("Items", []):
            self._ddb.delete_item(TableName=self._table, Key={"PK": item["PK"], "SK": item["SK"]})
        self.delete_access_token(shop)

    # ── Secretos ────────────────────────────────────────────────────────────
    def _app_credentials(self) -> dict[str, str]:
        cached = self._app
        if cached and time.monotonic() - cached[0] < 300:
            return cached[1]
        try:
            value = self._ssm.get_parameter(Name=f"{self._root}/app", WithDecryption=True)
        except self._ssm.exceptions.ParameterNotFound as exc:
            raise AppNotConfigured("La app de Shopify todavía no está configurada.") from exc
        data = json.loads(value["Parameter"]["Value"])
        if not data.get("client_id") or not data.get("client_secret"):
            raise AppNotConfigured("La app de Shopify todavía no está configurada.")
        self._app = (time.monotonic(), data)
        return data

    def app_client_id(self) -> str:
        return str(self._app_credentials()["client_id"])

    def app_client_secret(self) -> str:
        return str(self._app_credentials()["client_secret"])

    def save_access_token(self, shop: str, token: str) -> None:
        self._put_secure(f"{self._root}/shops/{valid_shop(shop)}/token", token)

    def access_token(self, shop: str) -> str | None:
        try:
            value = self._ssm.get_parameter(
                Name=f"{self._root}/shops/{valid_shop(shop)}/token", WithDecryption=True
            )
        except self._ssm.exceptions.ParameterNotFound:
            return None
        return str(value["Parameter"]["Value"])

    def delete_access_token(self, shop: str) -> None:
        try:
            self._ssm.delete_parameter(Name=f"{self._root}/shops/{valid_shop(shop)}/token")
        except self._ssm.exceptions.ParameterNotFound:
            pass

    def tenant_secrets(self, tenant_id: str) -> dict[str, str]:
        try:
            value = self._ssm.get_parameter(
                Name=self._tenant_template.format(tenant_id=tenant_id), WithDecryption=True
            )
        except self._ssm.exceptions.ParameterNotFound:
            return {}
        return json.loads(value["Parameter"]["Value"])

    def save_tenant_secrets(self, tenant_id: str, values: dict[str, str]) -> None:
        self._put_secure(self._tenant_template.format(tenant_id=tenant_id), json.dumps(values))

    # ── Utilidades ──────────────────────────────────────────────────────────
    def _get(self, pk: str, sk: str) -> dict[str, Any] | None:
        response = self._ddb.get_item(
            TableName=self._table, Key={"PK": {"S": pk}, "SK": {"S": sk}}, ConsistentRead=True
        )
        return response.get("Item")

    def _put_secure(self, name: str, value: str) -> None:
        self._ssm.put_parameter(
            Name=name, Value=value, Type="SecureString", KeyId="alias/aws/ssm", Overwrite=True
        )


def _item_to_order(shop: str, item: dict[str, Any]) -> OrderLink:
    return OrderLink(
        shop=shop,
        order_id=item["SK"]["S"].removeprefix("ORDER#"),
        order_name=item["order_name"]["S"],
        charge_id=item["charge_id"]["S"],
        method=item["method"]["S"],
        amount=item["amount"]["S"],
        livemode=item["livemode"]["BOOL"],
        status=item["status"]["S"],
        attempt=int(item["attempt"]["N"]),
        created_at=item["created_at"]["S"],
    )
