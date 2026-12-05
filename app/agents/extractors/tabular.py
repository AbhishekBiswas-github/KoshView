"""Reading CSV and Excel exports, and finding which column is which.

Cells stay as text until parsed into `Decimal`; no value goes through float arithmetic.
"""

import csv
import datetime as dt
import io
import re
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

import openpyxl

from app.schemas.ledger import DocType, ExtractionError, UnreadableDocument

Cell = str | dt.datetime | dt.date
MAX_ROWS = 100_000
_HEADER_SEARCH_ROWS = 40

# Canonical field -> header spellings, after `normalise`. Earlier spellings win.
STOCK_ALIASES: dict[str, tuple[str, ...]] = {
    "symbol": ("symbol", "tradingsymbol", "trading_symbol", "scrip", "scrip_name", "stock_symbol"),
    "isin": ("isin", "isin_code"),
    "date": (
        "trade_date",
        "date",
        "transaction_date",
        "order_date",
        "execution_date_and_time",
    ),
    "side": ("trade_type", "buy_sell", "side", "type", "action", "transaction_type"),
    "quantity": ("quantity", "qty", "traded_qty", "trade_quantity"),
    "price": ("price", "trade_price", "rate", "average_price", "avg_price"),
    "amount": ("amount", "trade_value", "value", "gross_amount"),
    "exchange": ("exchange", "exch"),
    "segment": ("segment",),
    "trade_id": ("trade_id", "trade_no", "trade_number", "exchange_order_id"),
    "status": ("order_status",),
    "brokerage": ("brokerage",),
    "stt": ("stt", "securities_transaction_tax"),
    "other_charges": ("other_charges", "other_charge"),
}
CRYPTO_ALIASES: dict[str, tuple[str, ...]] = {
    "asset": ("asset", "coin", "token", "crypto", "cryptocurrency", "base_asset", "coin_name"),
    "pair": ("pair", "market", "trading_pair", "symbol"),
    "quote_currency": ("quote_currency", "quote_asset", "quote"),
    "date": ("date", "time", "timestamp", "date_utc", "trade_date", "datetime", "created_at"),
    "side": ("side", "type", "trade_type", "buy_sell", "transaction_type"),
    "quantity": ("quantity", "qty", "volume", "executed", "filled_quantity", "crypto_amount"),
    "price": ("price", "rate", "trade_price", "avg_price", "price_per_unit"),
    "total": ("total", "total_amount", "amount", "value", "trade_value"),
    "fee": ("fee", "fees", "trading_fee", "commission"),
    "fee_asset": ("fee_asset", "fee_coin", "fee_currency"),
    "tds": ("tds", "tds_amount", "tds_deducted"),
    "trade_id": ("trade_id", "id", "order_id", "transaction_id"),
    "exchange": ("exchange",),
}
ALIASES = {DocType.STOCK_TRADEBOOK: STOCK_ALIASES, DocType.CRYPTO_TRADES: CRYPTO_ALIASES}
# A file needs at least one field from each group.
REQUIRED: dict[DocType, tuple[tuple[str, ...], ...]] = {
    DocType.STOCK_TRADEBOOK: (
        ("symbol",),
        ("date",),
        ("side",),
        ("quantity",),
        ("price", "amount"),  # an order history gives only the value
    ),
    DocType.CRYPTO_TRADES: (("asset", "pair"), ("date",), ("side",), ("quantity",), ("price",)),
}
# Headers that only one of the two kinds uses.
_SIGNATURES = {
    DocType.STOCK_TRADEBOOK: {"isin", "isin_code", "segment", "scrip", "scrip_name", "series"},
    DocType.CRYPTO_TRADES: {
        "asset",
        "coin",
        "token",
        "crypto",
        "cryptocurrency",
        "base_asset",
        "coin_name",
        "pair",
        "market",
        "trading_pair",
        "fee_coin",
        "fee_asset",
    },
}
_CURRENCY_NOTE = re.compile(r"[\(\[]\s*(inr|₹|rs\.?|usdt|usd)\s*[\)\]]", re.I)


@dataclass(frozen=True)
class Table:
    headers: list[str]  # as printed
    rows: list[tuple[int, list[Cell]]]  # (row number in the file, cells)
    columns: dict[str, int]  # canonical field -> column index

    def currency_of(self, field: str) -> str | None:
        """The currency a header names, as in "Price (INR)"."""
        if field not in self.columns:
            return None
        match = _CURRENCY_NOTE.search(self.headers[self.columns[field]])
        if not match:
            return None
        found = match.group(1).upper().rstrip(".")
        return "INR" if found in ("₹", "RS") else found


def normalise(header: str) -> str:
    text = _CURRENCY_NOTE.sub("", header).strip().lower()
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_")


def _cell(value: object) -> Cell:
    if value is None:
        return ""
    if isinstance(value, dt.datetime | dt.date):
        return value
    # str() of a float gives its shortest exact spelling, e.g. "1520.35".
    return str(value).strip()


