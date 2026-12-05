"""Form 16 (Part A and Part B). Values are as printed; nothing is computed here."""

from datetime import date
from typing import Literal

from pydantic import Field

from app.schemas.common import TAN, FinancialYear, Last4, Money, NonNegativeMoney, StrictModel


class Form16Quarter(StrictModel):
    """Part A: one quarter's summary."""

    quarter: Literal["Q1", "Q2", "Q3", "Q4"]
    amount_paid: NonNegativeMoney
    tax_deducted: NonNegativeMoney
    tax_deposited: NonNegativeMoney


class Form16Deduction(StrictModel):
    """Part B: a Chapter VI-A deduction."""

    section: str = Field(min_length=1)
    gross_amount: NonNegativeMoney | None = None
    deductible_amount: NonNegativeMoney


class Form16(StrictModel):
    financial_year: FinancialYear
    employer_name: str = Field(min_length=1)
    employer_tan: TAN
    employee_pan_last4: Last4 | None = None
    period_from: date | None = None
    period_to: date | None = None
    tax_regime: Literal["old", "new"] | None = None

    # Part A
    quarters: list[Form16Quarter] = Field(default_factory=list, max_length=4)
    total_tds: NonNegativeMoney

    # Part B
    gross_salary: NonNegativeMoney
    exempt_allowances: NonNegativeMoney = Field(default=0)
    standard_deduction: NonNegativeMoney = Field(default=0)
    professional_tax: NonNegativeMoney = Field(default=0)
    income_from_salary: Money
    other_income_reported: Money = Field(default=0, description="May be negative (losses)")
    gross_total_income: Money
    deductions: list[Form16Deduction] = Field(default_factory=list)
    total_taxable_income: NonNegativeMoney
    tax_payable: NonNegativeMoney
