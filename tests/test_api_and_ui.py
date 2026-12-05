"""API routes and the two Phase 1 pages."""

from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from app.agents.graph import ingest
from app.config import PROJECT_ROOT
from app.db.session import init_db
from app.main import app
from app.services.auth import create_account
from tests import samples

AUTH = ("tester", "synthetic-pass")


def test_api_requires_login_then_uploads_and_summarises() -> None:
    with TestClient(app) as client:
        create_account(*AUTH)
        assert client.get("/dashboard/summary").status_code == 401
        assert client.get("/ledger/transactions", auth=("tester", "wrong")).status_code == 401
        files = {"file": ("trades.csv", samples.STOCK_CSV)}
        assert client.post("/documents", files=files).status_code == 401

        uploaded = client.post("/documents", files=files, auth=AUTH).json()
        assert (uploaded["status"], uploaded["added"]) == ("processed", 3)
        assert len(client.get("/ledger/transactions", auth=AUTH).json()) == 3
        summary = client.get("/dashboard/summary", auth=AUTH).json()
        assert summary["unpriced"] == ["SAMPLECO"]


def _page(module: str) -> AppTest:
    script = (
        f"import sys\nsys.path.insert(0, {str(PROJECT_ROOT)!r})\n"
        f"from ui.{module} import {module}_page\n{module}_page()\n"
    )
    return AppTest.from_string(script).run(timeout=60)


def test_dashboard_shows_figures_from_the_ledger() -> None:
    init_db()
    empty = _page("dashboard")
    assert not empty.exception
    assert not empty.metric

    ingest(samples.STOCK_CSV)
    page = _page("dashboard")
    assert not page.exception
    assert [m.label for m in page.metric] == [
        "Mutual funds invested",
        "Mutual funds current value",
        "Stocks invested",
        "Stocks current value",
        "Salary (net pay)",
        page.metric[5].label,
    ]
    assert page.metric[5].label.startswith("Invested in FY ")
    assert "SAMPLECO" in page.warning[0].value  # no price yet


def test_documents_page_lists_uploads() -> None:
    init_db()
    ingest(samples.STOCK_CSV)
    page = _page("documents")
    assert not page.exception
    assert page.dataframe[0].value["Type"].tolist() == ["Stock tradebook"]
