"""Objetos de valor: datos que se validan una vez al crearse y ya no cambian."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from .errors import InvalidAmount, InvalidPhoneNumber

# Límite de la API de pey para push (POST /codi/pn): amount > 0 y <= 1,000,000
MAX_AMOUNT = Decimal("1000000")
_CENTS = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class Money:
    """Monto en pesos mexicanos con exactamente dos decimales."""

    amount: Decimal

    @classmethod
    def of(cls, value: str | int | Decimal) -> Money:
        # float se rechaza a propósito: 0.1 + 0.2 no es exacto y esto es dinero.
        if isinstance(value, float):
            raise InvalidAmount("Usa str, int o Decimal para montos, nunca float.")
        try:
            raw = Decimal(str(value))
        except InvalidOperation as exc:
            raise InvalidAmount(f"Monto no numérico: {value!r}") from exc
        if not raw.is_finite():
            raise InvalidAmount("El monto debe ser un número finito.")
        if raw != raw.quantize(_CENTS):
            raise InvalidAmount("El monto no puede tener más de dos decimales.")
        amount = raw.quantize(_CENTS, rounding=ROUND_HALF_UP)
        if amount <= 0:
            raise InvalidAmount("El monto debe ser mayor a cero.")
        if amount > MAX_AMOUNT:
            raise InvalidAmount(f"El monto no puede exceder {MAX_AMOUNT} MXN.")
        return cls(amount)

    def __str__(self) -> str:
        return f"{self.amount:.2f}"


_PHONE_RE = re.compile(r"^\d{10}$")


@dataclass(frozen=True, slots=True)
class PhoneNumber:
    """Celular mexicano de 10 dígitos, formato que exige CoDi/pey."""

    digits: str

    @classmethod
    def of(cls, value: str) -> PhoneNumber:
        cleaned = re.sub(r"[\s\-()]", "", value or "")
        if cleaned.startswith("+52"):
            cleaned = cleaned[3:]
        if not _PHONE_RE.fullmatch(cleaned):
            raise InvalidPhoneNumber("El celular debe tener exactamente 10 dígitos.")
        return cls(cleaned)

    def masked(self) -> str:
        """Versión segura para logs: ******1234."""
        return "*" * 6 + self.digits[-4:]
