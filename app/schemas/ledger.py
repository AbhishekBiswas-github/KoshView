"""What extractors hand to the ledger."""

import datetime as dt
from decimal import Decimal
from enum import StrEnum

from pydantic import Field

from app.db.models import AssetClass
from app.schemas.common import Last4, NonNegativeMoney, StrictModel, UnitPrice
from app.schemas.salary_slip import SalarySlip


class DocType(StrEnum):
    MF_CAS = "mf_cas"
    STOCK_TRADEBOOK = "stock_tradebook"
    CRYPTO_TRADES = "crypto_trades"
    MF_HOLDINGS = "mf_holdings"
    STOCK_HOLDINGS = "stock_holdings"
    SALARY_SLIP = "salary_slip"
    MF_TRANSACTIONS = "mf_transactions"


PDF_TYPES = {DocType.MF_CAS, DocType.SALARY_SLIP}


class TxnType(StrEnum):
    BUY = "buy"
    SELL = "sell"
    PURCHASE = "purchase"
    SIP = "sip"
    REDEMPTION = "redemption"
    SWITCH_IN = "switch_in"
    SWITCH_OUT = "switch_out"
    DIVIDEND_PAYOUT = "dividend_payout"
    DIVIDEND_REINVEST = "dividend_reinvest"


class LedgerEntry(StrictModel):
    """One transaction. Amounts are INR."""

    asset_class: AssetClass
    symbol_or_isin: str = Field(min_length=1, max_length=64)
    txn_type: TxnType
    date: dt.date
    units: Decimal | None = Field(default=None, gt=0, max_digits=38, decimal_places=18)
    price: UnitPrice | None = None
    amount: NonNegativeMoney = Field(description="Trade value before charges")
    fees: NonNegativeMoney = Decimal("0")
    tds: NonNegativeMoney = Decimal("0")
    account_last4: Last4 | None = None
    trade_ref: str | None = Field(default=None, description="Used only to detect duplicates")


class InstrumentInfo(StrictModel):
    asset_class: AssetClass
    symbol_or_isin: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=255)
    quote_symbol: str | None = None
    category: str


class StatementPrice(StrictModel):
    """A valuation printed on the statement itself."""

    symbol_or_isin: str
    date: dt.date
    price: UnitPrice


class OpeningBalance(StrictModel):
    """Units a statement says were already held when its period began."""

    symbol_or_isin: str
    account_last4: Last4 | None
    before: dt.date
    units: Decimal


class StatementHolding(StrictModel):
    """One row of a holdings statement, as printed."""

    asset_class: AssetClass
    symbol_or_isin: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=255)
    category: str
    sub_category: str | None = None
    amc: str | None = None
    platform: str | None = None
    folio_last4: Last4 | None = None
    units: Decimal = Field(gt=0)
    avg_cost: UnitPrice
    invested: NonNegativeMoney
    price: UnitPrice
    value: NonNegativeMoney
    reported_xirr: Decimal | None = None  # a fraction, as the statement computed it


class HoldingStatementData(StrictModel):
    asset_class: AssetClass
    as_of: dt.date
    invested: NonNegativeMoney
    value: NonNegativeMoney
    reported_xirr: Decimal | None = None
    holdings: list[StatementHolding]


class Extraction(StrictModel):
    statement: HoldingStatementData | None = None
    salary: SalarySlip | None = None
    entries: list[LedgerEntry] = Field(default_factory=list)
    instruments: list[InstrumentInfo] = Field(default_factory=list)
    prices: list[StatementPrice] = Field(default_factory=list)
    opening_balances: list[OpeningBalance] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ExtractionError(Exception):
    """The document cannot be added to the ledger. The message is shown to the user.

    Never put names, account numbers or cell values from the document in it.
    """


class UnreadableDocument(ExtractionError):
    """The file could not be opened at all (wrong password, corrupt, wrong kind)."""
