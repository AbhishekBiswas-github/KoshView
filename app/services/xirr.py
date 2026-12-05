"""XIRR: the annual rate at which dated cash flows net to zero (as in Excel)."""

import datetime as dt
from collections.abc import Sequence
from decimal import Decimal, localcontext

_TOLERANCE = Decimal("1e-10")
_LOWEST = Decimal("-0.999999")
_HIGHEST = Decimal("1000000")


def xirr(flows: Sequence[tuple[dt.date, Decimal]]) -> Decimal | None:
    """Money paid in is negative, money received (or current value) positive.

    Returns the rate as a fraction (0.12 is 12%), or None if there is no rate: the
    flows need both signs and more than one date.
    """
    if not any(amount < 0 for _, amount in flows) or not any(amount > 0 for _, amount in flows):
        return None
    start = min(date for date, _ in flows)
    if all(date == start for date, _ in flows):
        return None

    with localcontext(prec=24):
        timed = [(Decimal((date - start).days) / 365, amount) for date, amount in flows]

        def npv(rate: Decimal) -> Decimal:
            return sum((amount / (1 + rate) ** years for years, amount in timed), Decimal(0))

        # Bisection: slower than Newton's method but it cannot diverge.
        low, high = _LOWEST, Decimal(1)
        low_value = npv(low)
        while npv(high) * low_value > 0:
            high *= 10
            if high > _HIGHEST:
                return None
        while high - low > _TOLERANCE * max(Decimal(1), abs(low)):
            middle = (low + high) / 2
            value = npv(middle)
            if value == 0:
                low = high = middle
            elif value * low_value > 0:
                low, low_value = middle, value
            else:
                high = middle
        return ((low + high) / 2).quantize(Decimal("1e-9"))
