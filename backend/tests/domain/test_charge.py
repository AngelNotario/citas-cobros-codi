from datetime import UTC, datetime, timedelta

import pytest

from citas_cobros.domain import (
    Charge,
    ChargeMethod,
    ChargeStatus,
    InvalidExpiration,
    InvalidTransition,
    Money,
    PhoneNumber,
)

NOW = datetime(2026, 12, 10, 16, 0, tzinfo=UTC)


def make_charge(**overrides) -> Charge:
    params = {
        "charge_id": "ch_1",
        "tenant_id": "tn_1",
        "booking_ref": "bk_1",
        "amount": Money.of("150"),
        "method": ChargeMethod.QR,
        "now": NOW,
        "expires_in": timedelta(minutes=10),
    }
    params.update(overrides)
    return Charge.create(**params)


class TestCreacion:
    def test_nace_pendiente_con_expiracion(self):
        charge = make_charge()
        assert charge.status is ChargeStatus.PENDING
        assert charge.expires_at == NOW + timedelta(minutes=10)
        assert charge.pull_events() == ["charge.created"]

    def test_expiracion_menor_a_6_minutos_falla(self):
        with pytest.raises(InvalidExpiration):
            make_charge(expires_in=timedelta(seconds=359))

    def test_expiracion_de_6_minutos_exactos_es_valida(self):
        assert make_charge(expires_in=timedelta(seconds=360)).status is ChargeStatus.PENDING

    def test_expiracion_mayor_a_24_horas_falla(self):
        with pytest.raises(InvalidExpiration):
            make_charge(expires_in=timedelta(hours=25))

    def test_push_requiere_celular(self):
        with pytest.raises(ValueError):
            make_charge(method=ChargeMethod.PUSH)

    def test_push_con_celular(self):
        charge = make_charge(method=ChargeMethod.PUSH, phone=PhoneNumber.of("9161234567"))
        assert charge.phone.digits == "9161234567"

    def test_fecha_sin_zona_horaria_falla(self):
        with pytest.raises(ValueError):
            make_charge(now=datetime(2026, 12, 10, 16, 0))


class TestPago:
    def test_pago_correcto_marca_pagado(self):
        charge = make_charge()
        charge.pull_events()
        changed = charge.register_payment(
            transaction_id="tx_1", amount=Money.of("150"), paid_at=NOW + timedelta(minutes=2)
        )
        assert changed is True
        assert charge.status is ChargeStatus.PAID
        assert charge.provider_transaction_id == "tx_1"
        assert charge.pull_events() == ["charge.paid"]

    def test_webhook_repetido_no_cambia_nada(self):
        charge = make_charge()
        charge.register_payment(transaction_id="tx_1", amount=Money.of("150"), paid_at=NOW)
        version = charge.version
        changed = charge.register_payment(
            transaction_id="tx_1", amount=Money.of("150"), paid_at=NOW
        )
        assert changed is False
        assert charge.status is ChargeStatus.PAID
        assert charge.version == version

    def test_segundo_pago_distinto_pide_revision(self):
        charge = make_charge()
        charge.register_payment(transaction_id="tx_1", amount=Money.of("150"), paid_at=NOW)
        charge.register_payment(transaction_id="tx_2", amount=Money.of("150"), paid_at=NOW)
        assert charge.status is ChargeStatus.NEEDS_REVIEW
        assert "tx_2" in charge.review_reason

    def test_monto_distinto_pide_revision(self):
        charge = make_charge()
        charge.register_payment(transaction_id="tx_1", amount=Money.of("100"), paid_at=NOW)
        assert charge.status is ChargeStatus.NEEDS_REVIEW
        assert "150.00" in charge.review_reason and "100.00" in charge.review_reason

    def test_pago_despues_de_vencer_pide_revision(self):
        charge = make_charge()
        charge.expire(NOW + timedelta(minutes=10))
        charge.register_payment(
            transaction_id="tx_1", amount=Money.of("150"), paid_at=NOW + timedelta(minutes=11)
        )
        assert charge.status is ChargeStatus.NEEDS_REVIEW
        assert "vencido" in charge.review_reason

    def test_pago_despues_de_cancelar_pide_revision(self):
        charge = make_charge()
        charge.cancel()
        charge.register_payment(transaction_id="tx_1", amount=Money.of("150"), paid_at=NOW)
        assert charge.status is ChargeStatus.NEEDS_REVIEW
        assert "cancelado" in charge.review_reason


