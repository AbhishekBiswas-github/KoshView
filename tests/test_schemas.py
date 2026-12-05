"""Guard rails shared by the schemas. All values are synthetic."""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas import TaxCreditEntry

VALID = {
    "source": "26AS",
    "financial_year": "2025-26",
    "entry_type": "tds",
    "amount_paid": "1000.10",
}


def test_money_is_decimal() -> None:
    assert TaxCreditEntry(**VALID).amount_paid == Decimal("1000.10")


@pytest.mark.parametrize(
    "override",
    [{"financial_year": "2025-27"}, {"amount_paid": "1.001"}, {"pan": "ABCDE1234F"}],
)
def test_invalid_input_is_rejected(override: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        TaxCreditEntry(**VALID | override)


def test_errors_do_not_echo_input() -> None:
    with pytest.raises(ValidationError) as excinfo:
        TaxCreditEntry(**VALID | {"pan": "ABCDE1234F"})

    assert "ABCDE1234F" not in str(excinfo.value)
