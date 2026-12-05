"""The numbers on the Investment Dashboard. All deterministic."""

import datetime as dt
from collections import defaultdict
from collections.abc import Sequence
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    AssetClass,
    Holding,
    HoldingStatement,
    Instrument,
    ReportedHolding,
    SalaryComponent,
    Transaction,
)
from app.schemas.ledger import TxnType
from app.services.holdings import build_positions, latest_prices
from app.services.ledger import financial_year
from app.services.xirr import xirr

_PAISA = Decimal("0.01")
_NEW_MONEY = {TxnType.BUY, TxnType.PURCHASE, TxnType.SIP}


class HoldingRow(BaseModel):
    asset_class: AssetClass
    symbol_or_isin: str
    name: str
    category: str
    units: Decimal
    avg_cost: Decimal
    cost: Decimal
    price: Decimal | None
    price_date: dt.date | None
    value: Decimal | None
    unrealised: Decimal | None
    xirr: Decimal | None  # computed here, or as printed if `from_statement`
    source_doc_ids: list[int]
    from_statement: bool = False
    fund_house: str | None = None  # printed on holdings statements only
    sub_category: str | None = None
    platform: str | None = None
    folio_last4: str | None = None


class ValuePoint(BaseModel):
    date: dt.date
    value: Decimal


class TransactionRow(BaseModel):
    date: dt.date
    asset_class: AssetClass
    name: str
    txn_type: str
    units: Decimal | None
    price: Decimal | None
    amount: Decimal
    fees: Decimal
    source_doc_id: int


class Summary(BaseModel):
    net_worth: Decimal
    invested: Decimal
    mutual_fund_invested: Decimal
    stock_invested: Decimal
    mutual_fund_value: Decimal
    stock_value: Decimal
    # Gains are a fraction of the amount invested; None when nothing is invested.
    mutual_fund_gain: Decimal | None
    stock_gain: Decimal | None
    salary_net: Decimal  # take-home pay of all salary slips on record, across years
    salary_months: int
    unrealised: Decimal
    financial_year: str  # the current one, such as "2026-27"
    # Purchases dated in that year. None without any transactions to read dates from.
    invested_this_year: Decimal | None
    undated: list[AssetClass] = []  # held through a statement only, so not in that figure
    # Stock and mutual fund transactions dated in that year, newest first.
    year_transactions: list[TransactionRow] = []
    xirr: Decimal | None
    allocation: dict[str, Decimal]
    # Current value of mutual funds only, largest first.
    fund_houses: dict[str, Decimal]
    cap_categories: dict[str, Decimal]
    holdings: list[HoldingRow]
    history: list[ValuePoint]
    unpriced: list[str]  # held, but left out of the totals for lack of a price
    incomplete: list[str]  # sold more than bought, so left out entirely
    statement_dates: dict[AssetClass, dt.date] = {}
    reported_xirr: dict[AssetClass, Decimal] = {}  # as printed on the statements
    superseded: list[AssetClass] = []  # transactions not counted: a statement covers them


def _latest_statements(session: Session) -> dict[AssetClass, HoldingStatement]:
    query = select(HoldingStatement).order_by(HoldingStatement.as_of, HoldingStatement.id)
    return {statement.asset_class: statement for statement in session.scalars(query)}


def _statement_rows(session: Session, statement: HoldingStatement) -> list[HoldingRow]:
    query = select(ReportedHolding).where(ReportedHolding.statement_id == statement.id)
    return [
        HoldingRow(
            asset_class=statement.asset_class,
            symbol_or_isin=held.symbol_or_isin,
            name=held.name,
            category=held.category,
            units=held.units,
            avg_cost=held.avg_cost.quantize(Decimal("0.0001")),
            cost=held.invested,
            price=held.price,
            price_date=statement.as_of,
            value=held.value,
            unrealised=held.value - held.invested,
            xirr=held.reported_xirr,
            source_doc_ids=[held.doc_id],
            from_statement=True,
            fund_house=held.amc,
            sub_category=held.sub_category,
            platform=held.platform,
            folio_last4=held.folio_last4,
        )
        for held in session.scalars(query)
    ]


