from decimal import Decimal

import pytest

from citas_cobros.domain import InvalidAmount, InvalidPhoneNumber, Money, PhoneNumber


class TestMoney:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [("150", "150.00"), ("0.01", "0.01"), (300, "300.00"), (Decimal("99.9"), "99.90")],
    )
    def test_acepta_montos_validos(self, value, expected):
        assert str(Money.of(value)) == expected

    @pytest.mark.parametrize("value", ["0", "-5", "1000000.01", "abc", "NaN", "Infinity"])
    def test_rechaza_montos_invalidos(self, value):
        with pytest.raises(InvalidAmount):
            Money.of(value)

    def test_rechaza_mas_de_dos_decimales(self):
        with pytest.raises(InvalidAmount):
            Money.of("10.005")

    def test_rechaza_float(self):
        with pytest.raises(InvalidAmount):
            Money.of(10.5)

    def test_limite_maximo_de_pey(self):
        assert str(Money.of("1000000")) == "1000000.00"

    def test_igualdad_por_valor(self):
        assert Money.of("10") == Money.of("10.00")


class TestPhoneNumber:
    @pytest.mark.parametrize(
        "value", ["9161234567", "916 123 4567", "(916) 123-4567", "+52 916 123 4567"]
    )
    def test_normaliza_formatos_comunes(self, value):
        assert PhoneNumber.of(value).digits == "9161234567"

    @pytest.mark.parametrize("value", ["", "12345", "91612345678", "91612345ab"])
    def test_rechaza_invalidos(self, value):
        with pytest.raises(InvalidPhoneNumber):
            PhoneNumber.of(value)

    def test_enmascara_para_logs(self):
        assert PhoneNumber.of("9161234567").masked() == "******4567"
