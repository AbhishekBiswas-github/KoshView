"""Crypto exchange trade CSV extractor. Only trades priced in INR are supported."""

import re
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
from app.schemas.crypto import CryptoTrade
from app.schemas.ledger import Extraction, ExtractionError, InstrumentInfo, LedgerEntry, TxnType

_PAISA = Decimal("0.01")
_QUANTUM = Decimal("1e-18")
_QUOTES = ("INR", "USDT", "USDC", "BUSD", "FDUSD", "BTC", "ETH", "BNB")


def _money(value: Decimal) -> Decimal:
    return value.quantize(_PAISA, rounding=ROUND_HALF_UP)


def _split_pair(pair: str) -> tuple[str, str | None]:
    """Split "BTC/INR", "BTC-INR" or "BTCINR" into ("BTC", "INR")."""
    parts = [p for p in re.split(r"[/\-_ ]", pair.upper()) if p]
    if len(parts) == 2:
        return parts[0], parts[1]
    for quote in _QUOTES:
        if len(parts) == 1 and parts[0].endswith(quote) and len(parts[0]) > len(quote):
            return parts[0].removesuffix(quote), quote
    return (parts[0] if parts else ""), None


def _asset_and_quote(table: Table, row: list[Cell]) -> tuple[str, str]:
    asset = str(get(table, row, "asset")).upper()
    quote: str | None = str(get(table, row, "quote_currency")).upper() or None
    pair = str(get(table, row, "pair"))
    if pair:
        base, pair_quote = _split_pair(pair)
        asset = asset or base
        quote = quote or pair_quote
    quote = quote or table.currency_of("price") or table.currency_of("total")
    if not asset:
        raise ValueError("asset")
    if quote is None:
        raise ExtractionError(
            "The file does not say which currency prices are in. A pair such as BTC/INR, a "
            "quote currency column or a 'Price (INR)' header is needed."
        )
    if quote != "INR":
        raise ExtractionError(
            f"Trades priced in {quote} are not supported yet: only INR trades can be valued."
        )
    return asset, quote


def _fee(table: Table, row: list[Cell]) -> tuple[Decimal, str]:
    """The fee and what it was paid in, which some exports glue on: "0.0001BTC"."""
    text = str(get(table, row, "fee")).replace(",", "").strip()
    glued = re.fullmatch(r"([\d.]+)\s*([A-Za-z]{2,10})", text)
    if glued:
        text = glued.group(1)
    fee = abs(parse_number(text, "fee") or Decimal(0))
    asset = (
        str(get(table, row, "fee_asset")).upper()
        or (glued.group(2).upper() if glued else "")
        or table.currency_of("fee")
        or "INR"
    )
    return fee, asset


def _trade(table: Table, row: list[Cell]) -> CryptoTrade:
    asset, quote = _asset_and_quote(table, row)
    quantity = parse_number(get(table, row, "quantity"), "quantity")
    price = parse_number(get(table, row, "price"), "price")
    if quantity is None or price is None:
        raise ValueError("quantity" if quantity is None else "price")
    quantity = abs(quantity)
    computed = (quantity * price).quantize(_QUANTUM)
    total = parse_number(get(table, row, "total"), "total")
    if total is not None and abs(abs(total) - computed) > max(Decimal(1), computed / 50):
        raise ValueError("total")  # not quantity x price: the columns may be wrong
    fee, fee_asset = _fee(table, row)
    return CryptoTrade(
        exchange=str(get(table, row, "exchange")) or "unknown",
        asset=asset,
        quote_currency=quote,
        side=parse_side(get(table, row, "side")),
        executed_at=parse_date(get(table, row, "date")),
        quantity=quantity,
        price=price,
        total=computed if total is None else abs(total),
        fee=fee,
        fee_asset=fee_asset,
        tds_inr=_money(abs(parse_number(get(table, row, "tds"), "tds") or Decimal(0))),
        trade_id=str(get(table, row, "trade_id")) or None,
    )


def _entry(trade: CryptoTrade, number: int) -> LedgerEntry:
    units, fees = trade.quantity, Decimal(0)
    if trade.fee:
        if trade.fee_asset == "INR":
            fees = _money(trade.fee)
        elif trade.fee_asset == trade.asset:
            # Paid in the coin itself: fewer units arrive, or more units leave.
            units += -trade.fee if trade.side == "buy" else trade.fee
        else:
            raise ExtractionError(f"Row {number}: a fee paid in a third coin is not supported yet.")
    return LedgerEntry(
        asset_class=AssetClass.CRYPTO,
        symbol_or_isin=trade.asset,
        txn_type=TxnType(trade.side),
        date=trade.executed_at.date(),
        units=units,
        price=trade.price,
        amount=_money(trade.total),
        fees=fees,
        tds=trade.tds_inr,
        trade_ref=trade.trade_id or trade.executed_at.isoformat(),
    )


def extract_crypto_trades(table: Table) -> Extraction:
    result = Extraction()
    for number, row in table.rows:
        try:
            result.entries.append(_entry(_trade(table, row), number))
        except ValidationError as error:
            field = error.errors()[0]["loc"][0]
            raise ExtractionError(f"Row {number}: invalid '{field}'.") from None
        except ValueError as error:
            raise ExtractionError(f"Row {number}: invalid or missing '{error}'.") from None
    if not result.entries:
        raise ExtractionError("No trades were found.")
    result.instruments = [
        InstrumentInfo(
            asset_class=AssetClass.CRYPTO,
            symbol_or_isin=asset,
            name=asset,
            quote_symbol=asset.lower(),
            category="Crypto",
        )
        for asset in sorted({e.symbol_or_isin for e in result.entries})
    ]
    return result