def summarise(session: Session, today: dt.date | None = None) -> Summary:
    today = today or dt.date.today()
    transactions = session.scalars(select(Transaction)).all()
    instruments = {
        (i.asset_class, i.symbol_or_isin): i for i in session.scalars(select(Instrument))
    }
    prices = latest_prices(session)
    documents: dict[tuple[AssetClass, str], set[int]] = defaultdict(set)
    for txn in transactions:
        documents[(txn.asset_class, txn.symbol_or_isin)].add(txn.doc_id)

    rows: list[HoldingRow] = []
    unpriced: list[str] = []
    incomplete: list[str] = []
    all_flows: list[tuple[dt.date, Decimal]] = []
    statements = _latest_statements(session)
    superseded: set[AssetClass] = set()
    for statement in statements.values():
        rows += _statement_rows(session, statement)
    for position in build_positions(transactions):
        if position.asset_class in statements:
            superseded.add(position.asset_class)
            continue
        key = (position.asset_class, position.symbol_or_isin)
        info = instruments.get(key)
        name = info.name if info else position.symbol_or_isin
        if position.incomplete:
            incomplete.append(name)
            continue
        if position.units <= 0:
            all_flows += position.flows  # closed: its gains still count in overall XIRR
            continue

        quote = prices.get(position.symbol_or_isin)
        value = (position.units * quote.price).quantize(_PAISA) if quote else None
        cost = position.cost.quantize(_PAISA)
        rate = None
        if value is None:
            unpriced.append(name)
        else:
            flows = [*position.flows, (today, value)]
            rate = xirr(flows)
            all_flows += flows
        rows.append(
            HoldingRow(
                asset_class=position.asset_class,
                symbol_or_isin=position.symbol_or_isin,
                name=name,
                category=info.category if info else "Other",
                units=position.units,
                avg_cost=position.avg_cost.quantize(Decimal("0.0001")),
                cost=cost,
                price=quote.price if quote else None,
                price_date=quote.date if quote else None,
                value=value,
                unrealised=None if value is None else value - cost,
                xirr=rate,
                source_doc_ids=sorted(documents[key]),
            )
        )

    priced = [r for r in rows if r.value is not None]
    allocation: dict[str, Decimal] = defaultdict(Decimal)
    for row in priced:
        allocation[row.category] += row.value
    net_worth = sum((r.value for r in priced), Decimal(0))
    invested = sum((r.cost for r in priced), Decimal(0))
    cost_by_class: dict[AssetClass, Decimal] = defaultdict(Decimal)
    value_by_class: dict[AssetClass, Decimal] = defaultdict(Decimal)
    for row in priced:
        cost_by_class[row.asset_class] += row.cost
        value_by_class[row.asset_class] += row.value
    funds = [r for r in priced if r.asset_class == AssetClass.MUTUAL_FUND]
    slips = session.scalars(select(SalaryComponent)).all()
    year = financial_year(today)
    dated = {t.asset_class for t in transactions}
    return Summary(
        net_worth=net_worth,
        invested=invested,
        mutual_fund_invested=cost_by_class[AssetClass.MUTUAL_FUND],
        stock_invested=cost_by_class[AssetClass.STOCK],
        mutual_fund_value=value_by_class[AssetClass.MUTUAL_FUND],
        mutual_fund_gain=_gain(
            cost_by_class[AssetClass.MUTUAL_FUND], value_by_class[AssetClass.MUTUAL_FUND]
        ),
        stock_gain=_gain(cost_by_class[AssetClass.STOCK], value_by_class[AssetClass.STOCK]),
        stock_value=value_by_class[AssetClass.STOCK],
        salary_net=sum((s.net_pay for s in slips), Decimal(0)),
        salary_months=len({s.month for s in slips}),
        unrealised=net_worth - invested,
        financial_year=year,
        invested_this_year=_bought_in(transactions, year, today) if transactions else None,
        undated=sorted(set(statements) - dated),
        year_transactions=_year_transactions(transactions, instruments, year, today),
        # A statement has no dated cash flows, so no overall rate can be computed with one.
        xirr=None if statements else xirr(all_flows),
        allocation=dict(allocation),
        fund_houses=_value_by(funds, "fund_house"),
        cap_categories=_value_by(funds, "sub_category"),
        holdings=sorted(rows, key=lambda r: r.value or Decimal(0), reverse=True),
        history=_history(session),
        unpriced=unpriced,
        incomplete=incomplete,
        statement_dates={k: s.as_of for k, s in statements.items()},
        reported_xirr={
            k: s.reported_xirr for k, s in statements.items() if s.reported_xirr is not None
        },
        superseded=sorted(superseded),
    )


