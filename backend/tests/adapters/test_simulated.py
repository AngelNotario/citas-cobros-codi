"""Proveedor simulado (modo prueba): debe dar la misma forma de respuesta que pey."""

from citas_cobros.adapters.simulated import SimulatedPaymentProvider
from citas_cobros.application.ports import ProviderChargeRequest
from citas_cobros.domain import Money


def _request() -> ProviderChargeRequest:
    return ProviderChargeRequest(
        amount=Money.of("150"),
        concept="Pedido 15",
        expires_in_seconds=600,
        metadata={"chargeId": "ch_1"},
        success_url="https://tienda.mx/gracias",
        back_url="https://tienda.mx/carrito",
    )


def test_link_de_prueba_devuelve_url_de_pago_https():
    result = SimulatedPaymentProvider().create_link("", _request())
    assert result.payment_url is not None
    assert result.payment_url.startswith("https://")
    assert result.provider_charge_id in result.payment_url


def test_link_de_prueba_usa_un_dominio_que_no_existe():
    # Ningún link de prueba debe apuntar a un sitio real de pey o de un banco.
    result = SimulatedPaymentProvider().create_link("", _request())
    assert result.payment_url.startswith("https://prueba.invalid/")
