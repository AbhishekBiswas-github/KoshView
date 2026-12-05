"""Mutual fund CAS extractor (CAMS / KFintech detailed statements).

`casparser` reads the PDF locally; nothing is sent anywhere. This module turns its
output into ledger entries and refuses anything it cannot account for exactly.
"""

import datetime as dt
import io
from decimal import Decimal

import casparser
from casparser.exceptions import IncorrectPasswordError
from casparser.types import CASData, Scheme
from pydantic import ValidationError

from app.db.models import AssetClass
from app.schemas.ledger import (
    Extraction,
    ExtractionError,
    InstrumentInfo,
    LedgerEntry,
    OpeningBalance,
    StatementPrice,
    TxnType,
    UnreadableDocument,
)
from app.schemas.mf import MFTransaction, MFTransactionType
from app.services.masking import last4

_UNIT_TOLERANCE = Decimal("0.001")
_PAISA = Decimal("0.01")

_TYPES = {
    "PURCHASE": MFTransactionType.PURCHASE,
    "PURCHASE_SIP": MFTransactionType.SIP,
    "REDEMPTION": MFTransactionType.REDEMPTION,
    "SWITCH_IN": MFTransactionType.SWITCH_IN,
    "SWITCH_IN_MERGER": MFTransactionType.SWITCH_IN,
    "SWITCH_OUT": MFTransactionType.SWITCH_OUT,
    "SWITCH_OUT_MERGER": MFTransactionType.SWITCH_OUT,
    "DIVIDEND_PAYOUT": MFTransactionType.DIVIDEND_PAYOUT,
    "DIVIDEND_REINVEST": MFTransactionType.DIVIDEND_REINVEST,
}
_INFLOWS = {MFTransactionType.PURCHASE, MFTransactionType.SIP, MFTransactionType.SWITCH_IN}
_OUTFLOWS = {MFTransactionType.REDEMPTION, MFTransactionType.SWITCH_OUT}
# Which transactions each separate charge row can belong to.
_CHARGES = {
    "STAMP_DUTY_TAX": ("stamp_duty", _INFLOWS | {MFTransactionType.DIVIDEND_REINVEST}),
    "STT_TAX": ("stt", _OUTFLOWS),
    "TDS_TAX": ("tds", _OUTFLOWS | {MFTransactionType.DIVIDEND_PAYOUT}),
}


def read_cas(content: bytes, password: str) -> CASData:
    """Open the PDF. The password is used here only and never kept."""
    try:
        data = casparser.read_cas_pdf(io.BytesIO(content), password)
    except IncorrectPasswordError:
        raise UnreadableDocument("Wrong or missing PDF password.") from None
    except Exception as error:  # the parser raises many types on unexpected PDFs
        # Its message can quote statement text, so report only the type.
        raise UnreadableDocument(
            f"This PDF could not be read as a CAMS/KFintech CAS ({type(error).__name__})."
        ) from None
    if not isinstance(data, CASData):
        raise UnreadableDocument(
            "This is a depository (NSDL/CDSL) statement, which lists holdings but not "
            "transactions. Upload a CAMS/KFintech detailed CAS."
        )
    return data


def _name(value: object) -> str:
    return str(getattr(value, "value", value))


def _date(value: dt.date | str) -> dt.date:
    if isinstance(value, dt.date):
        return value
    for pattern in ("%Y-%m-%d", "%d-%b-%Y", "%d-%B-%Y"):
        try:
            return dt.datetime.strptime(value.strip(), pattern).date()
        except ValueError:
            continue
    raise ExtractionError("A date on the statement is in an unknown format.")


def _money(value: Decimal | None) -> Decimal:
    return abs(value or Decimal(0)).quantize(_PAISA)


