"""Mutual fund transaction history (Groww layout): one row per purchase or redemption.

The holder's name, mobile number and PAN above the table are never read. The file has no
ISIN or folio, so a scheme is known by its name, as in the holdings statement.
"""

from decimal import ROUND_HALF_UP, Decimal

from pydantic import ValidationError

from app.agents.extractors.tabular import (
    Cell,
    Table,
    get,
    make_table,
    normalise,
    parse_date,
    parse_number,
)
from app.db.models import AssetClass
from app.schemas.ledger import Extraction, ExtractionError, InstrumentInfo, LedgerEntry, TxnType

# Field -> header spelling, after `normalise`. All are required.
_COLUMNS = {
    "name": "scheme_name",
    "type": "transaction_type",
    "units": "units",
    "nav": "nav",
    "amount": "amount",
    "date": "date",
}
_TYPES = {
    "purchase": TxnType.PURCHASE,
    "sip": TxnType.SIP,
    "redeem": TxnType.REDEMPTION,
    "redemption": TxnType.REDEMPTION,
    "switch_in": TxnType.SWITCH_IN,
    "switch_out": TxnType.SWITCH_OUT,
}


def find_mf_transactions_table(sheets: list[list[list[Cell]]]) -> Table | None:
    for rows in sheets:
        for index, row in enumerate(rows[:40]):
            headers = [normalise(c) if isinstance(c, str) else "" for c in row]
            if all(header in headers for header in _COLUMNS.values()):
                columns = {field: headers.index(header) for field, header in _COLUMNS.items()}
                return make_table(rows, index, columns)
    return None


def _positive(table: Table, row: list[Cell], field: str) -> Decimal:
    value = parse_number(get(table, row, field), field)
    if value is None or value <= 0:
        raise ValueError(field)
    return value


def _entry(table: Table, row: list[Cell], name: str) -> LedgerEntry:
    kind = _TYPES.get(normalise(str(get(table, row, "type"))))
    if kind is None:
        raise ValueError("transaction type")
    units = _positive(table, row, "units")
    nav = _positive(table, row, "nav")
    amount = _positive(table, row, "amount").quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if abs(units * nav - amount) > max(Decimal(1), amount / 200):
        raise ValueError("amount")  # not units x NAV: the columns may be wrong
    return LedgerEntry(
        asset_class=AssetClass.MUTUAL_FUND,
        symbol_or_isin=name[:64],
        txn_type=kind,
        date=parse_date(get(table, row, "date")).date(),
        units=units,
        price=nav,
        amount=amount,
    )


def extract_mf_transactions(table: Table) -> Extraction:
    result = Extraction()
    instruments: dict[str, InstrumentInfo] = {}
    for number, row in table.rows:
        name = str(get(table, row, "name")).strip()
        try:
            entry = _entry(table, row, name)
            instruments.setdefault(
                entry.symbol_or_isin,
                InstrumentInfo(
                    asset_class=AssetClass.MUTUAL_FUND,
                    symbol_or_isin=entry.symbol_or_isin,
                    name=name[:255],
                    category="Other",  # the file does not say
                ),
            )
        except ValidationError as error:
            field = error.errors()[0]["loc"][0]
            raise ExtractionError(f"Row {number}: invalid '{field}'.") from None
        except ValueError as error:
            raise ExtractionError(f"Row {number}: invalid or missing '{error}'.") from None
        result.entries.append(entry)
    if not result.entries:
        raise ExtractionError("No mutual fund transactions were found.")
    result.instruments = list(instruments.values())
    return result
