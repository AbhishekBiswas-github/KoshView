"""Shared types for extraction schemas."""

from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints


class StrictModel(BaseModel):
    """Rejects unknown fields and keeps input values (possible PII) out of error messages."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True)


def _check_financial_year(value: str) -> str:
    start, end = value.split("-")
    if (int(start) + 1) % 100 != int(end):
        raise ValueError("financial year must span consecutive years, e.g. 2025-26")
    return value


FinancialYear = Annotated[
    str,
    StringConstraints(pattern=r"^\d{4}-\d{2}$"),
    AfterValidator(_check_financial_year),
]

# Amounts in INR unless a field says otherwise.
Money = Annotated[Decimal, Field(max_digits=18, decimal_places=2)]
NonNegativeMoney = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2)]

# Units and per-unit prices; crypto needs up to 18 decimal places.
Quantity = Annotated[Decimal, Field(gt=0, max_digits=38, decimal_places=18)]
UnitPrice = Annotated[Decimal, Field(ge=0, max_digits=38, decimal_places=18)]

# Identifiers are stored masked: only the last four characters are accepted.
Last4 = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9]{4}$")]

ISIN = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}[A-Z0-9]{9}\d$")]
TAN = Annotated[str, StringConstraints(pattern=r"^[A-Z]{4}\d{5}[A-Z]$")]
