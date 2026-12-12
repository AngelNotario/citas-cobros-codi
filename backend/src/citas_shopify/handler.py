"""Lambda del conector de Shopify (API Gateway REST, integración proxy).

Rutas:
    GET  /shopify/app                              pantalla de ajustes (embebida en Shopify)
    GET  /shopify/api/settings                     ajustes (token de sesión de App Bridge)
    POST /shopify/api/settings                     guardar ajustes
    POST /shopify/api/orders/{orderId}/simulate    simular pago (solo modo prueba)
    POST /shopify/webhooks                         webhooks de Shopify (HMAC)
    GET  /shopify/pay/start?shop=&order=           desde la página de gracias → link firmado
    GET  /shopify/pay/{token}                      página de pago del cliente
    GET  /shopify/pay/{token}/state                estado (consulta cada 3 s)
    POST /shopify/pay/{token}/charge               crear el cobro con la forma elegida
    GET  /shopify/static/{name}                    librería del QR
    POST /shopify/engine-callback/{tenantId}       avisos firmados del motor
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from typing import Any

from citas_cobros.application.errors import InvalidWebhookSignature
from citas_cobros.entrypoints import logs
from citas_cobros.entrypoints.http import json_body, raw_body
from citas_cobros.entrypoints.site_auth import header

from . import pages
from .clients import EngineClient, EngineError, ShopifyAdmin, ShopifyError, exchange_token
from .security import SecurityError, valid_shop, verify_webhook
from .service import Config, NotConfigured, OrderNotPayable, ShopifyConnector
from .store import AppNotConfigured

logs.configure()
logger = logging.getLogger("citas_shopify.handler")

MAX_BODY_BYTES = 64 * 1024
_JSON = {
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
}

_connector_factory: Callable[[str], ShopifyConnector] | None = None


def _respond(status: int, payload: Any, headers: dict[str, str] | None = None) -> dict[str, Any]:
    return {
        "statusCode": status,
        "headers": {**_JSON, **(headers or {})},
        "body": json.dumps(payload, ensure_ascii=False, default=str),
    }


def _error(status: int, code: str, message: str) -> dict[str, Any]:
    return _respond(status, {"error": {"type": code, "message": message}})


def _html(body: str, status: int = 200, extra: dict[str, str] | None = None) -> dict[str, Any]:
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "text/html; charset=utf-8",
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            **(extra or {}),
        },
        "body": body,
    }


def public_url(event: dict[str, Any]) -> str:
    """URL base de esta API (https://dominio/etapa), o PUBLIC_URL si hay dominio propio."""
    configured = os.environ.get("PUBLIC_URL")
    if configured:
        return configured.rstrip("/")
    ctx = event.get("requestContext") or {}
    return f"https://{ctx.get('domainName')}/{ctx.get('stage')}"


def _bearer(event: dict[str, Any]) -> str:
    value = header(event.get("headers"), "Authorization") or ""
    if not value.startswith("Bearer "):
        raise SecurityError("Falta el token de sesión.")
    return value.removeprefix("Bearer ").strip()


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    try:
        return _route(event)
    except (SecurityError, InvalidWebhookSignature) as exc:
        logger.warning(
            "Petición rechazada", extra={"reason": str(exc), "path": event.get("resource")}
        )
        return _error(401, "UNAUTHORIZED", "No autorizado.")
    except AppNotConfigured as exc:
        logger.warning("Falta configurar la app de Shopify en SSM")
        return _error(503, "APP_NOT_CONFIGURED", str(exc))
    except NotConfigured as exc:
        return _error(409, "NOT_CONFIGURED", str(exc))
    except OrderNotPayable as exc:
        return _error(409, exc.code, str(exc))
    except EngineError as exc:
        logger.warning(
            "El motor rechazó la petición", extra={"status": exc.status, "type": exc.error_type}
        )
        status = exc.status if 400 <= exc.status < 500 and exc.status != 401 else 502
        return _error(status, exc.error_type or "ENGINE_ERROR", str(exc))
    except ShopifyError as exc:
        logger.warning(
            "Fallo al hablar con Shopify", extra={"status": exc.status, "reason": str(exc)}
        )
        return _error(
            502, "SHOPIFY_ERROR", "No pudimos comunicarnos con Shopify. Intenta de nuevo."
        )
    except ValueError as exc:
        return _error(400, "INVALID_REQUEST", str(exc))
    except Exception:  # noqa: BLE001
        logger.exception("Error inesperado")
        return _error(500, "INTERNAL_ERROR", "Error interno.")


def _route(event: dict[str, Any]) -> dict[str, Any]:
    method = event.get("httpMethod")
    resource = event.get("resource")
    params = event.get("pathParameters") or {}
    query = event.get("queryStringParameters") or {}
    body = raw_body(event)
    if len(body) > MAX_BODY_BYTES:
        return _error(413, "PAYLOAD_TOO_LARGE", "El cuerpo es demasiado grande.")
    if (method, resource) == ("GET", "/shopify/static/{name}"):
        data = pages.static_file(params.get("name", ""))
        if data is None:
            return _error(404, "NOT_FOUND", "No encontrado.")
        return {
            "statusCode": 200,
            "headers": {
                "Content-Type": "application/javascript; charset=utf-8",
                "Cache-Control": "public, max-age=86400",
            },
            "body": data.decode(),
        }

    connector = connector_for(event)

    if (method, resource) == ("GET", "/shopify/app"):
        id_token = query.get("id_token")
        if not id_token:
            return _html(pages.error_page("Abre esta app desde el panel de tu tienda Shopify."))
        shop = connector.authenticate(id_token)
        connector.ensure_installed(shop, id_token)
        csp = f"frame-ancestors https://{shop} https://admin.shopify.com;"
        return _html(pages.admin_page(connector.client_id), extra={"Content-Security-Policy": csp})

    if resource == "/shopify/api/settings":
        shop = connector.authenticate(_bearer(event))
        if method == "GET":
            return _respond(200, connector.settings_view(shop))
        if method == "POST":
            return _respond(200, connector.save_settings(shop, json_body(event)))

    if (method, resource) == ("POST", "/shopify/api/orders/{orderId}/simulate"):
        shop = connector.authenticate(_bearer(event))
        record = connector.store.get_shop(shop)
        if not record or not record.settings.test_mode:
            return _error(
                409, "NOT_IN_TEST_MODE", "Solo se puede simular con el modo prueba activo."
            )
        return _respond(200, connector.simulate(shop, params.get("orderId", "")))

    if (method, resource) == ("POST", "/shopify/webhooks"):
        verify_webhook(
            body,
            header(event.get("headers"), "X-Shopify-Hmac-Sha256"),
            connector.store.app_client_secret(),
        )
        topic = header(event.get("headers"), "X-Shopify-Topic") or ""
        shop = header(event.get("headers"), "X-Shopify-Shop-Domain") or ""
        outcome = connector.handle_shopify_webhook(topic, shop, json.loads(body or b"{}"))
        logger.info("Webhook de Shopify", extra={"topic": topic, "shop": shop, "outcome": outcome})
        return _respond(200, {"outcome": outcome})

    if (method, resource) == ("GET", "/shopify/pay/start"):
        shop = valid_shop(query.get("shop"))
        url = connector.pay_url(shop, str(query.get("order") or ""))
        return {
            "statusCode": 302,
            "headers": {"Location": url, "Cache-Control": "no-store"},
            "body": "",
        }

    if (method, resource) == ("GET", "/shopify/pay/{token}"):
        token = params.get("token", "")
        try:
            state = connector.order_state(token)
        except (SecurityError, NotConfigured, OrderNotPayable) as exc:
            message = (
                str(exc) if not isinstance(exc, SecurityError) else "El link de pago no es válido."
            )
            return _html(pages.error_page(message), 404 if isinstance(exc, SecurityError) else 409)
        return _html(pages.pay_page(token, state))

    if (method, resource) == ("GET", "/shopify/pay/{token}/state"):
        return _respond(200, connector.order_state(params.get("token", "")))

    if (method, resource) == ("POST", "/shopify/pay/{token}/charge"):
        data = json_body(event)
        state = connector.start_charge(
            params.get("token", ""), str(data.get("method") or ""), data.get("phone")
        )
        return _respond(201, state)

    if (method, resource) == ("POST", "/shopify/engine-callback/{tenantId}"):
        outcome = connector.handle_engine_callback(
            params.get("tenantId", ""), event.get("headers") or {}, body
        )
        return _respond(200, {"outcome": outcome})

    return _error(404, "NOT_FOUND", "Ruta no encontrada.")


# ── Dependencias reales ───────────────────────────────────────────────────────
_store = None
_tenants = None


def connector_for(event: dict[str, Any]) -> ShopifyConnector:
    if _connector_factory is not None:  # pruebas
        return _connector_factory(public_url(event))
    global _store, _tenants
    import boto3

    from citas_cobros.adapters.dynamodb import DynamoTenantRepository

    from .store import ShopStore

    table = os.environ["TABLE_NAME"]
    if _store is None:
        ddb = boto3.client("dynamodb")
        _store = ShopStore(
            ddb,
            table,
            boto3.client("ssm"),
            env_name=os.environ["ENV_NAME"],
            tenant_secrets_template=os.environ["SECRETS_PATH_TEMPLATE"],
        )
        _tenants = DynamoTenantRepository(ddb, table)
    store = _store
    return ShopifyConnector(
        store,
        _tenants,
        Config(engine_url=os.environ["ENGINE_API_URL"], public_url=public_url(event)),
        # Las credenciales de la app se leen de SSM solo cuando una ruta las necesita.
        token_exchanger=lambda shop, tok: exchange_token(
            shop, tok, client_id=store.app_client_id(), client_secret=store.app_client_secret()
        ),
        admin_factory=lambda shop, tok: ShopifyAdmin(shop, tok),
        engine_factory=lambda tenant, secret: EngineClient(
            os.environ["ENGINE_API_URL"], tenant, secret
        ),
    )


def set_connector_factory(factory: Callable[[str], ShopifyConnector] | None) -> None:
    """Solo para pruebas."""
    global _connector_factory
    _connector_factory = factory
