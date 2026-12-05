"""Ingestion into the ledger, holdings, XIRR and prices."""

import datetime as dt
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import graph
from app.db.models import Document, DocumentStatus, Price, Transaction
from app.db.session import get_engine, init_db
from app.services import prices
from app.services.portfolio import summarise
from app.services.xirr import xirr
from tests import samples

TODAY = dt.date(2025, 6, 1)


@pytest.fixture(autouse=True)
def database() -> None:
    init_db()


def _count(model: type) -> int:
    with Session(get_engine()) as session:
        return len(session.scalars(select(model)).all())


def test_xirr_matches_the_excel_documentation_example() -> None:
    flows = [
        (dt.date(2008, 1, 1), Decimal(-10000)),
        (dt.date(2008, 3, 1), Decimal(2750)),
        (dt.date(2008, 10, 30), Decimal(4250)),
        (dt.date(2009, 2, 15), Decimal(3250)),
        (dt.date(2009, 4, 1), Decimal(2750)),
    ]
    assert xirr(flows).quantize(Decimal("0.000001")) == Decimal("0.373363")


def test_xirr_needs_money_in_and_out() -> None:
    assert xirr([(TODAY, Decimal(-1))]) is None
    assert xirr([(TODAY, Decimal(-1)), (TODAY, Decimal(2))]) is None


def test_upload_builds_holdings_with_first_in_first_out_cost() -> None:
    result = graph.ingest(samples.STOCK_CSV)
    assert (result.status, result.added) == (DocumentStatus.PROCESSED, 3)

    with Session(get_engine()) as session:
        session.add(
            Price(symbol_or_isin="INE000A01001", date=TODAY, price=Decimal(400), source="test")
        )
        session.commit()
        summary = summarise(session, TODAY)

    holding = summary.holdings[0]
    # 20 bought, the oldest 15 sold: 5 remain from the lot bought at 200.
    assert (holding.units, holding.cost, holding.value) == (5, Decimal(1000), Decimal(2000))
    assert holding.source_doc_ids == [result.document_id]
    assert summary.net_worth == Decimal(2000)
    assert summary.unrealised == Decimal(1000)
    assert summary.allocation == {"Equity": Decimal(2000)}
    assert summary.xirr > 0


def test_same_file_and_overlapping_files_are_not_counted_twice() -> None:
    graph.ingest(samples.STOCK_CSV)

    again = graph.ingest(samples.STOCK_CSV)
    assert again.duplicate_file and again.added == 0

    overlap = graph.ingest(samples.STOCK_CSV_OVERLAP)
    assert (overlap.added, overlap.skipped) == (1, 1)
    assert _count(Transaction) == 4


def test_identical_trades_inside_one_file_are_both_kept() -> None:
    content = b"symbol,isin,trade_date,segment,trade_type,quantity,price\n" + (
        b"SAMPLECO,INE000A01001,2024-01-10,EQ,buy,1,10\n" * 2
    )
    assert graph.ingest(content).added == 2


def test_selling_more_than_bought_is_left_out_of_totals() -> None:
    graph.ingest(
        b"symbol,isin,trade_date,segment,trade_type,quantity,price\n"
        b"SAMPLECO,INE000A01001,2024-01-10,EQ,sell,1,10\n"
    )
    with Session(get_engine()) as session:
        summary = summarise(session, TODAY)
    assert summary.incomplete == ["SAMPLECO"]
    assert summary.net_worth == 0


def test_unrecognised_file_waits_for_review_and_adds_nothing() -> None:
    result = graph.ingest(b"a,b\n1,2\n")
    assert result.status == DocumentStatus.NEEDS_REVIEW
    assert _count(Transaction) == 0
    assert _count(Document) == 1


def test_oversized_value_waits_for_review_instead_of_crashing() -> None:
    content = samples.STOCK_CSV.replace(b"SAMPLECO,INE000A01001", b"X" * 80 + b",")
    result = graph.ingest(content)
    assert result.status == DocumentStatus.NEEDS_REVIEW
    assert "symbol_or_isin" in result.message
    assert _count(Transaction) == 0


