"""Holdings statements (Groww layout): what is owned on one date, with no transactions.

The holder's name, mobile number, PAN and client code are never read.
"""

import datetime as dt
import re
from decimal import ROUND_HALF_UP, Decimal

from pydantic import ValidationError

from app.agents.extractors.tabular import Cell, Table, get, make_table, normalise, parse_number
from app.db.models import AssetClass
from app.schemas.ledger import (
    DocType,
    Extraction,
    ExtractionError,
    HoldingStatementData,
    StatementHolding,
)
from app.services.masking import last4

# Field -> header spellings, after `normalise`. Every field in REQUIRED must be present.
_COLUMNS = {
    DocType.STOCK_HOLDINGS: {
        "name": "stock_name",
        "isin": "isin",
        "units": "quantity",
        "avg_cost": "average_buy_price",
        "invested": "buy_value",
        "price": "closing_price",
        "value": "closing_value",
    },
    DocType.MF_HOLDINGS: {
        "name": "scheme_name",
        "amc": "amc",
        "category": "category",
        "sub_category": "sub_category",
        "folio": "folio_no",
        "platform": "source",
        "units": "units",
        "invested": "invested_value",
        "value": "current_value",
        "xirr": "xirr",
    },
}
_REQUIRED = {
    DocType.STOCK_HOLDINGS: ("name", "isin", "units", "invested", "price", "value"),
    DocType.MF_HOLDINGS: ("name", "units", "invested", "value"),
}
_AS_ON = re.compile(r"as\s+on\s+(\d{4}-\d{2}-\d{2}|\d{2}-\d{2}-\d{4})", re.I)
_PAISA = Decimal("0.01")
_PRICE = Decimal("0.000001")


def find_holdings_table(sheets: list[list[list[Cell]]]) -> tuple[DocType, Table, list] | None:
    """(type, table, the rows above it) for a recognised holdings statement."""
    for rows in sheets:
        for index, row in enumerate(rows[:40]):
            headers = [normalise(c) if isinstance(c, str) else "" for c in row]
            for doc_type, names in _COLUMNS.items():
                if all(names[f] in headers for f in _REQUIRED[doc_type]):
                    columns = {f: headers.index(h) for f, h in names.items() if h in headers}
                    return doc_type, make_table(rows, index, columns), rows[:index]
    return None


def _round(value: Decimal, quantum: Decimal = _PAISA) -> Decimal:
    return value.quantize(quantum, rounding=ROUND_HALF_UP)


def _number(table: Table, row: list[Cell], field: str) -> Decimal:
    value = parse_number(get(table, row, field), field)
    if value is None:
        raise ValueError(field)
    return value


def _rate(value: Cell) -> Decimal | None:
    """ "16.53%" -> 0.1653."""
    number = parse_number(str(value).replace("%", ""), "xirr")
    return None if number is None else number / 100


def _summary_value(preamble: list[list[Cell]], label: str) -> str | None:
    """The figure next to a summary label, either to its right or below it."""
    for index, row in enumerate(preamble):
        for column, cell in enumerate(row):
            if not isinstance(cell, str) or normalise(cell) != label:
                continue
            right = str(row[column + 1]) if column + 1 < len(row) else ""
            below = preamble[index + 1] if index + 1 < len(preamble) else []
            under = str(below[column]) if column < len(below) else ""
            for candidate in (right, under):
                if re.match(r"^-?[\d,]+(\.\d+)?%?$", candidate):
                    return candidate
    return None


def _statement_date(preamble: list[list[Cell]]) -> dt.date:
    for row in preamble:
        for cell in row:
            found = _AS_ON.search(cell) if isinstance(cell, str) else None
            if found:
                text = found.group(1)
                pattern = "%Y-%m-%d" if text[4] == "-" else "%d-%m-%Y"
                return dt.datetime.strptime(text, pattern).date()
    raise ExtractionError("The statement does not say which date the holdings are as on.")


def _category(doc_type: DocType, name: str, isin: str, printed: str) -> str:
    if doc_type == DocType.MF_HOLDINGS:
        known = {"equity": "Equity", "debt": "Debt", "commodities": "Commodities"}
        return known.get(printed.lower(), "Other")
    # Exchange-traded funds have INF ISINs; gold and silver ones are not equity.
    if isin.startswith("INF") and re.search(r"gold|silver", name, re.I):
        return "Commodities"
    return "Equity"


def _holding(doc_type: DocType, table: Table, row: list[Cell]) -> StatementHolding:
    name = str(get(table, row, "name"))
    isin = str(get(table, row, "isin")).upper() or None
    units = _round(_number(table, row, "units"), _PRICE)
    invested = _round(_number(table, row, "invested"))
    value = _round(_number(table, row, "value"))
    if units <= 0:
        raise ValueError("units")

    if doc_type == DocType.STOCK_HOLDINGS:
        price = _number(table, row, "price")
        if abs(units * price - value) > max(Decimal(1), value / 200):
            raise ValueError("value")  # not quantity x price: the columns may be wrong
    else:
        price = _round(value / units, _PRICE)
    avg_cost = parse_number(get(table, row, "avg_cost"), "avg_cost")

    return StatementHolding(
        asset_class=(
            AssetClass.STOCK if doc_type == DocType.STOCK_HOLDINGS else AssetClass.MUTUAL_FUND
        ),
        symbol_or_isin=isin or name[:64],
        name=name[:255],
        category=_category(doc_type, name, isin or "", str(get(table, row, "category"))),
        sub_category=str(get(table, row, "sub_category")) or None,
        amc=str(get(table, row, "amc")) or None,
        platform=str(get(table, row, "platform")) or None,
        folio_last4=last4(str(get(table, row, "folio"))),
        units=units,
        avg_cost=avg_cost if avg_cost is not None else _round(invested / units, _PRICE),
        invested=invested,
        price=price,
        value=value,
        reported_xirr=_rate(get(table, row, "xirr")),
    )


def extract_holdings(sheets: list[list[list[Cell]]]) -> Extraction:
    found = find_holdings_table(sheets)
    if found is None:
        raise ExtractionError("The holdings table was not found in this file.")
    doc_type, table, preamble = found

    holdings = []
    for number, row in table.rows:
        try:
            holdings.append(_holding(doc_type, table, row))
        except ValidationError as error:
            field = error.errors()[0]["loc"][0]
            raise ExtractionError(f"Row {number}: invalid '{field}'.") from None
        except ValueError as error:
            raise ExtractionError(f"Row {number}: invalid or missing '{error}'.") from None
    if not holdings:
        raise ExtractionError("No holdings were found.")

    # Self-check: the rows must add up to the totals printed above the table.
    labels = (
        ("invested_value", "closing_value")
        if doc_type == DocType.STOCK_HOLDINGS
        else ("total_investments", "current_portfolio_value")
    )
    totals = [sum((h.invested for h in holdings), Decimal(0))]
    totals.append(sum((h.value for h in holdings), Decimal(0)))
    for label, total in zip(labels, totals, strict=True):
        printed = _summary_value(preamble, label)
        if printed is None or abs(parse_number(printed, label) - total) > 1:
            raise ExtractionError(
                f"The rows do not add up to the '{label.replace('_', ' ')}' on the statement."
            )

    printed_xirr = _summary_value(preamble, "xirr")
    return Extraction(
        statement=HoldingStatementData(
            asset_class=holdings[0].asset_class,
            as_of=_statement_date(preamble),
            invested=totals[0],
            value=totals[1],
            reported_xirr=_rate(printed_xirr) if printed_xirr else None,
            holdings=holdings,
        )
    )