class TestExpiracionYCancelacion:
    def test_no_expira_antes_de_tiempo(self):
        charge = make_charge()
        with pytest.raises(InvalidTransition):
            charge.expire(NOW + timedelta(minutes=9, seconds=59))

    def test_expira_a_su_hora(self):
        charge = make_charge()
        charge.expire(NOW + timedelta(minutes=10))
        assert charge.status is ChargeStatus.EXPIRED

    def test_no_se_expira_un_cobro_pagado(self):
        charge = make_charge()
        charge.register_payment(transaction_id="tx_1", amount=Money.of("150"), paid_at=NOW)
        with pytest.raises(InvalidTransition):
            charge.expire(NOW + timedelta(hours=1))

    def test_no_se_cancela_un_cobro_pagado(self):
        charge = make_charge()
        charge.register_payment(transaction_id="tx_1", amount=Money.of("150"), paid_at=NOW)
        with pytest.raises(InvalidTransition):
            charge.cancel()


class TestIdDelProveedor:
    def test_guarda_datos_de_pey(self):
        charge = make_charge()
        charge.pull_events()
        charge.attach_provider_result("idc_123", qr_string="codi://...")
        assert charge.provider_charge_id == "idc_123"
        assert charge.qr_string == "codi://..."
        assert charge.pull_events() == ["charge.message_sent"]

    def test_no_permite_reemplazar_id(self):
        charge = make_charge()
        charge.attach_provider_result("idc_123")
        with pytest.raises(InvalidTransition):
            charge.attach_provider_result("idc_999")

    def test_cancelar_guarda_motivo(self):
        charge = make_charge()
        charge.cancel("Falló pey")
        assert charge.cancel_reason == "Falló pey"


class TestPagosExtra:
    def test_segundo_pago_queda_registrado_aparte(self):
        charge = make_charge()
        charge.register_payment(transaction_id="tx_1", amount=Money.of("150"), paid_at=NOW)
        charge.register_payment(
            transaction_id="tx_2", amount=Money.of("150"), paid_at=NOW, tracking_key="R2"
        )
        assert charge.status is ChargeStatus.NEEDS_REVIEW
        assert [p.transaction_id for p in charge.extra_payments] == ["tx_2"]
        assert charge.extra_payments[0].tracking_key == "R2"
        assert charge.total_received() == Money.of("300")
        assert "300.00" in charge.review_reason

    def test_pago_extra_repetido_no_se_duplica(self):
        charge = make_charge()
        charge.register_payment(transaction_id="tx_1", amount=Money.of("150"), paid_at=NOW)
        charge.register_payment(transaction_id="tx_2", amount=Money.of("150"), paid_at=NOW)
        assert (
            charge.register_payment(transaction_id="tx_2", amount=Money.of("150"), paid_at=NOW)
            is False
        )
        assert len(charge.extra_payments) == 1

    def test_tercer_pago_tambien_se_registra(self):
        charge = make_charge()
        for tx in ("tx_1", "tx_2", "tx_3"):
            charge.register_payment(transaction_id=tx, amount=Money.of("150"), paid_at=NOW)
        assert len(charge.extra_payments) == 2
        assert charge.total_received() == Money.of("450")

    def test_guarda_clave_de_rastreo(self):
        charge = make_charge()
        charge.register_payment(
            transaction_id="tx_1",
            amount=Money.of("150"),
            paid_at=NOW,
            tracking_key="2026120940014CODI1",
        )
        assert charge.tracking_key == "2026120940014CODI1"

    def test_modo_prueba(self):
        assert make_charge(livemode=False).livemode is False
        assert make_charge().livemode is True
