"""Writing an extraction into the ledger without counting anything twice."""

import datetime as dt
import hashlib
from collections import Counter
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import (
    AssetClass,
    HoldingStatement,
    Instrument,
    Price,
    ReportedHolding,
    SalaryComponent,
    Transaction,
)
from app.schemas.ledger import Extraction, ExtractionError, HoldingStatementData, LedgerEntry
from app.schemas.salary_slip import SalarySlip
from app.services.holdings import ADDS_UNITS, REMOVES_UNITS, UNIT_TOLERANCE, snapshot_holdings


def financial_year(date: dt.date) -> str:
    start = date.year if date.month >= 4 else date.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def _number(value: Decimal | None) -> str:
    return "" if value is None else format(value.normalize(), "f")


def dedupe_key(entry: LedgerEntry) -> str:
    parts = (
        entry.asset_class.value,
        entry.symbol_or_isin,
        entry.txn_type.value,
        entry.date.isoformat(),
        _number(entry.units),
        _number(entry.amount),
        entry.account_last4 or "",
        entry.trade_ref or "",
    )
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def _check_opening_balances(session: Session, extraction: Extraction) -> None:
    """Units held before the statement began must already be in the ledger."""
    for opening in extraction.opening_balances:
        rows = session.scalars(
            select(Transaction).where(
                Transaction.asset_class == AssetClass.MUTUAL_FUND,
                Transaction.symbol_or_isin == opening.symbol_or_isin,
                Transaction.date < opening.before,
            )
        )
        held = Decimal(0)
        for row in rows:
            if row.account_last4 != opening.account_last4 or row.units is None:
                continue
            if row.txn_type in ADDS_UNITS:
                held += row.units
            elif row.txn_type in REMOVES_UNITS:
                held -= row.units
        if abs(held - opening.units) > UNIT_TOLERANCE:
            raise ExtractionError(
                "This statement starts after your first investment, so the cost of some units "
                "is unknown. Request a detailed CAS from the date of your first investment."
            )


def _existing_counts(session: Session, keys: list[str]) -> Counter[str]:
    """How many ledger rows already carry each key."""
    unique = sorted(set(keys))
    counts: Counter[str] = Counter()
    for first in range(0, len(unique), 500):
        query = select(Transaction.dedupe_key).where(
            Transaction.dedupe_key.in_(unique[first : first + 500])
        )
        counts.update(session.scalars(query).all())
    return counts


def save(session: Session, doc_id: int, extraction: Extraction) -> tuple[int, int]:
    """Add what was extracted. Returns (added, skipped or replaced). The caller commits.

    Raises ExtractionError before writing anything.
    """
    if extraction.statement:
        return _save_statement(session, doc_id, extraction.statement)
    if extraction.salary:
        return _save_salary(session, doc_id, extraction.salary)
    _check_opening_balances(session, extraction)

    keys = [dedupe_key(entry) for entry in extraction.entries]
    existing = _existing_counts(session, keys)
    added = skipped = 0
    for entry, key in zip(extraction.entries, keys, strict=True):
        if existing[key] > 0:
            existing[key] -= 1
            skipped += 1
            continue
        session.add(
            Transaction(
                doc_id=doc_id,
                asset_class=entry.asset_class,
                symbol_or_isin=entry.symbol_or_isin,
                txn_type=entry.txn_type.value,
                units=entry.units,
                price=entry.price,
                amount=entry.amount,
                fees=entry.fees,
                tds=entry.tds,
                date=entry.date,
                account_last4=entry.account_last4,
                dedupe_key=key,
            )
        )
        added += 1

    _save_reference_data(session, extraction)
    snapshot_holdings(session, dt.date.today())
    return added, skipped


def _save_statement(session: Session, doc_id: int, data: HoldingStatementData) -> tuple[int, int]:
    """A newer upload for the same date and asset class replaces the earlier one."""
    earlier = session.scalars(
        select(HoldingStatement).where(
            HoldingStatement.asset_class == data.asset_class, HoldingStatement.as_of == data.as_of
        )
    ).all()
    for old in earlier:
        session.execute(delete(ReportedHolding).where(ReportedHolding.statement_id == old.id))
        session.delete(old)

    statement = HoldingStatement(
        doc_id=doc_id, **data.model_dump(exclude={"holdings"}, mode="python")
    )
    session.add(statement)
    session.flush()
    for row in data.holdings:
        session.add(
            ReportedHolding(
                doc_id=doc_id,
                statement_id=statement.id,
                **row.model_dump(exclude={"asset_class"}),
            )
        )
    return len(data.holdings), len(earlier)


def _save_salary(session: Session, doc_id: int, slip: SalarySlip) -> tuple[int, int]:
    """One payslip per employer and month; a newer upload replaces it."""
    replaced = session.execute(
        delete(SalaryComponent).where(
            SalaryComponent.month == slip.month, SalaryComponent.employer == slip.employer_name
        )
    ).rowcount
    lines = [
        {"kind": kind, "label": line.label, "amount": str(line.amount)}
        for kind, group in (
            ("earning", slip.other_earnings),
            ("deduction", slip.other_deductions),
        )
        for line in group
    ]
    session.add(
        SalaryComponent(
            doc_id=doc_id,
            month=slip.month,
            employer=slip.employer_name,
            basic=slip.basic,
            hra=slip.hra,
            conveyance_allowance=slip.conveyance_allowance,
            special_allowance=slip.special_allowance,
            other_earnings=sum((x.amount for x in slip.other_earnings), Decimal(0)),
            gross=slip.gross,
            pf=slip.pf,
            prof_tax=slip.prof_tax,
            tds=slip.tds,
            other_deductions=sum((x.amount for x in slip.other_deductions), Decimal(0)),
            total_deductions=slip.total_deductions,
            net_pay=slip.net_pay,
            other_lines=lines or None,
        )
    )
    return 1, replaced


def _save_reference_data(session: Session, extraction: Extraction) -> None:
    known = {(i.asset_class, i.symbol_or_isin) for i in session.scalars(select(Instrument))}
    for info in extraction.instruments:
        key = (info.asset_class, info.symbol_or_isin)
        if key not in known:
            session.add(Instrument(**info.model_dump()))
            known.add(key)
    for quote in extraction.prices:
        upsert_price(session, quote.symbol_or_isin, quote.date, quote.price, "cas")


def upsert_price(session: Session, symbol: str, date: dt.date, price: Decimal, source: str) -> None:
    session.flush()
    row = session.scalar(
        select(Price).where(
            Price.symbol_or_isin == symbol, Price.date == date, Price.source == source
        )
    )
    if row is None:
        session.add(Price(symbol_or_isin=symbol, date=date, price=price, source=source))
    else:
        row.price = price
