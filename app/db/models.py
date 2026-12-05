"""SQLAlchemy models for the tables in section 5 of docs/plan.md.

Monetary columns are in INR. `holdings` and `prices` are derived or external data,
so they have no source document.
"""

import datetime as dt
from decimal import Decimal, localcontext
from enum import StrEnum

from sqlalchemy import (
    JSON,
    DateTime,
    Enum,
    ForeignKey,
    MetaData,
    Numeric,
    String,
    TypeDecorator,
    UniqueConstraint,
    func,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeEngine

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class ExactDecimal(TypeDecorator):
    """NUMERIC on Postgres. Text on SQLite, whose NUMERIC type would store floats.

    Add up and compare these values in Python, not in SQL, while on SQLite.
    """

    impl = Numeric
    cache_ok = True

    def __init__(self, precision: int, scale: int) -> None:
        super().__init__(precision, scale)
        self.precision = precision
        self.scale = scale

    def load_dialect_impl(self, dialect: Dialect) -> TypeEngine:
        if dialect.name == "sqlite":
            return dialect.type_descriptor(String(64))
        return dialect.type_descriptor(Numeric(self.precision, self.scale))

    def process_bind_param(self, value: Decimal | None, dialect: Dialect) -> Decimal | str | None:
        if value is None:
            return None
        if not isinstance(value, Decimal):
            raise TypeError("use Decimal for money, units and prices")
        if dialect.name != "sqlite":
            return value
        with localcontext(prec=self.precision):
            return format(value.quantize(Decimal(1).scaleb(-self.scale)), "f")

    def process_result_value(self, value: Decimal | str | None, dialect: Dialect) -> Decimal | None:
        return None if value is None else Decimal(value)


MONEY = ExactDecimal(18, 2)
QUANTITY = ExactDecimal(38, 18)
FY = String(7)  # e.g. "2025-26"


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class DocumentStatus(StrEnum):
    UPLOADED = "uploaded"
    PROCESSING = "processing"
    NEEDS_REVIEW = "needs_review"
    PROCESSED = "processed"
    FAILED = "failed"


class IncomeHead(StrEnum):
    SALARY = "salary"
    OTHER_SOURCES = "other_sources"
    CAPITAL_GAINS = "capital_gains"


class AssetClass(StrEnum):
    STOCK = "stock"
    MUTUAL_FUND = "mutual_fund"
    CRYPTO = "crypto"


class Term(StrEnum):
    SHORT = "ST"
    LONG = "LT"


class IssueStatus(StrEnum):
    OPEN = "open"
    APPROVED = "approved"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


def _enum(enum_cls: type[StrEnum], name: str) -> Enum:
    """Store the enum value as text, guarded by a CHECK constraint."""
    return Enum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=32,
        values_callable=lambda cls: [member.value for member in cls],
    )


def _doc_fk(*, nullable: bool = False) -> Mapped[int]:
    return mapped_column(ForeignKey("documents.id"), nullable=nullable, index=True)