def read_sheets(content: bytes) -> list[list[list[Cell]]]:
    """Every sheet of an .xlsx file, or the single sheet of a CSV file."""
    if content.startswith(b"PK"):
        try:
            book = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        except (zipfile.BadZipFile, KeyError, ValueError, OSError):
            raise UnreadableDocument("This Excel file could not be opened.") from None
        sheets = []
        for sheet in book.worksheets:
            sheet.reset_dimensions()  # some exporters record the wrong sheet size
            sheets.append(_limited([_cell(v) for v in row] for row in sheet.values))
        book.close()
        return sheets
    if b"\x00" in content[:4096]:
        raise UnreadableDocument("Upload a PDF, CSV or .xlsx file (old .xls is not supported).")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1252", errors="replace")
    first_lines = "\n".join(text.splitlines()[:_HEADER_SEARCH_ROWS])
    delimiter = max(",;\t", key=first_lines.count)
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    return [_limited([_cell(v) for v in row] for row in reader)]


def _limited(rows: Iterable[list[Cell]]) -> list[list[Cell]]:
    result: list[list[Cell]] = []
    for row in rows:
        if len(result) >= MAX_ROWS:
            raise ExtractionError(f"The file has more than {MAX_ROWS:,} rows. Split it first.")
        result.append(row)
    return result


def match_columns(headers: list[str], doc_type: DocType) -> dict[str, int]:
    normalised = [normalise(h) for h in headers]
    columns: dict[str, int] = {}
    for field, aliases in ALIASES[doc_type].items():
        for alias in aliases:
            if alias in normalised and normalised.index(alias) not in columns.values():
                columns[field] = normalised.index(alias)
                break
    return columns


def is_complete(columns: dict[str, int], doc_type: DocType) -> bool:
    return all(any(f in columns for f in group) for group in REQUIRED[doc_type])


def signature_score(headers: list[str], doc_type: DocType) -> int:
    return len({normalise(h) for h in headers} & _SIGNATURES[doc_type])


def _text_cells(row: list[Cell]) -> list[str]:
    return [c if isinstance(c, str) else "" for c in row]


def make_table(rows: list[list[Cell]], header_index: int, columns: dict[str, int]) -> Table:
    body = [
        (number, row)
        for number, row in enumerate(rows[header_index + 1 :], start=header_index + 2)
        if any(c != "" for c in row)
    ]
    return Table(headers=_text_cells(rows[header_index]), rows=body, columns=columns)


def find_table(sheets: list[list[list[Cell]]], doc_type: DocType) -> Table | None:
    """The first row, in any sheet, that names every required column."""
    for rows in sheets:
        for index, row in enumerate(rows[:_HEADER_SEARCH_ROWS]):
            columns = match_columns(_text_cells(row), doc_type)
            if is_complete(columns, doc_type):
                return make_table(rows, index, columns)
    return None


def likely_header(sheets: list[list[list[Cell]]]) -> tuple[list[list[Cell]], int] | None:
    """Best guess at a header row whose names are unfamiliar: the widest text-only row."""
    best: tuple[int, list[list[Cell]], int] | None = None
    for rows in sheets:
        for index, row in enumerate(rows[:_HEADER_SEARCH_ROWS]):
            filled = [c for c in row if c != ""]
            # A row holding a number or date is data, which must not be sent out.
            if any(not isinstance(c, str) or re.fullmatch(r"[\d.,/: -]+", c) for c in filled):
                continue
            if len(filled) >= 5 and (best is None or len(filled) > best[0]):
                best = (len(filled), rows, index)
    return None if best is None else (best[1], best[2])


# --- cell parsing -------------------------------------------------------------

_DATE_FORMATS = ("%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y", "%d %b %Y", "%d-%b-%y", "%Y/%m/%d")


def get(table: Table, row: list[Cell], field: str) -> Cell:
    index = table.columns.get(field)
    return "" if index is None or index >= len(row) else row[index]


def parse_date(value: Cell) -> dt.datetime:
    """ISO or day-first dates, as used in India. Month-first is never assumed."""
    if isinstance(value, dt.datetime):
        return value
    if isinstance(value, dt.date):
        return dt.datetime.combine(value, dt.time())
    text = value.strip()
    try:
        return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        pass
    day = re.split(r"[ T,]+(?=\d{1,2}:)", text)[0].strip()
    for pattern in _DATE_FORMATS:
        try:
            return dt.datetime.strptime(day, pattern)
        except ValueError:
            continue
    raise ValueError("date")


def parse_number(value: Cell, field: str) -> Decimal | None:
    """None for an empty cell. Accepts "1,23,456.50" and "₹ 12"."""
    text = str(value).replace(",", "").replace("₹", "").strip()
    if text in ("", "-", "--"):
        return None
    try:
        number = Decimal(text)
    except InvalidOperation:
        raise ValueError(field) from None
    if not number.is_finite():
        raise ValueError(field)
    return number


def parse_side(value: Cell) -> str:
    side = str(value).strip().lower()
    if side in ("buy", "b", "bought"):
        return "buy"
    if side in ("sell", "s", "sold"):
        return "sell"
    raise ValueError("side")
