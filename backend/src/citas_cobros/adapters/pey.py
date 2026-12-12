"""Adaptador de pey: implementa el puerto PaymentProvider.

Referencia: https://docs.pey.mx (OpenAPI en https://docs.pey.mx/openapi.json).
- POST /codi/qr            → 201 {id (IDC de Banxico), qrString, qrImage}
- POST /codi/pn            → 200 {transactionId, codiId}
- POST /payment-link/create → 200 {id, url}
- Errores: {"error": {"message", "type", "requestId"}}; 429 = CALL_LIMIT_REACHED.

Webhooks documentados (verificados el 8 dic 2026):
- codi.qr.payment_received      → se relaciona por codiQrId
- codi.pn.payment_received      → se relaciona por transactionId
- payment_link.status_updated   → se relaciona por paymentLinkId (solo status PAID es pago completo)

Solo librería estándar (urllib). Nunca se escribe la llave de API en logs ni en errores.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from citas_cobros.application.errors import InvalidWebhookSignature, PaymentProviderError
from citas_cobros.application.ports import (
    PaymentNotification,
    ProviderChargeRequest,
    ProviderChargeResult,
    ProviderTransaction,
)
from citas_cobros.domain import Money

from . import standard_webhooks

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://api.pey.mx"
USER_AGENT = "citas-cobros/0.1 (+hackaton-mexico-2026)"


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status: int
    body: bytes


# Transporte inyectable: en producción usa urllib; en pruebas, una función falsa.
Transport = Callable[[str, str, Mapping[str, str], bytes | None, float], HttpResponse]


def urllib_transport(
    method: str, url: str, headers: Mapping[str, str], body: bytes | None, timeout: float
) -> HttpResponse:
    request = urllib.request.Request(url, data=body, method=method, headers=dict(headers))  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            return HttpResponse(status=response.status, body=response.read())
    except urllib.error.HTTPError as exc:
        return HttpResponse(status=exc.code, body=exc.read() or b"")


class PeyPaymentProvider:
    def __init__(
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        transport: Transport = urllib_transport,
        timeout_seconds: float = 10.0,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if not base_url.startswith("https://"):
            raise ValueError("La URL de pey debe usar HTTPS.")
        self._base_url = base_url.rstrip("/")
        self._transport = transport
        self._timeout = timeout_seconds
        self._clock = clock

    # ── Crear cobros ────────────────────────────────────────────────────────
    def create_qr(self, api_key: str, req: ProviderChargeRequest) -> ProviderChargeResult:
        payload: dict[str, Any] = {
            "amount": float(req.amount.amount),
            "concept": req.concept,
            "expiration": req.expires_in_seconds,
            "metadata": dict(req.metadata),
        }
        if req.bank_account_id:
            payload["bankAccountId"] = req.bank_account_id
        data = self._post(api_key, "/codi/qr", payload)
        return ProviderChargeResult(
            provider_charge_id=_required(data, "id"), qr_string=_required(data, "qrString")
        )

    def create_push(self, api_key: str, req: ProviderChargeRequest) -> ProviderChargeResult:
        if req.phone is None:
            raise ValueError("El cobro por push necesita celular.")
        payload: dict[str, Any] = {
            "amount": float(req.amount.amount),
            "phoneNumber": req.phone.digits,
            "concept": req.concept,
            "expiration": req.expires_in_seconds,
            "metadata": dict(req.metadata),
        }
        if req.bank_account_id:
            payload["bankAccountId"] = req.bank_account_id
        data = self._post(api_key, "/codi/pn", payload)
        # El webhook codi.pn.payment_received trae este mismo transactionId.
        return ProviderChargeResult(provider_charge_id=_required(data, "transactionId"))

    def create_link(self, api_key: str, req: ProviderChargeRequest) -> ProviderChargeResult:
        if not req.success_url or not req.back_url:
            raise ValueError("El link de pago necesita success_url y back_url.")
        payload: dict[str, Any] = {
            "amount": float(req.amount.amount),
            "successUrl": req.success_url,
            "backUrl": req.back_url,
            "clientReferenceId": req.metadata.get("chargeId", ""),
            "metadata": dict(req.metadata),
        }
        data = self._post(api_key, "/payment-link/create", payload)
        return ProviderChargeResult(
            provider_charge_id=_required(data, "id"), payment_url=_required(data, "url")
        )

    # ── Consulta de transacciones (confirmación directa) ───────────────────
    def fetch_transaction(self, api_key: str, transaction_id: str) -> ProviderTransaction | None:
        """GET /transaction/{id}. Devuelve None si pey responde 404."""
        if not transaction_id or "/" in transaction_id:
            raise ValueError("Id de transacción inválido.")
        data = self._get(api_key, f"/transaction/{transaction_id}")
        if data is None:
            return None
        metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        external = metadata.get("externalMetadata")
        external = external if isinstance(external, dict) else {}
        base = (data.get("amountBreakdown") or {}).get("base", data.get("amount"))
        return ProviderTransaction(
            id=str(data.get("id") or ""),
            status=str(data.get("status") or ""),
            amount=Money.of(_as_decimal(base)),
            payable_id=str(data["payableId"]) if data.get("payableId") else None,
            charge_ref=str(external["chargeId"]) if external.get("chargeId") else None,
            tracking_key=str(metadata["trackingKey"]) if metadata.get("trackingKey") else None,
            paid_at=_from_unix(data["datePaid"]) if data.get("datePaid") else None,
        )

    # ── Webhooks ────────────────────────────────────────────────────────────
    def parse_webhook(
        self, headers: Mapping[str, str], raw_body: bytes, webhook_secret: str
    ) -> PaymentNotification | None:
        message = standard_webhooks.verify(headers, raw_body, webhook_secret, now=self._clock())
        try:
            # parse_float=Decimal: los montos nunca pasan por float.
            event = json.loads(message.body, parse_float=Decimal)
        except json.JSONDecodeError as exc:
            raise InvalidWebhookSignature("El cuerpo del aviso no es JSON válido.") from exc

        event_type = event.get("type")
        if event_type == "codi.qr.payment_received":
            return self._notification(message.webhook_id, event, event.get("codiQrId"))
        if event_type == "codi.pn.payment_received":
            return self._notification(message.webhook_id, event, event.get("transactionId"))
        if event_type == "payment_link.status_updated":
            return self._link_notification(message.webhook_id, event)

        logger.info("Evento de pey ignorado", extra={"event_type": event_type})
        return None

    # ── Internos ────────────────────────────────────────────────────────────
    def _notification(
        self, event_id: str, event: Mapping[str, Any], provider_id: Any
    ) -> PaymentNotification:
        return PaymentNotification(
            event_id=event_id,
            event_type=str(event["type"]),
            provider_charge_id=_as_text(provider_id, "id del cobro"),
            transaction_id=_as_text(event.get("transactionId"), "transactionId"),
            amount=Money.of(_as_decimal(event.get("amount"))),
            paid_at=_from_unix(event.get("datePaid")),
            tracking_key=_tracking_key(event),
        )

    def _link_notification(
        self, event_id: str, event: Mapping[str, Any]
    ) -> PaymentNotification | None:
        if event.get("status") != "PAID":
            return None  # PROCESSING o PARTIAL todavía no son pago completo
        transactions = event.get("transactions") or []
        if not transactions:
            raise InvalidWebhookSignature("Aviso de link pagado sin transacciones.")
        # Se compara contra el monto base (sin propina) porque eso es lo que se cobró.
        total = sum(
            (
                _as_decimal((t.get("amountBreakdown") or {}).get("base", t.get("amount")))
                for t in transactions
            ),
            Decimal("0"),
        )
        last = max(transactions, key=lambda t: t.get("datePaid") or 0)
        return PaymentNotification(
            event_id=event_id,
            event_type="payment_link.status_updated",
            provider_charge_id=_as_text(event.get("paymentLinkId"), "paymentLinkId"),
            transaction_id=_as_text(last.get("transactionId"), "transactionId"),
            amount=Money.of(total),
            paid_at=_from_unix(last.get("datePaid")),
        )

    def _get(self, api_key: str, path: str) -> dict[str, Any] | None:
        response = self._send("GET", api_key, path, None)
        if response.status == 404:
            return None
        return self._parse(response, path)

    def _post(self, api_key: str, path: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload, separators=(",", ":")).encode()
        return self._parse(self._send("POST", api_key, path, body), path)

    def _send(self, method: str, api_key: str, path: str, body: bytes | None) -> HttpResponse:
        if not api_key:
            raise PaymentProviderError("No hay llave de API de pey configurada para el negocio.")
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            return self._transport(method, self._base_url + path, headers, body, self._timeout)
        except TimeoutError as exc:
            raise PaymentProviderError("pey no respondió a tiempo.", retryable=True) from exc
        except OSError as exc:
            raise PaymentProviderError("No se pudo conectar con pey.", retryable=True) from exc

    def _parse(self, response: HttpResponse, path: str) -> dict[str, Any]:
        data = _json_or_empty(response.body)
        if 200 <= response.status < 300:
            return data

        error = data.get("error") if isinstance(data.get("error"), dict) else {}
        message = error.get("message") or f"HTTP {response.status}"
        error_type = error.get("type") or "UNKNOWN"
        request_id = error.get("requestId")
        logger.warning(
            "pey rechazó la solicitud",
            extra={
                "path": path,
                "status": response.status,
                "type": error_type,
                "request_id": request_id,
            },
        )
        raise PaymentProviderError(
            f"{message} (tipo {error_type}, código {response.status}, requestId {request_id})",
            retryable=response.status >= 500,
        )


def _tracking_key(event: Mapping[str, Any]) -> str | None:
    metadata = event.get("metadata")
    if isinstance(metadata, dict) and metadata.get("trackingKey"):
        return str(metadata["trackingKey"])
    return None


def _json_or_empty(body: bytes) -> dict[str, Any]:
    if not body:
        return {}
    try:
        data = json.loads(body, parse_float=Decimal)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _required(data: Mapping[str, Any], key: str) -> str:
    value = data.get(key)
    if not value:
        raise PaymentProviderError(f"Respuesta de pey sin el campo {key}.", retryable=False)
    return str(value)


def _as_text(value: Any, name: str) -> str:
    if value in (None, ""):
        raise InvalidWebhookSignature(f"El aviso no trae {name}.")
    return str(value)


def _as_decimal(value: Any) -> Decimal:
    if value is None or isinstance(value, bool):
        raise InvalidWebhookSignature("El aviso no trae un monto válido.")
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _from_unix(value: Any) -> datetime:
    try:
        return datetime.fromtimestamp(int(value), tz=UTC)
    except (TypeError, ValueError, OverflowError) as exc:
        raise InvalidWebhookSignature("El aviso no trae una fecha de pago válida.") from exc
