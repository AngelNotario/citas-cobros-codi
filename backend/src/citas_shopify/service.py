"""Casos de uso del conector de Shopify.

Flujo:
1. La tienda instala la app → token exchange → se guarda el token offline.
2. En la pantalla de ajustes pega su llave de pey y el secreto del webhook →
   se crea su negocio (tenant) en el motor, con aviso a /shopify/engine-callback/{tenant}.
3. El cliente compra con la forma de pago manual "CoDi" → en la página de gracias
   (o desde el estado del pedido) abre nuestra página de pago → se crea el cobro.
4. pey avisa al motor → el motor avisa a este conector → el pedido se marca como
   pagado en Shopify, con etiqueta y clave de rastreo.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from citas_cobros.adapters import standard_webhooks
from citas_cobros.domain.tenant import Tenant

from .clients import EngineClient, ShopifyAdmin, ShopifyError, ShopifyOrder
from .security import (
    SecurityError,
    order_numeric_id,
    pay_token,
    read_pay_token,
    valid_shop,
    verify_session_token,
)
from .store import OrderLink, ShopRecord, ShopSettings, ShopStore, new_signing_secret, tenant_id_for

logger = logging.getLogger("citas_shopify")

BOOKING_PREFIX = "shopify:"
TAG_PENDING = "CoDi pendiente"
TAG_PAID = "CoDi pagado"
TAG_REVIEW = "CoDi revisar"
TAG_EXPIRED = "CoDi vencido"
TAG_TEST = "CoDi prueba"


class NotConfigured(RuntimeError):
    """La tienda todavía no termina de configurar la app."""


class OrderNotPayable(RuntimeError):
    """El pedido no existe, ya se pagó, se canceló o no eligió CoDi."""

    def __init__(self, message: str, code: str = "NOT_PAYABLE") -> None:
        super().__init__(message)
        self.code = code


@dataclass
class Config:
    engine_url: str  # https://.../dev/
    public_url: str  # https://.../dev  (este conector)
    client_id: str | None = None  # si no se da, se lee de SSM cuando se necesita


class ShopifyConnector:
    def __init__(
        self,
        store: ShopStore,
        tenants: Any,  # TenantRepository del motor (get/put)
        config: Config,
        *,
        token_exchanger: Callable[[str, str], str],
        admin_factory: Callable[[str, str], ShopifyAdmin],
        engine_factory: Callable[[str, str], EngineClient],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.store = store
        self.tenants = tenants
        self.config = config
        self._exchange = token_exchanger
        self._admin_factory = admin_factory
        self._engine_factory = engine_factory
        self._clock = clock

    # ── Autenticación e instalación ─────────────────────────────────────────
    @property
    def client_id(self) -> str:
        return self.config.client_id or self.store.app_client_id()

    def authenticate(self, id_token: str) -> str:
        return verify_session_token(
            id_token,
            client_id=self.client_id,
            client_secret=self.store.app_client_secret(),
            now=self._clock(),
        ).shop

    def ensure_installed(self, shop: str, id_token: str) -> ShopRecord:
        """Primera apertura de la app (instalación administrada por Shopify)."""
        shop = valid_shop(shop)
        record = self.store.get_shop(shop)
        if record is None or not record.installed or not self.store.access_token(shop):
            token = self._exchange(shop, id_token)
            self.store.save_access_token(shop, token)
            name = shop
            try:
                name, currency = self._admin_factory(shop, token).shop_info()
                if currency != "MXN":
                    logger.warning("Tienda con moneda distinta a MXN", extra={"shop": shop})
            except ShopifyError:
                logger.warning("No se pudo leer el nombre de la tienda", extra={"shop": shop})
            record = record or ShopRecord(shop=shop, tenant_id=tenant_id_for(shop))
            record.installed = True
            record.name = name
            self.store.put_shop(record)
            logger.info("Tienda instalada", extra={"shop": shop})
        return record

    # ── Ajustes ─────────────────────────────────────────────────────────────
    def settings_view(self, shop: str) -> dict[str, Any]:
        record = self._record(shop)
        secrets = self.store.tenant_secrets(record.tenant_id)
        return {
            "shop": record.shop,
            "shopName": record.name,
            "configured": record.configured,
            "hasPeyApiKey": bool(secrets.get("pey_api_key")),
            "hasPeyWebhookSecret": bool(secrets.get("pey_webhook_secret")),
            "peyWebhookUrl": self.config.engine_url.rstrip("/")
            + f"/webhooks/pey/{record.tenant_id}",
            "settings": asdict(record.settings),
            "recentOrders": [asdict(o) for o in self.store.recent_orders(shop)],
        }

    def save_settings(self, shop: str, data: Mapping[str, Any]) -> dict[str, Any]:
        record = self._record(shop)
        current = record.settings
        record.settings = ShopSettings(
            test_mode=bool(data.get("testMode", current.test_mode)),
            methods=list(data.get("methods", current.methods)),
            expires_minutes=int(data.get("expiresMinutes", current.expires_minutes)),
            gateway_name=str(data.get("gatewayName", current.gateway_name)),
        ).validate()

        secrets = self.store.tenant_secrets(record.tenant_id)
        api_key = str(data.get("peyApiKey") or "").strip()
        webhook_secret = str(data.get("peyWebhookSecret") or "").strip()
        if webhook_secret and not webhook_secret.startswith("whsec_"):
            raise ValueError('El secreto del webhook de pey empieza con "whsec_".')
        if api_key:
            secrets["pey_api_key"] = api_key
        if webhook_secret:
            secrets["pey_webhook_secret"] = webhook_secret
        secrets.setdefault("site_signing_secret", new_signing_secret())
        self.store.save_tenant_secrets(record.tenant_id, secrets)

        record.configured = bool(secrets.get("pey_api_key") and secrets.get("pey_webhook_secret"))
        self.tenants.put(
            Tenant(
                id=record.tenant_id,
                name=record.name or record.shop,
                callback_url=f"{self.config.public_url.rstrip('/')}/shopify/engine-callback/{record.tenant_id}",
            )
        )
        self.store.put_shop(record)
        logger.info(
            "Ajustes guardados", extra={"shop": record.shop, "configured": record.configured}
        )
        return self.settings_view(shop)

    # ── Página de pago ──────────────────────────────────────────────────────
    def pay_url(self, shop: str, order_id: str) -> str:
        token = pay_token(shop, order_id, self.store.app_client_secret())
        return f"{self.config.public_url.rstrip('/')}/shopify/pay/{token}"

    def order_state(self, token: str) -> dict[str, Any]:
        shop, order_id = read_pay_token(token, self.store.app_client_secret())
        record, admin = self._ready(shop)
        order = admin.get_order(order_id)
        link = self.store.get_order(shop, order_id)
        charge = None
        if link:
            charge = self._engine(record).get_charge(link.charge_id)
            if charge.get("status") != link.status:
                self.apply_charge(shop, order_id, charge, admin=admin)
        return self._view(record, order, charge)

    def start_charge(self, token: str, method: str, phone: str | None) -> dict[str, Any]:
        shop, order_id = read_pay_token(token, self.store.app_client_secret())
        record, admin = self._ready(shop)
        order = admin.get_order(order_id)
        self._assert_payable(record, order)
        method = str(method).upper()
        if method not in record.settings.methods:
            raise ValueError("Esa forma de pago no está disponible en esta tienda.")
        digits = "".join(ch for ch in str(phone or "") if ch.isdigit())
        if digits.startswith("52") and len(digits) == 12:
            digits = digits[2:]
        if method == "PUSH" and len(digits) != 10:
            raise ValueError("Escribe el celular de 10 dígitos registrado en tu banco.")

        engine = self._engine(record)
        link = self.store.get_order(shop, order_id)
        if link and link.status == "PENDING":
            current = engine.get_charge(link.charge_id)
            if current.get("status") == "PENDING" and current.get("method") == method:
                return self._view(record, order, current)
            if current.get("status") == "PENDING":
                engine.cancel_charge(link.charge_id, "El cliente eligió otra forma de pago.")
        elif link and link.status == "PAID":
            raise OrderNotPayable("Este pedido ya está pagado.", "PAID")

        attempt = (link.attempt + 1) if link else 1
        amount = order.outstanding.quantize(Decimal("0.01"))
        payload: dict[str, Any] = {
            "bookingRef": f"{BOOKING_PREFIX}{order.number}",
            "amount": str(amount),
            "method": method,
            "concept": f"Pedido {order.name} {record.name}"[:40],
            "expiresInSeconds": record.settings.expires_minutes * 60,
            "mode": "test" if record.settings.test_mode else "live",
        }
        if method == "PUSH":
            payload["phone"] = digits
        if method == "LINK":
            payload["successUrl"] = self.pay_url(shop, order_id)
            payload["backUrl"] = self.pay_url(shop, order_id)
        charge = engine.create_charge(payload, f"shopify-{order.number}-{attempt}")
        self.store.put_order(
            OrderLink(
                shop=shop,
                order_id=order.number,
                order_name=order.name,
                charge_id=str(charge["id"]),
                method=method,
                amount=str(amount),
                livemode=bool(charge.get("livemode", True)),
                status=str(charge.get("status", "PENDING")),
                attempt=attempt,
            )
        )
        logger.info("Cobro creado para pedido", extra={"shop": shop, "charge": charge["id"]})
        return self._view(record, order, charge)

    def simulate(self, shop: str, order_id: str) -> dict[str, Any]:
        record, admin = self._ready(shop)
        link = self.store.get_order(shop, order_numeric_id(order_id))
        if not link:
            raise OrderNotPayable("Ese pedido todavía no tiene cobro CoDi.", "NO_CHARGE")
        charge = self._engine(record).simulate_payment(link.charge_id)
        self.apply_charge(shop, link.order_id, charge, admin=admin)
        return charge

    # ── Avisos ──────────────────────────────────────────────────────────────
    def handle_engine_callback(
        self, tenant_id: str, headers: Mapping[str, str], body: bytes
    ) -> str:
        shop = self.store.shop_for_tenant(tenant_id)
        if not shop:
            raise SecurityError("Negocio desconocido.")
        secret = self.store.tenant_secrets(tenant_id).get("site_signing_secret")
        if not secret:
            raise SecurityError("Negocio sin secreto.")
        standard_webhooks.verify(headers, body, secret, now=self._clock())
        charge = json.loads(body).get("charge") or {}
        ref = str(charge.get("bookingRef") or "")
        if not ref.startswith(BOOKING_PREFIX):
            return "ignored"
        self.apply_charge(shop, ref.removeprefix(BOOKING_PREFIX), charge)
        return "processed"

    def apply_charge(
        self,
        shop: str,
        order_id: str,
        charge: Mapping[str, Any],
        *,
        admin: ShopifyAdmin | None = None,
    ) -> None:
        link = self.store.get_order(shop, order_id)
        charge_id = str(charge.get("id") or "")
        if link and charge_id and charge_id != link.charge_id:
            # Aviso de un intento anterior (el cliente cambió de forma de pago).
            if charge.get("status") != "PAID":
                return
        status = str(charge.get("status") or "")
        admin = admin or self._admin(shop)
        livemode = bool(charge.get("livemode", True))
        tracking = charge.get("trackingKey") or charge.get("tracking_key")
        if status == "PAID":
            order = admin.get_order(order_id)
            if order and order.can_mark_as_paid:
                admin.mark_as_paid(order_id)
            admin.add_tags(order_id, [TAG_PAID] + ([] if livemode else [TAG_TEST]))
            admin.set_metafields(
                order_id, {"tracking_key": str(tracking or ""), "charge_id": charge_id}
            )
        elif status == "NEEDS_REVIEW":
            admin.add_tags(order_id, [TAG_REVIEW])
            reason = charge.get("reviewReason") or charge.get("review_reason") or ""
            admin.set_metafields(order_id, {"review_reason": str(reason)[:250]})
        elif status in {"EXPIRED", "CANCELED"} and (not link or link.charge_id == charge_id):
            admin.add_tags(order_id, [TAG_EXPIRED])
        if link and link.charge_id == charge_id and link.status != status:
            link.status = status
            self.store.put_order(link)
        logger.info(
            "Pedido actualizado", extra={"shop": shop, "charge": charge_id, "status": status}
        )

    def handle_shopify_webhook(self, topic: str, shop: str, payload: Mapping[str, Any]) -> str:
        shop = valid_shop(shop)
        if topic == "orders/create":
            record = self.store.get_shop(shop)
            if not record or not record.configured:
                return "ignored"
            gateways = [str(g) for g in payload.get("payment_gateway_names") or []]
            if not _uses_gateway(gateways, record.settings.gateway_name):
                return "ignored"
            if str(payload.get("financial_status")) not in {"pending", "partially_paid"}:
                return "ignored"
            order_id = str(payload["id"])
            admin = self._admin(shop)
            admin.add_tags(order_id, [TAG_PENDING])
            admin.set_metafields(order_id, {"pay_url": self.pay_url(shop, order_id)})
            return "processed"
        if topic == "app/uninstalled":
            record = self.store.get_shop(shop)
            if record:
                record.installed = False
                self.store.put_shop(record)
            self.store.delete_access_token(shop)
            return "processed"
        if topic == "shop/redact":
            self.store.delete_shop_data(shop)
            return "processed"
        if topic in {"customers/data_request", "customers/redact"}:
            # No guardamos datos de clientes de Shopify (solo id y número de pedido).
            return "processed"
        return "ignored"

    # ── Utilidades ──────────────────────────────────────────────────────────
    def _record(self, shop: str) -> ShopRecord:
        record = self.store.get_shop(valid_shop(shop))
        if not record or not record.installed:
            raise NotConfigured("La app no está instalada en esta tienda.")
        return record

    def _ready(self, shop: str) -> tuple[ShopRecord, ShopifyAdmin]:
        record = self._record(shop)
        if not record.configured:
            raise NotConfigured("La tienda todavía no termina de configurar los pagos CoDi.")
        return record, self._admin(shop)

    def _admin(self, shop: str) -> ShopifyAdmin:
        token = self.store.access_token(shop)
        if not token:
            raise NotConfigured("La app no tiene acceso a esta tienda.")
        return self._admin_factory(shop, token)

    def _engine(self, record: ShopRecord) -> EngineClient:
        secret = self.store.tenant_secrets(record.tenant_id).get("site_signing_secret")
        if not secret:
            raise NotConfigured("La tienda todavía no termina de configurar los pagos CoDi.")
        return self._engine_factory(record.tenant_id, secret)

    def _assert_payable(self, record: ShopRecord, order: ShopifyOrder | None) -> None:
        if order is None:
            # En la página de gracias el pedido puede tardar unos segundos en existir.
            raise OrderNotPayable("Estamos preparando tu pedido…", "NOT_FOUND")
        if order.cancelled:
            raise OrderNotPayable("El pedido está cancelado.", "CANCELLED")
        if order.financial_status == "PAID" or order.outstanding <= 0:
            raise OrderNotPayable("Este pedido ya está pagado.", "PAID")
        if order.currency != "MXN":
            raise OrderNotPayable("CoDi solo cobra en pesos mexicanos (MXN).", "CURRENCY")
        if not _uses_gateway(list(order.gateways), record.settings.gateway_name):
            raise OrderNotPayable("Este pedido no eligió pagar con CoDi.", "GATEWAY")

    def _view(
        self, record: ShopRecord, order: ShopifyOrder | None, charge: Mapping[str, Any] | None
    ) -> dict[str, Any]:
        problem = problem_code = None
        try:
            if charge is None or charge.get("status") != "PAID":
                self._assert_payable(record, order)
        except OrderNotPayable as exc:
            problem, problem_code = str(exc), exc.code
        paid = bool(order and order.financial_status == "PAID") or bool(
            charge and charge.get("status") == "PAID"
        )
        return {
            "shopName": record.name,
            "orderName": order.name if order else None,
            "amount": str(order.outstanding.quantize(Decimal("0.01"))) if order else None,
            "currency": order.currency if order else None,
            "paid": paid,
            "problem": None if paid else problem,
            "problemCode": None if paid else problem_code,
            "methods": record.settings.methods,
            "testMode": record.settings.test_mode,
            "charge": _public_charge(charge),
        }


def _uses_gateway(gateways: list[str], name: str) -> bool:
    wanted = name.strip().casefold()
    return any(g.strip().casefold() == wanted for g in gateways)


def _public_charge(charge: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not charge:
        return None
    return {
        "id": charge.get("id"),
        "status": charge.get("status"),
        "method": charge.get("method"),
        "qrString": charge.get("qr_string"),
        "paymentUrl": charge.get("payment_url"),
        "expiresAt": charge.get("expires_at"),
        "trackingKey": charge.get("tracking_key"),
        "livemode": charge.get("livemode"),
    }
