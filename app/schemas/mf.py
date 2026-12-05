"""Mutual fund transaction, as listed in a CAS."""

from datetime import date
from enum import StrEnum

from pydantic import Field

from app.schemas.common import ISIN, Last4, NonNegativeMoney, Quantity, StrictModel, UnitPrice


class MFTransactionType(StrEnum):
    PURCHASE = "purchase"
    SIP = "sip"
    REDEMPTION = "redemption"
    SWITCH_IN = "switch_in"
    SWITCH_OUT = "switch_out"
    DIVIDEND_PAYOUT = "dividend_payout"
    DIVIDEND_REINVEST = "dividend_reinvest"


class MFTransaction(StrictModel):
    scheme_name: str = Field(min_length=1)
    amc: str | None = None
    isin: ISIN | None = None
    folio_last4: Last4 | None = None
    txn_type: MFTransactionType
    txn_date: date
    units: Quantity | None = Field(default=None, description="Absent for dividend payouts")
    nav: UnitPrice | None = None
    amount: NonNegativeMoney
    stamp_duty: NonNegativeMoney = Field(default=0)
    stt: NonNegativeMoney = Field(default=0)
