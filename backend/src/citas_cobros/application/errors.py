"""Errores de la capa de aplicación (casos de uso)."""


class ApplicationError(Exception):
    """Base de errores de casos de uso."""


class TenantNotFound(ApplicationError):
    pass


class TenantDisabled(ApplicationError):
    pass


class ChargeNotFound(ApplicationError):
    pass


class InvalidWebhookSignature(ApplicationError):
    """La firma del aviso no es válida: se rechaza sin procesar nada."""


class PaymentProviderError(ApplicationError):
    """El proveedor de pagos (pey) falló o rechazó la solicitud."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class ConcurrencyConflict(ApplicationError):
    """Otro proceso modificó el mismo registro al mismo tiempo."""


class PaymentNotConfirmed(ApplicationError):
    """El proveedor todavía no confirma el pago al consultarlo: hay que reintentar."""


class PaymentMismatch(ApplicationError):
    """El aviso no corresponde con lo que reporta el proveedor: no se aplica."""


class NotInTestMode(ApplicationError):
    """Se intentó simular un pago sobre un cobro real."""
