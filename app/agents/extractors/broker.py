"""Broker tradebook extractor (stocks). Realised P&L reports are not supported."""

from decimal import ROUND_HALF_UP, Decimal

from pydantic import ValidationError

from app.agents.extractors.tabular import (
    Cell,
    Table,
    get,
    parse_date,
    parse_number,
    parse_side,
)
from app.db.models import AssetClass
from app.schemas.ledger import Extraction, ExtractionError, InstrumentInfo, LedgerEntry, TxnType
from app.schemas.stock import StockTrade

_PAISA = Decimal("0.01")


def _money(value: Decimal | None) -> Decimal:
    return abs(value or Decimal(0)).quantize(_PAISA, rounding=ROUND_HALF_UP)


def _trade(table: Table, row: list[Cell]) -> StockTrade:
    quantity = parse_number(get(table, row, "quantity"), "quantity")
    if quantity is None:
        raise ValueError("quantity")
    quantity = abs(quantity)  # some brokers sign sells
    price = parse_number(get(table, row, "price"), "price")
    printed = parse_number(get(table, row, "amount"), "amount")
    if "price" not in table.columns:  # an order history: the value of the whole order
        if printed is None or not quantity:
            raise ValueError("amount" if printed is None else "quantity")
        amount = _money(printed)
        price = (amount / quantity).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    else:
        if price is None:
            raise ValueError("price")
        amount = _money(quantity * price)
        if printed is not None and abs(_money(printed) - amount) > max(Decimal(1), amount / 200):
            raise ValueError("amount")  # not quantity x price: the columns may be wrong

    symbol = str(get(table, row, "symbol")).upper().removesuffix("-EQ")
    exchange = str(get(table, row, "exchange")).upper()
    return StockTrade(
        symbol=symbol,
        isin=str(get(table, row, "isin")).upper() or None,
        exchange=exchange if exchange in ("NSE", "BSE") else None,
        side=parse_side(get(table, row, "side")),
        trade_date=parse_date(get(table, row, "date")).date(),
        quantity=quantity,
        price=price,
        amount=amount,
        brokerage=_money(parse_number(get(table, row, "brokerage"), "brokerage")),
        stt=_money(parse_number(get(table, row, "stt"), "stt")),
        other_charges=_money(parse_number(get(table, row, "other_charges"), "other_charges")),
        trade_id=str(get(table, row, "trade_id")) or None,
    )


def extract_stock_trades(table: Table) -> Extraction:
    result = Extraction()
    instruments: dict[str, InstrumentInfo] = {}
    skipped = unexecuted = 0
    for number, row in table.rows:
        status = str(get(table, row, "status")).lower()
        if status and status != "executed":
            unexecuted += 1
            continue
        segment = str(get(table, row, "segment")).upper()
        if segment and segment not in ("EQ", "EQUITY"):
            skipped += 1
            continue
        try:
            trade = _trade(table, row)
        except ValidationError as error:
            field = error.errors()[0]["loc"][0]
            raise ExtractionError(f"Row {number}: invalid '{field}'.") from None
        except ValueError as error:
            raise ExtractionError(f"Row {number}: invalid or missing '{error}'.") from None

        key = trade.isin or trade.symbol
        suffix = ".BO" if trade.exchange == "BSE" else ".NS"
        instruments.setdefault(
            key,
            InstrumentInfo(
                asset_class=AssetClass.STOCK,
                symbol_or_isin=key,
                name=trade.symbol,
                quote_symbol=f"{trade.symbol}{suffix}",
                category="Equity",
            ),
        )
        result.entries.append(
            LedgerEntry(
                asset_class=AssetClass.STOCK,
                symbol_or_isin=key,
                txn_type=TxnType(trade.side),
                date=trade.trade_date,
                units=trade.quantity,
                price=trade.price,
                amount=trade.amount,
                fees=trade.brokerage + trade.stt + trade.other_charges,
                trade_ref=trade.trade_id,
            )
        )
    if skipped:
        result.warnings.append(f"Skipped {skipped} non-equity rows (F&O, MF and so on).")
    if unexecuted:
        result.warnings.append(f"Skipped {unexecuted} orders that were not executed.")
    if not result.entries:
        raise ExtractionError("No equity trades were found.")
    result.instruments = list(instruments.values())
    return result
