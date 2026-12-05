"""Positions derived from the ledger. Deterministic; remaining cost is first-in, first-out.

This is a portfolio view only. Taxable capital gains are Phase 2, in `app/tax_engine/`.
"""

import datetime as dt
from collections import defaultdict, deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import AssetClass, Holding, Price, Transaction
from app.schemas.ledger import TxnType

ADDS_UNITS = {
    TxnType.BUY,
    TxnType.PURCHASE,
    TxnType.SIP,
    TxnType.SWITCH_IN,
    TxnType.DIVIDEND_REINVEST,
}
REMOVES_UNITS = {TxnType.SELL, TxnType.REDEMPTION, TxnType.SWITCH_OUT}
UNIT_TOLERANCE = Decimal("0.001")  # statement rounding on mutual fund units
_QUANTUM = Decimal("1e-18")
Key = tuple[AssetClass, str]


@dataclass
class Position:
    asset_class: AssetClass
    symbol_or_isin: str
    units: Decimal = Decimal(0)
    cost: Decimal = Decimal(0)  # of the units still held, including charges
    flows: list[tuple[dt.date, Decimal]] = field(default_factory=list)
    incomplete: bool = False  # more was sold than the ledger shows was bought

    @property
    def avg_cost(self) -> Decimal:
        return (self.cost / self.units).quantize(_QUANTUM) if self.units else Decimal(0)


def _position(key: Key, transactions: list[Transaction]) -> Position:
    position = Position(*key)
    lots: deque[list[Decimal]] = deque()  # [units, cost]
    # On one day, count purchases before sales so that intraday trades balance.
    ordered = sorted(transactions, key=lambda t: (t.date, t.txn_type in REMOVES_UNITS, t.id or 0))
    for txn in ordered:
        kind = TxnType(txn.txn_type)
        if kind in ADDS_UNITS:
            cost = txn.amount + txn.fees
            lots.append([txn.units, cost])
            if kind != TxnType.DIVIDEND_REINVEST:  # no money left the investor
                position.flows.append((txn.date, -cost))
        else:
            if kind in REMOVES_UNITS:
                _consume(lots, txn.units, position)
            position.flows.append((txn.date, txn.amount - txn.fees))

    position.units = sum((units for units, _ in lots), Decimal(0))
    position.cost = sum((cost for _, cost in lots), Decimal(0))
    # Rounding can leave dust on a closed fund. Coins and shares have no such rounding.
    if key[0] == AssetClass.MUTUAL_FUND and position.units <= UNIT_TOLERANCE:
        position.units = position.cost = Decimal(0)
    return position


def _consume(lots: deque[list[Decimal]], units: Decimal, position: Position) -> None:
    remaining = units
    while remaining > 0 and lots:
        lot = lots[0]
        if lot[0] <= remaining:
            remaining -= lot[0]
            lots.popleft()
        else:
            used = lot[1] * remaining / lot[0]
            lot[0] -= remaining
            lot[1] -= used
            remaining = Decimal(0)
    allowed = UNIT_TOLERANCE if position.asset_class == AssetClass.MUTUAL_FUND else Decimal(0)
    if remaining > allowed:
        position.incomplete = True


def build_positions(transactions: Iterable[Transaction]) -> list[Position]:
    grouped: dict[Key, list[Transaction]] = defaultdict(list)
    for txn in transactions:
        grouped[(txn.asset_class, txn.symbol_or_isin)].append(txn)
    return [_position(key, rows) for key, rows in sorted(grouped.items())]


def latest_prices(session: Session) -> dict[str, Price]:
    """The newest price per symbol; a live feed beats a statement of the same date."""
    latest: dict[str, Price] = {}
    for price in session.scalars(select(Price)):
        current = latest.get(price.symbol_or_isin)
        newer = current is None or (price.date, price.source != "cas") > (
            current.date,
            current.source != "cas",
        )
        if newer:
            latest[price.symbol_or_isin] = price
    return latest


def snapshot_holdings(session: Session, as_of: dt.date) -> None:
    """Replace the stored holdings for one day. The caller commits."""
    session.flush()
    prices = latest_prices(session)
    session.execute(delete(Holding).where(Holding.as_of == as_of))
    for position in build_positions(session.scalars(select(Transaction))):
        if position.units <= 0 or position.incomplete:
            continue
        price = prices.get(position.symbol_or_isin)
        session.add(
            Holding(
                asset_class=position.asset_class,
                symbol_or_isin=position.symbol_or_isin,
                units=position.units,
                avg_cost=position.avg_cost,
                current_price=price.price if price else None,
                as_of=as_of,
            )
        )
