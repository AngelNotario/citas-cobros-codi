"""Entidad Cobro (Charge) y sus reglas de estado.

Ciclo de vida:

    PENDING ──pago correcto──────────► PAID
       │
       ├──vence sin pago────────────► EXPIRED ──pago tardío──► NEEDS_REVIEW
       │
       └──cancelado─────────────────► CANCELED ─pago tardío──► NEEDS_REVIEW

NEEDS_REVIEW existe porque CoDi mueve dinero real: si el pago llega cuando la
cita ya se liberó, el dinero ya está en la cuenta del negocio y alguien debe
decidir (reagendar o devolver). La API de pey no ofrece reembolsos, así que el
sistema nunca debe "ignorar" un pago.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from .errors import InvalidExpiration, InvalidTransition
from .values import Money, PhoneNumber

# Mínimo de pey para QR con expiración y para push: 360 segundos.
MIN_EXPIRATION = timedelta(seconds=360)
MAX_EXPIRATION = timedelta(hours=24)


@dataclass(frozen=True, slots=True)
class ExtraPayment:
    """Dinero que llegó de más (segundo pago, o pago tras vencer) y el negocio debe conciliar."""

    transaction_id: str
    amount: Money
    paid_at: datetime
    tracking_key: str | None = None


class ChargeMethod(StrEnum):
    QR = "QR"
    PUSH = "PUSH"
    LINK = "LINK"


class ChargeStatus(StrEnum):
    PENDING = "PENDING"
    PAID = "PAID"
    EXPIRED = "EXPIRED"
    CANCELED = "CANCELED"
    NEEDS_REVIEW = "NEEDS_REVIEW"


TERMINAL_STATUSES = frozenset({ChargeStatus.PAID, ChargeStatus.NEEDS_REVIEW})


def _require_aware(moment: datetime, name: str) -> None:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError(f"{name} debe incluir zona horaria (usa UTC).")


@dataclass(slots=True)
class Charge:
    id: str
    tenant_id: str
    booking_ref: str
    amount: Money
    method: ChargeMethod
    created_at: datetime
    expires_at: datetime
    status: ChargeStatus = ChargeStatus.PENDING
    phone: PhoneNumber | None = None
    idempotency_key: str | None = None
    provider_charge_id: str | None = None
    qr_string: str | None = None
    payment_url: str | None = None
    provider_transaction_id: str | None = None
    paid_amount: Money | None = None
    paid_at: datetime | None = None
    tracking_key: str | None = None  # clave de rastreo SPEI/CoDi del pago principal
    review_reason: str | None = None
    cancel_reason: str | None = None
    livemode: bool = True  # False = modo prueba: nunca toca dinero real
    extra_payments: list[ExtraPayment] = field(default_factory=list)
    version: int = 0
    _events: list[str] = field(default_factory=list, repr=False)

    # ── Creación ────────────────────────────────────────────────────────────
    @classmethod
    def create(
        cls,
        *,
        charge_id: str,
        tenant_id: str,
        booking_ref: str,
        amount: Money,
        method: ChargeMethod,
        now: datetime,
        expires_in: timedelta,
        phone: PhoneNumber | None = None,
        idempotency_key: str | None = None,
        livemode: bool = True,
    ) -> Charge:
        _require_aware(now, "now")
        if not tenant_id or not booking_ref or not charge_id:
            raise ValueError("charge_id, tenant_id y booking_ref son obligatorios.")
        if expires_in < MIN_EXPIRATION:
            raise InvalidExpiration("La expiración mínima que acepta CoDi es de 6 minutos.")
        if expires_in > MAX_EXPIRATION:
            raise InvalidExpiration("La expiración máxima permitida es de 24 horas.")
        if method is ChargeMethod.PUSH and phone is None:
            raise ValueError("Un cobro por push necesita el celular del cliente.")
        charge = cls(
            id=charge_id,
            tenant_id=tenant_id,
            booking_ref=booking_ref,
            amount=amount,
            method=method,
            created_at=now,
            expires_at=now + expires_in,
            phone=phone,
            idempotency_key=idempotency_key,
            livemode=livemode,
        )
        charge._events.append("charge.created")
        return charge

    # ── Reglas ──────────────────────────────────────────────────────────────
    def attach_provider_result(
        self,
        provider_charge_id: str,
        *,
        qr_string: str | None = None,
        payment_url: str | None = None,
    ) -> None:
        """Guarda lo que devolvió el proveedor al crear el mensaje de cobro."""
        if self.status is not ChargeStatus.PENDING:
            raise InvalidTransition("Solo un cobro pendiente puede recibir datos del proveedor.")
        if not provider_charge_id:
            raise ValueError("provider_charge_id es obligatorio.")
        if self.provider_charge_id and self.provider_charge_id != provider_charge_id:
            raise InvalidTransition("El cobro ya tiene otro id del proveedor.")
        self.provider_charge_id = provider_charge_id
        self.qr_string = qr_string
        self.payment_url = payment_url
        self._touch("charge.message_sent")

    def is_expired_at(self, now: datetime) -> bool:
        _require_aware(now, "now")
        return now >= self.expires_at

    def register_payment(
        self,
        *,
        transaction_id: str,
        amount: Money,
        paid_at: datetime,
        tracking_key: str | None = None,
    ) -> bool:
        """Aplica un pago confirmado por el proveedor.

        Devuelve True si cambió el cobro y False si el pago ya estaba registrado
        (idempotencia: el mismo aviso puede llegar más de una vez).
        """
        _require_aware(paid_at, "paid_at")
        if not transaction_id:
            raise ValueError("transaction_id es obligatorio.")
        if self._knows_transaction(transaction_id):
            return False

        if self.status in TERMINAL_STATUSES:
            # Dinero adicional sobre un cobro ya pagado: se registra aparte para conciliar.
            self.extra_payments.append(ExtraPayment(transaction_id, amount, paid_at, tracking_key))
            self.status = ChargeStatus.NEEDS_REVIEW
            self.review_reason = (
                f"Llegó un pago adicional de {amount} MXN (transacción {transaction_id}). "
                f"Total recibido: {self.total_received()} MXN."
            )
            self._touch("charge.needs_review")
            return True

        self.provider_transaction_id = transaction_id
        self.paid_amount = amount
        self.paid_at = paid_at
        self.tracking_key = tracking_key

        if self.status in (ChargeStatus.EXPIRED, ChargeStatus.CANCELED):
            previous = self._previous_label()
            self.status = ChargeStatus.NEEDS_REVIEW
            self.review_reason = f"Pago de {amount} MXN recibido con el cobro {previous}."
            self._touch("charge.needs_review")
            return True

        if amount != self.amount:
            self.status = ChargeStatus.NEEDS_REVIEW
            self.review_reason = f"Se esperaban {self.amount} MXN y llegaron {amount} MXN."
            self._touch("charge.needs_review")
            return True

        self.status = ChargeStatus.PAID
        self._touch("charge.paid")
        return True

    def total_received(self) -> Money | None:
        amounts = [p.amount.amount for p in self.extra_payments]
        if self.paid_amount is not None:
            amounts.append(self.paid_amount.amount)
        return Money.of(sum(amounts)) if amounts else None

    def _knows_transaction(self, transaction_id: str) -> bool:
        return self.provider_transaction_id == transaction_id or any(
            p.transaction_id == transaction_id for p in self.extra_payments
        )

    def expire(self, now: datetime) -> None:
        if self.status is not ChargeStatus.PENDING:
            raise InvalidTransition(f"No se puede expirar un cobro en estado {self.status}.")
        if not self.is_expired_at(now):
            raise InvalidTransition("El cobro todavía no llega a su hora de expiración.")
        self.status = ChargeStatus.EXPIRED
        self._touch("charge.expired")

    def cancel(self, reason: str = "Cancelado por el negocio.") -> None:
        if self.status is not ChargeStatus.PENDING:
            raise InvalidTransition(f"No se puede cancelar un cobro en estado {self.status}.")
        self.status = ChargeStatus.CANCELED
        self.cancel_reason = reason
        self._touch("charge.canceled")

    # ── Eventos de dominio ──────────────────────────────────────────────────
    def pull_events(self) -> list[str]:
        """Entrega y limpia los eventos generados (para notificar al sitio)."""
        events, self._events = self._events, []
        return events

    # ── Internos ────────────────────────────────────────────────────────────
    def _touch(self, event: str) -> None:
        self.version += 1
        self._events.append(event)

    def _previous_label(self) -> str:
        return {
            ChargeStatus.EXPIRED: "vencido",
            ChargeStatus.CANCELED: "cancelado",
        }.get(self.status, str(self.status))


def utcnow() -> datetime:
    return datetime.now(UTC)
