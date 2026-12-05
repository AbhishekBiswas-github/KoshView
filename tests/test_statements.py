"""Holdings statements and salary slips, with invented names and figures."""

import datetime as dt
import io
from decimal import Decimal

import openpyxl
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from streamlit.testing.v1 import AppTest

from app.agents.graph import ingest
from app.config import PROJECT_ROOT
from app.db.models import DocumentStatus, ReportedHolding, SalaryComponent, Transaction
from app.db.session import get_engine, init_db
from app.schemas.ledger import DocType
from app.services.portfolio import summarise
from tests import samples

SLIP = [
    "Sample Technologies Private Ltd",
    "Payslip for the month of Nov 2026",
    "Mr. Test Person",
    "Earnings Amount",
    "Basic 40,000",
    "House Rent Allowance 20,000",
    "Conveyance Allowance 5,000",
    "Special Allowance 3,000",
    "Shift Bonus 2,000",
    ".",
    "(A) Total Earnings 70,000",
    "Deductions Amount",
    "Provident Fund-Employee Contribution 4,800",
    "TDS 0",
    ".",
    "(B) Total Deduction 4,800",
    "Net Salary = (A) - (B) 65,200",
]


@pytest.fixture(autouse=True)
def database() -> None:
    init_db()


def _pdf(lines: list[str]) -> bytes:
    """A minimal one-page text PDF."""
    escaped = (t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for t in lines)
    body = "BT /F1 10 Tf 50 800 Td 14 TL " + " ".join(f"({t}) Tj T*" for t in escaped) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(body)} >>\nstream\n{body}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = "%PDF-1.4\n", []
    for number, content in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{content}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    out += "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF"
    return out.encode("latin-1")


def _xlsx(rows: list[list]) -> bytes:
    book = openpyxl.Workbook()
    for row in rows:
        book.active.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def _stock_file(as_of: str = "04-12-2026", invested: float = 1130.0) -> bytes:
    return _xlsx(
        [
            ["Name", "Test Person"],
            [f"Holdings statement for stocks as on {as_of}"],
            ["Invested Value", invested],
            ["Closing Value", 1500.0],
            [],
            [
                "Stock Name",
                "ISIN",
                "Quantity",
                "Average buy price",
                "Buy value",
                "Closing price",
                "Closing value",
                "Unrealised P&L",
            ],
            ["SAMPLECO LTD", "INE000A01001", 5.0, 200.0, 1000.0, 240.0, 1200.0, 200.0],
            ["SAMPLE GOLD ETF", "INF000A01002", 10.0, 13.0, 130.0, 30.0, 300.0, 170.0],
        ]
    )


def _fund_file() -> bytes:
    header = ["Scheme Name", "AMC", "Category", "Sub-category", "Folio No.", "Source"]
    fund = ["Sample Fund Direct Growth", "Sample AMC", "Equity", "ELSS"]
    return _xlsx(
        [
            ["PAN", "ABCDE1234F"],
            ["Total Investments", "Current Portfolio Value", "Profit/Loss", "XIRR"],
            ["300.00", "330.00", "30.00", "3.09%"],
            ["HOLDINGS AS ON 2026-12-05"],
            header + ["Units", "Invested Value", "Current Value", "Returns", "XIRR"],
            [],
            # The same scheme in two folios stays as two rows. Floats carry noise.
            fund + ["11111111", "Groww", 10.000000000000002, "100.00", "110.00", 10, "16.53%"],
            fund + ["22222222", "Groww", 20.0, "200.00", "220.00", 20, "-6.65%"],
        ]
    )


def test_holdings_statements_drive_the_dashboard_numbers() -> None:
    stocks = ingest(_stock_file())
    funds = ingest(_fund_file())
    assert (stocks.doc_type, stocks.added) == (DocType.STOCK_HOLDINGS, 2)
    assert (funds.doc_type, funds.added) == (DocType.MF_HOLDINGS, 2)

    with Session(get_engine()) as session:
        summary = summarise(session)
        folios = session.scalars(select(ReportedHolding.folio_last4)).all()

    assert (summary.invested, summary.net_worth) == (Decimal(1430), Decimal(1830))
    assert summary.allocation == {"Equity": Decimal(1530), "Commodities": Decimal(300)}
    assert summary.xirr is None
    assert summary.mutual_fund_gain == Decimal("0.1")
    assert summary.fund_houses == {"Sample AMC": Decimal(330)}
    assert summary.cap_categories == {"ELSS": Decimal(330)}
    assert list(summary.reported_xirr.values()) == [Decimal("0.0309")]
    assert sorted(f for f in folios if f) == ["1111", "2222"]
    # Both classes are only known from the later date.
    assert [(p.date, p.value) for p in summary.history] == [(dt.date(2026, 12, 5), 1830)]


