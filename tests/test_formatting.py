from decimal import Decimal

from ui.formatting import inr, percent, units


def test_indian_grouping() -> None:
    assert inr(Decimal("12345678.5"), 2) == "₹1,23,45,678.50"
    assert inr(Decimal("-1000")) == "-₹1,000"
    assert inr(Decimal("999.6")) == "₹1,000"
    assert inr(None) == "—"


def test_percent_and_units() -> None:
    assert percent(Decimal("0.123456")) == "12.35%"
    assert units(Decimal("100.000000000000000000")) == "100"
    assert units(Decimal("0.499")) == "0.499"