def _year_transactions(
    transactions: Sequence[Transaction],
    instruments: dict[tuple[AssetClass, str], Instrument],
    year: str,
    today: dt.date,
) -> list[TransactionRow]:
    wanted = {AssetClass.STOCK, AssetClass.MUTUAL_FUND}
    rows = []
    for t in sorted(transactions, key=lambda t: (t.date, t.id), reverse=True):
        if t.asset_class not in wanted or t.date > today or financial_year(t.date) != year:
            continue
        info = instruments.get((t.asset_class, t.symbol_or_isin))
        rows.append(
            TransactionRow(
                date=t.date,
                asset_class=t.asset_class,
                name=info.name if info else t.symbol_or_isin,
                txn_type=t.txn_type,
                units=t.units,
                price=t.price,
                amount=t.amount,
                fees=t.fees,
                source_doc_id=t.doc_id,
            )
        )
    return rows


def _bought_in(transactions: Sequence[Transaction], year: str, today: dt.date) -> Decimal:
    """Money put in during a financial year, including charges. Sales are not deducted.

    Switches and reinvested dividends move money already invested, so are not counted.
    """
    return sum(
        (
            t.amount + t.fees
            for t in transactions
            if t.txn_type in _NEW_MONEY and t.date <= today and financial_year(t.date) == year
        ),
        Decimal(0),
    )


def _gain(cost: Decimal, value: Decimal) -> Decimal | None:
    return (value - cost) / cost if cost else None


def _value_by(rows: list[HoldingRow], field: str) -> dict[str, Decimal]:
    totals: dict[str, Decimal] = defaultdict(Decimal)
    for row in rows:
        totals[getattr(row, field) or "Not specified"] += row.value
    return dict(sorted(totals.items(), key=lambda item: item[1], reverse=True))


def _history(session: Session) -> list[ValuePoint]:
    """One point per day on which every asset class held has a known value.

    A class with statements takes the latest one up to that day; the others take
    that day's snapshot of the transaction ledger.
    """
    statements: dict[AssetClass, list[HoldingStatement]] = defaultdict(list)
    for statement in session.scalars(select(HoldingStatement).order_by(HoldingStatement.as_of)):
        statements[statement.asset_class].append(statement)
    snapshots: dict[AssetClass, dict[dt.date, list[Holding]]] = defaultdict(dict)
    for holding in session.scalars(select(Holding)):
        if holding.asset_class not in statements:
            snapshots[holding.asset_class].setdefault(holding.as_of, []).append(holding)

    days = {s.as_of for group in statements.values() for s in group}
    days |= {day for by_day in snapshots.values() for day in by_day}
    points = []
    for day in sorted(days):
        parts: list[Decimal | None] = []
        for group in statements.values():
            known = [s.value for s in group if s.as_of <= day]
            parts.append(known[-1] if known else None)
        for by_day in snapshots.values():
            held = by_day.get(day)
            priced = held and all(h.current_price is not None for h in held)
            parts.append(sum(h.units * h.current_price for h in held) if priced else None)
        if all(part is not None for part in parts):
            total = sum(parts, Decimal(0))
            points.append(ValuePoint(date=day, value=total.quantize(_PAISA)))
    return points
