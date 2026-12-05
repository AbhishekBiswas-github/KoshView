"""Classifier and extractors, on synthetic statements."""

import datetime as dt
import io
from decimal import Decimal
from types import SimpleNamespace

import openpyxl
import pytest

from app.agents import llm
from app.agents.classifier import classify
from app.agents.extractors.broker import extract_stock_trades
from app.agents.extractors.cas import extract_cas
from app.agents.extractors.crypto import extract_crypto_trades
from app.config import Settings
from app.schemas.ledger import DocType, ExtractionError, TxnType
from tests import samples


def test_stock_tradebook_csv() -> None:
    found = classify(samples.STOCK_CSV)
    assert found.doc_type == DocType.STOCK_TRADEBOOK

    result = extract_stock_trades(found.table)
    assert [e.txn_type for e in result.entries] == [TxnType.BUY, TxnType.BUY, TxnType.SELL]
    assert result.entries[2].amount == Decimal("4500.00")
    assert result.instruments[0].quote_symbol == "SAMPLECO.NS"


def test_excel_tradebook_with_preamble_and_other_segments() -> None:
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["Client ID", "XX0000"])
    sheet.append([])
    sheet.append(["Symbol", "ISIN", "Trade Date", "Segment", "Trade Type", "Quantity", "Price"])
    sheet.append(["SAMPLECO", "INE000A01001", dt.datetime(2024, 1, 10), "EQ", "buy", 3, 1520.35])
    sheet.append(["SAMPLEFUT", "", dt.datetime(2024, 1, 11), "FO", "buy", 1, 5])
    buffer = io.BytesIO()
    book.save(buffer)

    result = extract_stock_trades(classify(buffer.getvalue()).table)

    assert len(result.entries) == 1
    assert result.entries[0].price == Decimal("1520.35")
    assert result.entries[0].amount == Decimal("4561.05")
    assert "Skipped 1" in result.warnings[0]


def test_bad_row_is_reported_without_its_values() -> None:
    broken = samples.STOCK_CSV.replace(b"2024-06-10", b"SECRET-VALUE")
    with pytest.raises(ExtractionError, match="Row 3: .*'date'") as excinfo:
        extract_stock_trades(classify(broken).table)
    assert "SECRET" not in str(excinfo.value)


def test_crypto_fees_and_day_first_dates() -> None:
    found = classify(samples.CRYPTO_CSV)
    assert found.doc_type == DocType.CRYPTO_TRADES

    btc, eth = extract_crypto_trades(found.table).entries
    assert (btc.symbol_or_isin, btc.units, btc.fees) == ("BTC", Decimal("0.499"), Decimal(0))
    assert (eth.date, eth.units, eth.fees) == (dt.date(2025, 5, 5), Decimal(2), Decimal("100.00"))


def test_crypto_priced_in_usdt_is_refused() -> None:
    content = samples.CRYPTO_CSV.replace(b"BTC/INR", b"BTC/USDT")
    with pytest.raises(ExtractionError, match="USDT"):
        extract_crypto_trades(classify(content).table)


def test_unknown_columns_stay_unclassified_without_an_api_key() -> None:
    assert classify(b"a,b,c,d,e\n1,2,3,4,5\n").doc_type is None


def test_llm_maps_headers_and_sees_no_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    content = b"Naam,Din,Kharid/Bikri,Sankhya,Bhav PAN ABCDE1234F\nSECRETCO,2024-01-10,buy,2,50\n"
    mapping = llm.ColumnMapping(
        doc_type="stock_tradebook",
        columns=[
            llm.FieldColumn(field=name, column=index)
            for index, name in enumerate(["symbol", "date", "side", "quantity", "price"])
        ],
    )
    sent: dict = {}

    def parse(**kwargs: object) -> SimpleNamespace:
        sent.update(kwargs)
        return SimpleNamespace(stop_reason="end_turn", parsed_output=mapping)

    fake = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=parse)))
    monkeypatch.setattr(llm.anthropic, "Anthropic", lambda **_: fake)
    monkeypatch.setattr(
        llm, "get_settings", lambda: Settings(_env_file=None, anthropic_api_key="test-key")
    )

    result = extract_stock_trades(classify(content).table)

    assert result.entries[0].amount == Decimal("100.00")
    prompt = sent["messages"][0]["content"]
    assert "Sankhya" in prompt
    assert "SECRETCO" not in prompt and "ABCDE1234F" not in prompt


def test_cas_transactions_charges_and_reversal() -> None:
    data = samples.cas(
        [
            samples.txn("2024-01-05", "PURCHASE", "1000", "100"),
            samples.txn("2024-01-05", "STAMP_DUTY_TAX", "0.05"),
            samples.txn("2024-02-05", "PURCHASE_SIP", "500", "50"),
            samples.txn("2024-02-08", "REVERSAL", "-500", "-50"),
            samples.txn("2024-06-05", "REDEMPTION", "-300", "-30"),
            samples.txn("2024-06-05", "STT_TAX", "0.10"),
            samples.txn("2024-07-05", "DIVIDEND_PAYOUT", "20"),
            samples.txn("2024-07-05", "TDS_TAX", "2"),
        ],
        close="70",
    )

    result = extract_cas(data)

    purchase, redemption, dividend = result.entries
    assert (purchase.amount, purchase.fees) == (Decimal("1000.00"), Decimal("0.05"))
    assert (redemption.units, redemption.fees) == (Decimal(30), Decimal("0.10"))
    assert (dividend.units, dividend.tds) == (None, Decimal("2.00"))
    assert purchase.account_last4 == "3456"
    assert result.instruments[0].category == "Equity"


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (samples.cas([], "0", cas_type="SUMMARY"), "summary"),
        (samples.cas([], "0", parse_warnings=["row lost"]), "reliably"),
        (samples.cas([samples.txn("2024-01-05", "GIFT_IN", "1", "1")], "1"), "GIFT_IN"),
    ],
)
def test_cas_that_cannot_be_trusted_is_refused(data: object, message: str) -> None:
    with pytest.raises(ExtractionError, match=message):
        extract_cas(data)