def test_unreadable_pdf_fails() -> None:
    result = graph.ingest(b"%PDF-1.7 not really", password="synthetic")
    assert result.status == DocumentStatus.FAILED
    assert "synthetic" not in result.message


def _ingest_cas(monkeypatch: pytest.MonkeyPatch, marker: bytes, data: object) -> graph.IngestResult:
    monkeypatch.setattr(graph, "read_cas", lambda content, password: data)
    return graph.ingest(b"%PDF " + marker)


def test_cas_starting_late_needs_the_earlier_history(monkeypatch: pytest.MonkeyPatch) -> None:
    later = samples.cas(
        [samples.txn("2024-08-05", "PURCHASE", "500", "50")],
        close="150",
        opening="100",
        period_from="01-Aug-2024",
    )
    refused = _ingest_cas(monkeypatch, b"later", later)
    assert refused.status == DocumentStatus.NEEDS_REVIEW
    assert _count(Transaction) == 0

    first = samples.cas([samples.txn("2024-01-05", "PURCHASE", "1000", "100")], close="100")
    assert _ingest_cas(monkeypatch, b"first", first).status == DocumentStatus.PROCESSED

    # With the history in place, the same later statement is accepted.
    accepted = _ingest_cas(monkeypatch, b"later", later)
    assert (accepted.status, accepted.added) == (DocumentStatus.PROCESSED, 1)
    with Session(get_engine()) as session:
        summary = summarise(session, TODAY)
    # Valued at the NAV printed on the statement until prices are refreshed.
    assert summary.net_worth == Decimal(1800)


AMFI = """Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Plan;Option;\
Net Asset Value;Date

Open Ended Schemes(Equity Scheme)
999999;INF000A00001;-;Sample Equity Fund;Direct;Growth;15.5000;30-May-2025
999998;INF000A00002;-;Sample Dormant Fund;Direct;Growth;N.A.;30-May-2025
"""


def test_amfi_file_is_read_by_column_name() -> None:
    quotes = prices.parse_amfi(AMFI)
    assert quotes["INF000A00001"] == prices.Quote(Decimal("15.5000"), dt.date(2025, 5, 30))
    assert quotes["999999"] == quotes["INF000A00001"]
    assert "INF000A00002" not in quotes
    with pytest.raises(ValueError):
        prices.parse_amfi("something else entirely")


def test_refresh_stores_prices_and_reports_gaps(monkeypatch: pytest.MonkeyPatch) -> None:
    graph.ingest(samples.CRYPTO_CSV)
    quote = prices.Quote(Decimal("6000000"), dt.date.today())
    feed = ("coingecko", "CoinGecko", lambda instruments: {"BTC": quote})
    monkeypatch.setitem(prices.FEEDS, prices.AssetClass.CRYPTO, feed)

    with Session(get_engine()) as session:
        report = prices.refresh_prices(session)
        summary = summarise(session)

    assert (report.updated, report.missing) == (1, ["ETH"])
    assert summary.unpriced == ["ETH"]
    assert summary.net_worth == Decimal("2994000.00")


def test_investment_this_financial_year_counts_purchases_only() -> None:
    init_db()
    graph.ingest(samples.CRYPTO_CSV)  # buys in April and May 2025

    with Session(get_engine()) as session:
        during = summarise(session, dt.date(2025, 12, 1))
        after = summarise(session, dt.date(2026, 4, 1))

    assert (during.financial_year, after.financial_year) == ("2025-26", "2026-27")
    assert during.invested_this_year > 0
    assert after.invested_this_year == 0


def test_lists_only_this_financial_years_transactions_newest_first() -> None:
    result = graph.ingest(samples.STOCK_CSV)  # trades in FY 2023-24 and 2024-25
    graph.ingest(samples.CRYPTO_CSV)

    with Session(get_engine()) as session:
        rows = summarise(session, dt.date(2025, 3, 1)).year_transactions

    assert [(r.date, r.txn_type) for r in rows] == [
        (dt.date(2025, 1, 10), "sell"),
        (dt.date(2024, 6, 10), "buy"),
    ]
    assert {r.source_doc_id for r in rows} == {result.document_id}