def _transactions(scheme: Scheme, folio: str, amc: str) -> list[tuple[MFTransaction, Decimal]]:
    """(transaction, TDS) pairs, with reversals removed and charges attached."""
    rows: list[dict] = []
    charges: list[tuple[str, dt.date, Decimal]] = []

    for txn in scheme.transactions:
        kind = _name(txn.type)
        if kind in _CHARGES:
            charges.append((kind, _date(txn.date), _money(txn.amount)))
        elif kind == "REVERSAL":
            _reverse(rows, abs(txn.units or Decimal(0)))
        elif kind == "MISC" and not txn.units:
            continue  # notes such as a change of address
        elif kind in _TYPES:
            mf_type = _TYPES[kind]
            units = abs(txn.units) if txn.units else None
            if units is None and mf_type != MFTransactionType.DIVIDEND_PAYOUT:
                raise ExtractionError(f"A {mf_type.value} on the statement has no units.")
            rows.append(
                {
                    "scheme_name": scheme.scheme,
                    "amc": amc,
                    "isin": scheme.isin or None,
                    "folio_last4": last4(folio),
                    "txn_type": mf_type,
                    "txn_date": _date(txn.date),
                    "units": units,
                    "nav": txn.nav,
                    "amount": _money(txn.amount),
                    "stamp_duty": Decimal(0),
                    "stt": Decimal(0),
                    "tds": Decimal(0),
                }
            )
        else:
            raise ExtractionError(
                f"The statement has a '{kind}' transaction, which is not supported yet."
            )

    for kind, date, amount in charges:
        field, wanted = _CHARGES[kind]
        # A charge on a reversed purchase has nothing left to attach to.
        for row in rows:
            if row["txn_date"] == date and row["txn_type"] in wanted:
                row[field] += amount
                break

    result = []
    try:
        for row in rows:
            tds = row.pop("tds")
            result.append((MFTransaction(**row), tds))
    except ValidationError as error:
        field = error.errors()[0]["loc"][0]
        raise ExtractionError(f"A transaction has an invalid '{field}' value.") from None
    return result


def _reverse(rows: list[dict], units: Decimal) -> None:
    """Drop the latest purchase that a reversal (bounced payment) cancels."""
    for index in range(len(rows) - 1, -1, -1):
        row = rows[index]
        if row["txn_type"] in _INFLOWS and abs(row["units"] - units) <= _UNIT_TOLERANCE:
            del rows[index]
            return
    raise ExtractionError("A reversal on the statement does not match any earlier purchase.")


def extract_cas(data: CASData) -> Extraction:
    if _name(data.cas_type) != "DETAILED":
        raise ExtractionError(
            "This is a summary CAS. Request a detailed CAS (with transactions) instead."
        )
    if data.parse_warnings:
        raise ExtractionError(
            "Some rows of this statement could not be read reliably, so nothing was added."
        )

    period_start = _date(data.statement_period.from_)
    result = Extraction()
    for folio in data.folios:
        for scheme in folio.schemes:
            _extract_scheme(result, scheme, folio.folio, folio.amc, period_start)
    if not result.entries and not result.opening_balances:
        raise ExtractionError("No mutual fund transactions were found in this statement.")
    return result


def _symbol(scheme: Scheme) -> str:
    if scheme.isin:
        return scheme.isin
    return f"AMFI:{scheme.amfi}" if scheme.amfi else f"RTA:{scheme.rta_code}"


def _extract_scheme(
    result: Extraction, scheme: Scheme, folio: str, amc: str, period_start: dt.date
) -> None:
    if abs(scheme.close - scheme.close_calculated) > _UNIT_TOLERANCE:
        raise ExtractionError(
            "A scheme's transactions do not add up to its closing balance, so nothing was added."
        )
    if not scheme.transactions and not scheme.open and not scheme.close:
        return

    symbol = _symbol(scheme)
    category = {"EQUITY": "Equity", "DEBT": "Debt"}.get((scheme.type or "").upper(), "Other")
    result.instruments.append(
        InstrumentInfo(
            asset_class=AssetClass.MUTUAL_FUND,
            symbol_or_isin=symbol,
            name=scheme.scheme[:255],
            quote_symbol=scheme.amfi or None,
            category=category,
        )
    )
    if scheme.open:
        result.opening_balances.append(
            OpeningBalance(
                symbol_or_isin=symbol,
                account_last4=last4(folio),
                before=period_start,
                units=scheme.open,
            )
        )
    result.prices.append(
        StatementPrice(
            symbol_or_isin=symbol, date=_date(scheme.valuation.date), price=scheme.valuation.nav
        )
    )

    for txn, tds in _transactions(scheme, folio, amc):
        result.entries.append(
            LedgerEntry(
                asset_class=AssetClass.MUTUAL_FUND,
                symbol_or_isin=symbol,
                txn_type=TxnType(txn.txn_type.value),
                date=txn.txn_date,
                units=txn.units,
                price=txn.nav,
                amount=txn.amount,
                fees=txn.stamp_duty + txn.stt,
                tds=tds,
                account_last4=txn.folio_last4,
            )
        )
