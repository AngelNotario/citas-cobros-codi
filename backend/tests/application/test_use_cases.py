from datetime import timedelta
from decimal import Decimal

import pytest

from citas_cobros.application.dto import CreateChargeCommand
from citas_cobros.application.errors import (
    ChargeNotFound,
    InvalidWebhookSignature,
    NotInTestMode,
    PaymentNotConfirmed,
    PaymentProviderError,
    TenantDisabled,
    TenantNotFound,
)
from citas_cobros.application.ports import PaymentNotification, ProviderTransaction
from citas_cobros.domain import InvalidPhoneNumber, InvalidTransition, Money

from .conftest import NOW


def cmd(**overrides) -> CreateChargeCommand:
    params = {
        "tenant_id": "tn_1",
        "booking_ref": "bk_100",
        "amount": "150",
        "method": "QR",
        "concept": "Anticipo corte de cabello",
        "expires_in_seconds": 600,
        "idempotency_key": "idem-1",
    }
    params.update(overrides)
    return CreateChargeCommand(**params)


def notification(provider_id: str, **overrides) -> PaymentNotification:
    params = {
        "event_id": "evt_1",
        "event_type": "codi.qr.payment_received",
        "provider_charge_id": provider_id,
        "transaction_id": "tx_1",
        "amount": Money.of("150"),
        "paid_at": NOW + timedelta(minutes=2),
    }
    params.update(overrides)
    return PaymentNotification(**params)


# ── Crear cobro ─────────────────────────────────────────────────────────────


class TestCrearCobro:
    def test_qr_crea_cobro_pendiente_con_datos_de_pey(self, world):
        view = world.create_charge().execute(cmd())
        assert view.status == "PENDING"
        assert view.qr_string == "codi-qr-1"
        assert view.amount == "150.00"
        kind, api_key, req = world.provider.calls[0]
        assert (kind, api_key) == ("qr", "key-tn_1")
        assert req.metadata == {"tenantId": "tn_1", "chargeId": view.id, "bookingRef": "bk_100"}
        assert req.expires_in_seconds == 600
        stored = world.charges.get("tn_1", view.id)
        assert stored.provider_charge_id == "pey_qr_1"

    def test_push_usa_el_celular(self, world):
        world.create_charge().execute(cmd(method="PUSH", phone="916 123 4567"))
        kind, _, req = world.provider.calls[0]
        assert kind == "push"
        assert req.phone.digits == "9161234567"

    def test_push_con_celular_invalido_no_llama_a_pey(self, world):
        with pytest.raises(InvalidPhoneNumber):
            world.create_charge().execute(cmd(method="PUSH", phone="123"))
        assert world.provider.calls == []

    def test_link_requiere_urls_https(self, world):
        with pytest.raises(ValueError):
            world.create_charge().execute(
                cmd(method="LINK", success_url="http://x.mx", back_url="https://x.mx")
            )

    def test_link_devuelve_url_de_pago(self, world):
        view = world.create_charge().execute(
            cmd(method="LINK", success_url="https://x.mx/ok", back_url="https://x.mx/back")
        )
        assert view.payment_url == "https://pay.example/1"

    def test_concepto_se_recorta_a_40_caracteres(self, world):
        world.create_charge().execute(cmd(concept="x" * 60))
        assert len(world.provider.calls[0][2].concept) == 40

    def test_misma_llave_de_idempotencia_no_cobra_dos_veces(self, world):
        first = world.create_charge().execute(cmd())
        second = world.create_charge().execute(cmd())
        assert first.id == second.id
        assert len(world.provider.calls) == 1

    def test_metodo_desconocido(self, world):
        with pytest.raises(ValueError):
            world.create_charge().execute(cmd(method="EFECTIVO"))

    def test_negocio_inexistente(self, world):
        with pytest.raises(TenantNotFound):
            world.create_charge().execute(cmd(tenant_id="nadie"))

    def test_negocio_desactivado_no_puede_cobrar(self, world):
        with pytest.raises(TenantDisabled):
            world.create_charge().execute(cmd(tenant_id="tn_off"))

    def test_si_pey_falla_el_cobro_queda_cancelado(self, world):
        world.provider.fail_with = PaymentProviderError("pey caído", retryable=True)
        with pytest.raises(PaymentProviderError):
            world.create_charge().execute(cmd())
        [stored] = world.charges.all()
        assert stored.status.value == "CANCELED"
        assert "pey caído" in stored.cancel_reason
        assert world.publisher.published[-1][2] == ["charge.canceled"]

    def test_crear_no_avisa_al_sitio(self, world):
        world.create_charge().execute(cmd())
        assert world.publisher.published == []


