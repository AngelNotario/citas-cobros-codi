"""Datos de entrada y salida de los casos de uso (sin tipos de dominio expuestos)."""

from __future__ import annotations

from dataclasses import dataclass

from citas_cobros.domain import Charge


@dataclass(frozen=True, slots=True)
class CreateChargeCommand:
    tenant_id: str
    booking_ref: str
    amount: str
    method: str  # "QR" | "PUSH" | "LINK"
    concept: str
    expires_in_seconds: int
    idempotency_key: str
    phone: str | None = None
    success_url: str | None = None
    back_url: str | None = None
    livemode: bool = True


@dataclass(frozen=True, slots=True)
class ChargeView:
    id: str
    booking_ref: str
    status: str
    method: str
    amount: str
    expires_at: str
    qr_string: str | None
    payment_url: str | None
    paid_at: str | None
    review_reason: str | None
    livemode: bool
    tracking_key: str | None
    total_received: str | None
    extra_payments: list[dict]

    @classmethod
    def from_charge(cls, charge: Charge) -> ChargeView:
        return cls(
            id=charge.id,
            booking_ref=charge.booking_ref,
            status=str(charge.status),
            method=str(charge.method),
            amount=str(charge.amount),
            expires_at=charge.expires_at.isoformat(),
            qr_string=charge.qr_string,
            payment_url=charge.payment_url,
            paid_at=charge.paid_at.isoformat() if charge.paid_at else None,
            review_reason=charge.review_reason,
            livemode=charge.livemode,
            tracking_key=charge.tracking_key,
            total_received=str(charge.total_received()) if charge.total_received() else None,
            extra_payments=[
                {
                    "transactionId": p.transaction_id,
                    "amount": str(p.amount),
                    "paidAt": p.paid_at.isoformat(),
                    "trackingKey": p.tracking_key,
                }
                for p in charge.extra_payments
            ],
        )


@dataclass(frozen=True, slots=True)
class WebhookResult:
    """Qué pasó con un aviso de pago (sirve para logs y para responder 200)."""

    outcome: str  # processed | duplicate | ignored | rejected
    charge_id: str | None = None