class User(Base):
    """The local login. Not a ledger table, so it has no source document."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class LoginSession(Base):
    """A browser that stays logged in. Only a hash of its token is stored."""

    __tablename__ = "login_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)  # SHA-256 hex
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Document(Base):
    """An uploaded file. Only its hash is kept, not the file or its name."""

    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    file_hash: Mapped[str] = mapped_column(String(64), unique=True)  # SHA-256 hex
    doc_type: Mapped[str | None] = mapped_column(String(32))  # unknown until classified
    fy: Mapped[str | None] = mapped_column(FY)
    status: Mapped[DocumentStatus] = mapped_column(
        _enum(DocumentStatus, "status"), default=DocumentStatus.UPLOADED
    )
    uploaded_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    message: Mapped[str | None] = mapped_column(String(500))  # why review is needed; no PII


class IncomeEvent(Base):
    __tablename__ = "income_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    doc_id: Mapped[int] = _doc_fk()
    fy: Mapped[str] = mapped_column(FY, index=True)
    head: Mapped[IncomeHead] = mapped_column(_enum(IncomeHead, "head"))
    sub_type: Mapped[str | None] = mapped_column(String(64))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    tds: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    date: Mapped[dt.date]


class SalaryComponent(Base):
    __tablename__ = "salary_components"

    id: Mapped[int] = mapped_column(primary_key=True)
    doc_id: Mapped[int] = _doc_fk()
    month: Mapped[dt.date]  # first day of the month
    basic: Mapped[Decimal] = mapped_column(MONEY)
    hra: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    special_allowance: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    pf: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    prof_tax: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    tds: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    net_pay: Mapped[Decimal] = mapped_column(MONEY)
    employer: Mapped[str | None] = mapped_column(String(128))
    conveyance_allowance: Mapped[Decimal] = mapped_column(
        MONEY, default=Decimal("0"), server_default="0"
    )
    other_earnings: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), server_default="0")
    other_deductions: Mapped[Decimal] = mapped_column(
        MONEY, default=Decimal("0"), server_default="0"
    )
    gross: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), server_default="0")
    total_deductions: Mapped[Decimal] = mapped_column(
        MONEY, default=Decimal("0"), server_default="0"
    )
    # The itemised "other" lines: [{"kind", "label", "amount"}], amounts as text.
    other_lines: Mapped[list | None] = mapped_column(JSON)


class HoldingStatement(Base):
    """A holdings statement: what was owned on one date, with its printed totals."""

    __tablename__ = "holding_statements"

    id: Mapped[int] = mapped_column(primary_key=True)
    doc_id: Mapped[int] = _doc_fk()
    asset_class: Mapped[AssetClass] = mapped_column(_enum(AssetClass, "asset_class"))
    as_of: Mapped[dt.date]
    invested: Mapped[Decimal] = mapped_column(MONEY)
    value: Mapped[Decimal] = mapped_column(MONEY)
    reported_xirr: Mapped[Decimal | None] = mapped_column(QUANTITY)  # a fraction


class ReportedHolding(Base):
    __tablename__ = "reported_holdings"

    id: Mapped[int] = mapped_column(primary_key=True)
    doc_id: Mapped[int] = _doc_fk()
    statement_id: Mapped[int] = mapped_column(ForeignKey("holding_statements.id"), index=True)
    symbol_or_isin: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(255))
    category: Mapped[str] = mapped_column(String(32))
    sub_category: Mapped[str | None] = mapped_column(String(64))
    amc: Mapped[str | None] = mapped_column(String(128))
    platform: Mapped[str | None] = mapped_column(String(64))
    folio_last4: Mapped[str | None] = mapped_column(String(4))
    units: Mapped[Decimal] = mapped_column(QUANTITY)
    avg_cost: Mapped[Decimal] = mapped_column(QUANTITY)
    invested: Mapped[Decimal] = mapped_column(MONEY)
    price: Mapped[Decimal] = mapped_column(QUANTITY)
    value: Mapped[Decimal] = mapped_column(MONEY)
    reported_xirr: Mapped[Decimal | None] = mapped_column(QUANTITY)


class Transaction(Base):
    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(primary_key=True)
    doc_id: Mapped[int] = _doc_fk()
    asset_class: Mapped[AssetClass] = mapped_column(_enum(AssetClass, "asset_class"))
    symbol_or_isin: Mapped[str] = mapped_column(String(64), index=True)
    txn_type: Mapped[str] = mapped_column(String(32))
    units: Mapped[Decimal | None] = mapped_column(QUANTITY)
    price: Mapped[Decimal | None] = mapped_column(QUANTITY)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    fees: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    date: Mapped[dt.date]
    tds: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), server_default="0")
    account_last4: Mapped[str | None] = mapped_column(String(4))  # folio or account, masked
    # Identifies the same trade appearing in overlapping statements. Not unique:
    # one statement can hold two identical trades.
    dedupe_key: Mapped[str | None] = mapped_column(String(64), index=True)


class Instrument(Base):
    """Display and pricing details for a symbol. Not a ledger table."""

    __tablename__ = "instruments"
    __table_args__ = (UniqueConstraint("asset_class", "symbol_or_isin"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    asset_class: Mapped[AssetClass] = mapped_column(_enum(AssetClass, "asset_class"))
    symbol_or_isin: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(255))
    quote_symbol: Mapped[str | None] = mapped_column(String(32))  # what the price feed calls it
    category: Mapped[str] = mapped_column(String(32))  # allocation bucket


class Holding(Base):
    __tablename__ = "holdings"
    __table_args__ = (UniqueConstraint("asset_class", "symbol_or_isin", "as_of"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    asset_class: Mapped[AssetClass] = mapped_column(_enum(AssetClass, "asset_class"))
    symbol_or_isin: Mapped[str] = mapped_column(String(64))
    units: Mapped[Decimal] = mapped_column(QUANTITY)
    avg_cost: Mapped[Decimal] = mapped_column(QUANTITY)
    current_price: Mapped[Decimal | None] = mapped_column(QUANTITY)
    as_of: Mapped[dt.date]


class CapitalGain(Base):
    """One matched (sell, buy lot) pair. Traceable through both transactions."""

    __tablename__ = "capital_gains"

    id: Mapped[int] = mapped_column(primary_key=True)
    txn_sell_id: Mapped[int] = mapped_column(ForeignKey("transactions.id"), index=True)
    lot_buy_id: Mapped[int] = mapped_column(ForeignKey("transactions.id"), index=True)
    units: Mapped[Decimal] = mapped_column(QUANTITY)  # a sale can consume part of a lot
    holding_days: Mapped[int]
    term: Mapped[Term] = mapped_column(_enum(Term, "term"))
    gain: Mapped[Decimal] = mapped_column(MONEY)
    fy: Mapped[str] = mapped_column(FY, index=True)


class Deduction(Base):
    __tablename__ = "deductions"

    id: Mapped[int] = mapped_column(primary_key=True)
    fy: Mapped[str] = mapped_column(FY, index=True)
    section: Mapped[str] = mapped_column(String(32))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    source_doc_id: Mapped[int] = _doc_fk()


class ReconciliationIssue(Base):
    __tablename__ = "reconciliation_issues"

    id: Mapped[int] = mapped_column(primary_key=True)
    doc_id: Mapped[int | None] = _doc_fk(nullable=True)  # some checks span documents
    fy: Mapped[str] = mapped_column(FY, index=True)
    check_name: Mapped[str] = mapped_column(String(64))
    expected: Mapped[Decimal | None] = mapped_column(MONEY)
    actual: Mapped[Decimal | None] = mapped_column(MONEY)
    diff: Mapped[Decimal | None] = mapped_column(MONEY)
    status: Mapped[IssueStatus] = mapped_column(
        _enum(IssueStatus, "status"), default=IssueStatus.OPEN
    )
    resolved_by: Mapped[str | None] = mapped_column(String(64))


class Price(Base):
    __tablename__ = "prices"
    __table_args__ = (UniqueConstraint("symbol_or_isin", "date", "source"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol_or_isin: Mapped[str] = mapped_column(String(64))
    date: Mapped[dt.date]
    price: Mapped[Decimal] = mapped_column(QUANTITY)
    source: Mapped[str] = mapped_column(String(32))
