"""Negocio (tenant) que usa el motor de cobros desde su sitio WordPress.

Los secretos del negocio (llave de API de pey, secreto de webhooks, secreto
para firmar avisos al sitio) NO viven aquí: se obtienen por el puerto
SecretStore para que nunca terminen en logs ni en respuestas.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import urlparse


class TenantStatus(StrEnum):
    ACTIVE = "ACTIVE"
    DISABLED = "DISABLED"


@dataclass(slots=True)
class Tenant:
    id: str
    name: str
    callback_url: str
    status: TenantStatus = TenantStatus.ACTIVE
    bank_account_id: str | None = None  # cuenta CLABE registrada en pey (opcional)

    def __post_init__(self) -> None:
        if not self.id or not self.name:
            raise ValueError("El negocio necesita id y nombre.")
        parsed = urlparse(self.callback_url)
        local = parsed.hostname in {"localhost", "127.0.0.1"}
        if parsed.scheme != "https" and not local:
            raise ValueError("La URL de aviso del sitio debe usar HTTPS.")

    @property
    def is_active(self) -> bool:
        return self.status is TenantStatus.ACTIVE