def test_newer_statement_replaces_and_transactions_are_not_double_counted() -> None:
    ingest(samples.STOCK_CSV)
    ingest(_stock_file())
    again = ingest(_stock_file(as_of="04-12-2026", invested=1130.4))  # different bytes
    assert "Replaced" in again.message

    with Session(get_engine()) as session:
        summary = summarise(session)

    assert len(summary.holdings) == 2
    assert summary.net_worth == Decimal(1500)
    assert [c.value for c in summary.superseded] == ["stock"]


def test_statement_whose_rows_do_not_add_up_is_held_for_review() -> None:
    result = ingest(_stock_file(invested=9999.0))
    assert result.status == DocumentStatus.NEEDS_REVIEW
    assert "do not add up" in result.message


def test_salary_slip_pdf_is_read_and_replaced_by_month() -> None:
    first = ingest(_pdf(SLIP))
    assert (first.status, first.doc_type) == (DocumentStatus.PROCESSED, DocType.SALARY_SLIP)

    second = ingest(_pdf([*SLIP, "Reissued"]))
    assert "Replaced" in second.message

    with Session(get_engine()) as session:
        slip = session.scalars(select(SalaryComponent)).one()
    assert (slip.month, slip.doc_id) == (dt.date(2026, 11, 1), second.document_id)
    assert (slip.basic, slip.conveyance_allowance, slip.pf) == (40000, 5000, 4800)
    assert (slip.gross, slip.net_pay, slip.other_earnings) == (70000, 65200, 2000)
    assert slip.other_lines[0]["label"] == "Shift Bonus"


def test_salary_slip_with_wrong_total_is_held_for_review() -> None:
    lines = [t.replace("Basic 40,000", "Basic 41,000") for t in SLIP]
    result = ingest(_pdf(lines))
    assert result.status == DocumentStatus.NEEDS_REVIEW
    assert "add up" in result.message


def test_dashboard_renders_statements_and_salary() -> None:
    for content in (_stock_file(), _fund_file(), _pdf(SLIP)):
        ingest(content)
    script = (
        f"import sys\nsys.path.insert(0, {str(PROJECT_ROOT)!r})\n"
        "from ui.dashboard import dashboard_page\ndashboard_page()\n"
    )
    page = AppTest.from_string(script).run(timeout=60)

    assert not page.exception
    assert [m.value for m in page.metric] == ["₹300", "₹330", "₹1,130", "₹1,500", "₹65,200", "—"]
    assert [h.value for h in page.subheader][-3:] == ["Mutual funds", "Stocks", "Salary slips"]
    assert page.metric[1].delta == "10.00%"
    assert page.metric[3].delta == "32.74%"
    titles = [h.value for h in page.subheader]
    assert titles[:3] == ["Asset allocation", "Funds by fund house", "Funds by cap category"]


def test_mutual_fund_transaction_history_keeps_identical_purchases() -> None:
    header = ["Scheme Name", "Transaction Type", "Units", "NAV", "Amount", "Date"]
    buy = ["Sample Fund Direct Growth", "PURCHASE", "10", "100", "1,000", "06 Apr 2026"]
    sell = ["Sample Fund Direct Growth", "REDEEM", "5", "110", "550", "09 Apr 2026"]
    result = ingest(_xlsx([["PAN", "ABCDE1234F"], header, [], buy, buy, sell]))

    assert (result.doc_type, result.added) == (DocType.MF_TRANSACTIONS, 3)
    with Session(get_engine()) as session:
        summary = summarise(session, today=dt.date(2026, 12, 5))
    assert summary.invested_this_year == Decimal(2000)


def test_stock_order_history_without_a_price_column() -> None:
    header = ["Symbol", "ISIN", "Type", "Quantity", "Value", "Execution date and time"]
    rows = [
        ["SAMPLECO", "INE000A01001", "BUY", 2.0, 251.26, "15-04-2026 12:12 PM", "Executed"],
        ["SAMPLECO", "INE000A01001", "BUY", 1.0, 100.0, "16-04-2026 12:12 PM", "Cancelled"],
    ]
    result = ingest(_xlsx([header + ["Order status"], *rows]))

    assert (result.doc_type, result.added) == (DocType.STOCK_TRADEBOOK, 1)
    assert "not executed" in result.message
    with Session(get_engine()) as session:
        trade = session.scalars(select(Transaction)).one()
    assert (trade.price, trade.amount) == (Decimal("125.63"), Decimal("251.26"))


def test_upload_table_lists_only_files_that_were_added() -> None:
    ingest(_stock_file())
    assert ingest(_stock_file(invested=9999.0)).status == DocumentStatus.NEEDS_REVIEW
    script = (
        f"import sys\nsys.path.insert(0, {str(PROJECT_ROOT)!r})\n"
        "from ui.documents import documents_page\ndocuments_page()\n"
    )
    page = AppTest.from_string(script).run(timeout=60)

    assert not page.exception
    assert page.dataframe[0].value["Type"].tolist() == ["Stock holdings (Excel)"]
    assert [s.label for s in page.selectbox] == ["Document type"]

    page.button[0].click().run(timeout=60)  # no file chosen
    assert page.toast[0].value == "Choose a file to upload."
