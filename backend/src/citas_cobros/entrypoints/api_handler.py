"""Lambda de la API que usa el plugin de WordPress.

Rutas (API Gateway REST, integración proxy):
    POST /v1/charges                    crear cobro      (encabezado Idempotency-Key obligatorio)
    GET  /v1/charges/{chargeId}         consultar cobro  (lo vence si ya pasó su hora)
    POST /v1/charges/{chargeId}/cancel  cancelar cobro
    POST /v1/charges/{chargeId}/simulate simular pago (solo cobros en modo prueba)

En el cuerpo de POST /v1/charges, "mode": "test" crea un cobro de prueba (va firmado,
así que nadie puede cambiarlo en el camino).

Toda petición debe venir firmada por el sitio (ver site_auth.py).
"""

from __future__ import annotations

import logging
from typing import Any

from citas_cobros.adapters.ssm_secrets import SecretsNotConfigured
from citas_cobros.application.dto import CreateChargeCommand

from . import container, logs, site_auth
from .http import error, guarded, json_body, raw_body, respond

logs.configure()
logger = logging.getLogger("citas_cobros.api")

MAX_BODY_BYTES = 16 * 1024


def _authenticate(event: dict[str, Any], body: bytes) -> str:
    tenant_id = site_auth.header(event.get("headers"), "X-Citas-Tenant")
    if not tenant_id:
        raise site_auth.SiteAuthError("Falta el encabezado X-Citas-Tenant.")
    try:
        secret = container.get().secrets.tenant_secrets(tenant_id).site_signing_secret
    except SecretsNotConfigured as exc:
        raise site_auth.SiteAuthError("No autorizado.") from exc
    site_auth.verify(
        event.get("headers"),
        method=event.get("httpMethod", ""),
        path=event.get("path", ""),
        body=body,
        secret=secret,
    )
    return tenant_id


@guarded
def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    request_id = getattr(context, "aws_request_id", None)
    body = raw_body(event)
    if len(body) > MAX_BODY_BYTES:
        return error(413, "PAYLOAD_TOO_LARGE", "El cuerpo es demasiado grande.", request_id)

    tenant_id = _authenticate(event, body)
    route = (event.get("httpMethod"), event.get("resource"))
    charge_id = (event.get("pathParameters") or {}).get("chargeId", "")
    deps = container.get()

    if route == ("POST", "/v1/charges"):
        data = json_body(event)
        idem = site_auth.header(event.get("headers"), "Idempotency-Key")
        if not idem:
            raise ValueError("Falta el encabezado Idempotency-Key.")
        try:
            command = CreateChargeCommand(
                tenant_id=tenant_id,
                booking_ref=str(data["bookingRef"]),
                amount=str(data["amount"]),
                method=str(data["method"]).upper(),
                concept=str(data.get("concept") or "Anticipo de cita"),
                expires_in_seconds=int(data.get("expiresInSeconds", 900)),
                idempotency_key=idem,
                phone=data.get("phone"),
                success_url=data.get("successUrl"),
                back_url=data.get("backUrl"),
                livemode=_livemode(data.get("mode")),
            )
        except KeyError as exc:
            raise ValueError(f"Falta el campo {exc.args[0]}.") from exc
        view = deps.create_charge().execute(command)
        logger.info(
            "Cobro creado", extra={"tenant": tenant_id, "charge": view.id, "method": view.method}
        )
        return respond(201, view, request_id)

    if route == ("GET", "/v1/charges/{chargeId}"):
        return respond(200, deps.get_charge_status().execute(tenant_id, charge_id), request_id)

    if route == ("POST", "/v1/charges/{chargeId}/cancel"):
        reason = str(json_body(event).get("reason") or "Cancelado desde el sitio.")[:200]
        return respond(200, deps.cancel_charge().execute(tenant_id, charge_id, reason), request_id)

    if route == ("POST", "/v1/charges/{chargeId}/simulate"):
        amount = json_body(event).get("amount")
        view = deps.simulate_payment().execute(
            tenant_id, charge_id, str(amount) if amount is not None else None
        )
        logger.info("Pago simulado", extra={"tenant": tenant_id, "charge": charge_id})
        return respond(200, view, request_id)

    return error(404, "NOT_FOUND", "Ruta no encontrada.", request_id)


def _livemode(mode: Any) -> bool:
    if mode in (None, "", "live"):
        return True
    if mode == "test":
        return False
    raise ValueError('mode debe ser "live" o "test".')