# ── Aviso de pago (webhook) ─────────────────────────────────────────────────


class TestAvisoDePago:
    def _pending(self, world):
        view = world.create_charge().execute(cmd())
        return view, world.charges.get("tn_1", view.id).provider_charge_id

    def test_pago_valido_confirma_y_avisa(self, world):
        view, provider_id = self._pending(world)
        world.provider.next_notification = notification(provider_id)
        result = world.handle_webhook().execute("tn_1", {}, b"{}")
        assert result.outcome == "processed"
        assert world.charges.get("tn_1", view.id).status.value == "PAID"
        assert world.publisher.published == [("tn_1", view.id, ["charge.paid"])]

    def test_mismo_evento_dos_veces_se_procesa_una(self, world):
        _, provider_id = self._pending(world)
        world.provider.next_notification = notification(provider_id)
        world.handle_webhook().execute("tn_1", {}, b"{}")
        again = world.handle_webhook().execute("tn_1", {}, b"{}")
        assert again.outcome == "duplicate"
        assert len(world.publisher.published) == 1

    def test_evento_distinto_misma_transaccion_es_duplicado(self, world):
        _, provider_id = self._pending(world)
        world.provider.next_notification = notification(provider_id)
        world.handle_webhook().execute("tn_1", {}, b"{}")
        world.provider.next_notification = notification(provider_id, event_id="evt_2")
        result = world.handle_webhook().execute("tn_1", {}, b"{}")
        assert result.outcome == "duplicate"

    def test_firma_invalida_no_toca_nada(self, world):
        view, provider_id = self._pending(world)
        world.provider.valid_signature = False
        world.provider.next_notification = notification(provider_id)
        with pytest.raises(InvalidWebhookSignature):
            world.handle_webhook().execute("tn_1", {}, b"{}")
        assert world.charges.get("tn_1", view.id).status.value == "PENDING"
        assert world.events_log.seen == set()

    def test_evento_que_no_es_pago_se_ignora(self, world):
        self._pending(world)
        world.provider.next_notification = None
        assert world.handle_webhook().execute("tn_1", {}, b"{}").outcome == "ignored"

    def test_cobro_desconocido_libera_marca_para_reintento(self, world):
        world.provider.next_notification = notification("no_existe")
        with pytest.raises(ChargeNotFound):
            world.handle_webhook().execute("tn_1", {}, b"{}")
        assert world.events_log.seen == set()

    def test_link_pagado_confirma_aunque_la_transaccion_no_traiga_payable_id(self, world):
        view = world.create_charge().execute(
            cmd(
                method="LINK",
                idempotency_key="idem-link",
                success_url="https://x.mx/ok",
                back_url="https://x.mx/back",
            )
        )
        link_id = world.charges.get("tn_1", view.id).provider_charge_id
        world.provider.next_notification = notification(
            link_id, event_type="payment_link.status_updated"
        )
        world.provider.transaction_override = ProviderTransaction(
            id="tx_1",
            status="PAID",
            amount=Money.of("150"),
            payable_id=None,  # en un link pey no documenta payableId
            charge_ref=None,
            tracking_key="RASTREO_LINK",
            paid_at=NOW,
        )
        result = world.handle_webhook().execute("tn_1", {}, b"{}")
        assert result.outcome == "processed"
        assert world.charges.get("tn_1", view.id).status.value == "PAID"

    def test_qr_sin_payable_id_sigue_rechazandose(self, world):
        view, provider_id = self._pending(world)
        world.provider.next_notification = notification(provider_id)
        world.provider.transaction_override = ProviderTransaction(
            id="tx_1",
            status="PAID",
            amount=Money.of("150"),
            payable_id=None,
            charge_ref=None,
            tracking_key="R1",
            paid_at=NOW,
        )
        result = world.handle_webhook().execute("tn_1", {}, b"{}")
        assert result.outcome == "rejected"

    def test_monto_distinto_queda_en_revision(self, world):
        view, provider_id = self._pending(world)
        world.provider.next_notification = notification(provider_id, amount=Money.of("10"))
        world.handle_webhook().execute("tn_1", {}, b"{}")
        assert world.charges.get("tn_1", view.id).status.value == "NEEDS_REVIEW"
        assert world.publisher.published[-1][2] == ["charge.needs_review"]

    def test_negocio_desactivado_igual_registra_pagos(self, world):
        view = world.create_charge().execute(cmd())
        provider_id = world.charges.get("tn_1", view.id).provider_charge_id
        # se desactiva después de cobrar
        world.tenants.get("tn_1").status = world.tenants.get("tn_off").status
        world.provider.next_notification = notification(provider_id)
        assert world.handle_webhook().execute("tn_1", {}, b"{}").outcome == "processed"


