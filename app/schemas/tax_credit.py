"""A single entry from AIS or Form 26AS."""

from datetime import date
from typing import Literal

from pydantic import Field

from app.schemas.common import TAN, FinancialYear, Money, StrictModel


class TaxCreditEntry(StrictModel):
    source: Literal["AIS", "26AS"]
    financial_year: FinancialYear
    entry_type: Literal["tds", "tcs", "advance_tax", "self_assessment_tax", "sft", "other"]
    section: str | None = Field(default=None, description="e.g. 192, 194A")
    information_category: str | None = Field(default=None, description="e.g. salary, dividend")
    deductor_name: str | None = None
    deductor_tan: TAN | None = None
    transaction_date: date | None = None
    # Signed: statements include reversals.
    amount_paid: Money
    tax_deducted: Money = Field(default=0)
    tax_deposited: Money | None = None
