"""Errores del dominio. No dependen de HTTP ni de AWS."""


class DomainError(Exception):
    """Base de todos los errores de reglas de negocio."""


class InvalidAmount(DomainError):
    pass


class InvalidPhoneNumber(DomainError):
    pass


class InvalidExpiration(DomainError):
    pass


class InvalidTransition(DomainError):
    """Se intentó un cambio de estado que las reglas no permiten."""