# ── Consultar estado ────────────────────────────────────────────────────────


class TestConsultarEstado:
    def test_pendiente_dentro_de_tiempo(self, world):
        view = world.create_charge().execute(cmd())
        assert world.get_status().execute("tn_1", view.id).status == "PENDING"

    def test_vence_al_consultar_despues_de_su_hora(self, world):
        view = world.create_charge().execute(cmd())
        world.clock.current = NOW + timedelta(minutes=10)
        assert world.get_status().execute("tn_1", view.id).status == "EXPIRED"
        assert world.charges.get("tn_1", view.id).status.value == "EXPIRED"
        assert world.publisher.published == [("tn_1", view.id, ["charge.expired"])]

    def test_cobro_inexistente(self, world):
        with pytest.raises(ChargeNotFound):
            world.get_status().execute("tn_1", "nada")

    def test_pagado_no_se_vence(self, world):
        view = world.create_charge().execute(cmd())
        provider_id = world.charges.get("tn_1", view.id).provider_charge_id
        world.provider.next_notification = notification(provider_id)
        world.handle_webhook().execute("tn_1", {}, b"{}")
        world.clock.current = NOW + timedelta(hours=2)
        assert world.get_status().execute("tn_1", view.id).status == "PAID"


# ── Cancelar ────────────────────────────────────────────────────────────────


class TestCancelar:
    def test_cancela_pendiente_y_avisa(self, world):
        view = world.create_charge().execute(cmd())
        result = world.cancel().execute("tn_1", view.id, "Cliente abandonó")
        assert result.status == "CANCELED"
        assert world.publisher.published[-1][2] == ["charge.canceled"]

    def test_no_cancela_pagado(self, world):
        view = world.create_charge().execute(cmd())
        provider_id = world.charges.get("tn_1", view.id).provider_charge_id
        world.provider.next_notification = notification(provider_id)
        world.handle_webhook().execute("tn_1", {}, b"{}")
        with pytest.raises(InvalidTransition):
            world.cancel().execute("tn_1", view.id, "x")


def test_montos_son_decimal_exacto(world):
    view = world.create_charge().execute(cmd(amount="0.01"))
    assert Decimal(view.amount) == Decimal("0.01")


# ── Confirmación con pey ────────────────────────────────────────────────────


