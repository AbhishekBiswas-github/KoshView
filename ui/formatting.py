"""Indian-style number formatting."""

from decimal import ROUND_HALF_UP, Decimal

DASH = "—"


def _group(digits: str) -> str:
    """12345678 -> 1,23,45,678."""
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while head:
        head, group = head[:-2], head[-2:]
        groups.insert(0, group)
    return ",".join([*groups, tail])


def inr(value: Decimal | None, places: int = 0) -> str:
    if value is None:
        return DASH
    rounded = value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    whole, _, fraction = format(abs(rounded), "f").partition(".")
    text = _group(whole) + (f".{fraction}" if fraction else "")
    return f"{'-' if rounded < 0 else ''}₹{text}"


def percent(rate: Decimal | None) -> str:
    """A fraction such as 0.1234 as "12.34%"."""
    return DASH if rate is None else f"{rate * 100:,.2f}%"


def units(value: Decimal) -> str:
    text = f"{value.quantize(Decimal('0.00000001')):,f}"
    return text.rstrip("0").rstrip(".")
