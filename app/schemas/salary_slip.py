"""Monthly salary slip."""

from datetime import date
from decimal import Decimal

from pydantic import Field, field_validator

from app.schemas.common import Last4, Money, NonNegativeMoney, StrictModel


class SalaryLine(StrictModel):
    """An earning or deduction without a dedicated field. May be negative (reversals)."""

    label: str = Field(min_length=1)
    amount: Money


class SalarySlip(StrictModel):
    employer_name: str = Field(min_length=1)
    month: date = Field(description="First day of the salary month")
    pan_last4: Last4 | None = None
    bank_account_last4: Last4 | None = None

    basic: NonNegativeMoney
    hra: NonNegativeMoney = Field(default=Decimal("0"))
    conveyance_allowance: NonNegativeMoney = Field(default=Decimal("0"))
    special_allowance: NonNegativeMoney = Field(default=Decimal("0"))
    other_earnings: list[SalaryLine] = Field(default_factory=list)
    gross: NonNegativeMoney

    pf: NonNegativeMoney = Field(default=Decimal("0"))
    prof_tax: NonNegativeMoney = Field(default=Decimal("0"))
    tds: NonNegativeMoney = Field(default=Decimal("0"))
    other_deductions: list[SalaryLine] = Field(default_factory=list)
    total_deductions: NonNegativeMoney

    net_pay: Money

    @field_validator("month")
    @classmethod
    def _first_of_month(cls, value: date) -> date:
        if value.day != 1:
            raise ValueError("month must be the first day of the month")
        return value