class TestConfirmacionConPey:
    def _pending(self, world):
        view = world.create_charge().execute(cmd())
        return view, world.charges.get("tn_1", view.id).provider_charge_id

    def _tx(self, provider_id, **overrides):
        params = {
            "id": "tx_1",
            "status": "PAID",
            "amount": Money.of("150"),
            "payable_id": provider_id,
            "charge_ref": None,
            "tracking_key": "R1",
            "paid_at": NOW,
        }
        params.update(overrides)
        return ProviderTransaction(**params)

    def test_consulta_la_transaccion_con_la_llave_del_negocio(self, world):
        _, provider_id = self._pending(world)
        world.provider.next_notification = notification(provider_id)
        world.handle_webhook().execute("tn_1", {}, b"{}")
        assert world.provider.fetch_calls == [("key-tn_1", "tx_1")]

    def test_usa_el_importe_que_reporta_pey_no_el_del_aviso(self, world):
        view, provider_id = self._pending(world)
        world.provider.next_notification = notification(provider_id, amount=Money.of("150"))
        world.provider.transaction_override = self._tx(provider_id, amount=Money.of("1"))
        world.handle_webhook().execute("tn_1", {}, b"{}")
        stored = world.charges.get("tn_1", view.id)
        assert stored.status.value == "NEEDS_REVIEW"
        assert stored.paid_amount == Money.of("1")

    def test_pey_no_la_tiene_todavia_pide_reintento(self, world):
        _, provider_id = self._pending(world)
        world.provider.next_notification = notification(provider_id)
        world.provider.transaction_missing = True
        with pytest.raises(PaymentNotConfirmed):
            world.handle_webhook().execute("tn_1", {}, b"{}")
        assert world.events_log.seen == set()  # se podrá reintentar

    def test_transaccion_no_pagada_pide_reintento(self, world):
        _, provider_id = self._pending(world)
        world.provider.next_notification = notification(provider_id)
        world.provider.transaction_override = self._tx(provider_id, status="PROCESSING")
        with pytest.raises(PaymentNotConfirmed):
            world.handle_webhook().execute("tn_1", {}, b"{}")

    def test_transaccion_de_otro_cobro_se_rechaza(self, world):
        view, provider_id = self._pending(world)
        world.provider.next_notification = notification(provider_id)
        world.provider.transaction_override = self._tx("OTRO_QR")
        result = world.handle_webhook().execute("tn_1", {}, b"{}")
        assert result.outcome == "rejected"
        assert world.charges.get("tn_1", view.id).status.value == "PENDING"
        assert world.publisher.published == []

    def test_metadata_de_otro_cobro_se_rechaza(self, world):
        view, provider_id = self._pending(world)
        world.provider.next_notification = notification(provider_id)
        world.provider.transaction_override = self._tx(provider_id, charge_ref="ch_ajeno")
        assert world.handle_webhook().execute("tn_1", {}, b"{}").outcome == "rejected"

    def test_guarda_clave_de_rastreo(self, world):
        view, provider_id = self._pending(world)
        world.provider.next_notification = notification(provider_id)
        world.handle_webhook().execute("tn_1", {}, b"{}")
        assert world.charges.get("tn_1", view.id).tracking_key == "RASTREO123"


# ── Modo prueba ─────────────────────────────────────────────────────────────


class TestModoPrueba:
    def test_crea_cobro_de_prueba_sin_tocar_pey(self, world):
        view = world.create_charge().execute(cmd(livemode=False))
        assert view.livemode is False
        assert "PRUEBA" in view.qr_string
        assert world.provider.calls == []

    def test_simular_pago_confirma_y_avisa(self, world):
        view = world.create_charge().execute(cmd(livemode=False))
        paid = world.simulate().execute("tn_1", view.id)
        assert paid.status == "PAID"
        assert paid.tracking_key.startswith("PRUEBA")
        assert world.publisher.published[-1][2] == ["charge.paid"]

    def test_simular_monto_distinto(self, world):
        view = world.create_charge().execute(cmd(livemode=False))
        assert world.simulate().execute("tn_1", view.id, amount="10").status == "NEEDS_REVIEW"

    def test_simular_pago_doble(self, world):
        view = world.create_charge().execute(cmd(livemode=False))
        world.simulate().execute("tn_1", view.id)
        doble = world.simulate().execute("tn_1", view.id)
        assert doble.status == "NEEDS_REVIEW"
        assert doble.total_received == "300.00"
        assert len(doble.extra_payments) == 1

    def test_nunca_simula_un_cobro_real(self, world):
        view = world.create_charge().execute(cmd())
        with pytest.raises(NotInTestMode):
            world.simulate().execute("tn_1", view.id)
