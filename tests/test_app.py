"""Database and Streamlit smoke tests against a temporary SQLite file."""

import datetime as dt
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from streamlit import config
from streamlit.testing.v1 import AppTest

from app.config import PROJECT_ROOT
from app.db.models import AssetClass, Document, Transaction, User
from app.db.session import get_engine, init_db
from app.services.auth import (
    authenticate,
    create_account,
    delete_account,
    has_account,
    is_session_active,
    start_session,
)


def _transaction(doc_id: int) -> Transaction:
    return Transaction(
        doc_id=doc_id,
        asset_class=AssetClass.CRYPTO,
        symbol_or_isin="TEST",
        txn_type="buy",
        units=Decimal("12345678901.123456789012345678"),
        amount=Decimal("9999999999999999.99"),
        date=dt.date(2025, 4, 1),
    )


def test_decimals_survive_sqlite_exactly() -> None:
    init_db()
    with Session(get_engine()) as session:
        document = Document(file_hash="0" * 64)
        session.add(document)
        session.flush()
        session.add(_transaction(document.id))
        session.commit()

    with Session(get_engine()) as session:
        stored = session.query(Transaction).one()

    assert stored.units == Decimal("12345678901.123456789012345678")
    assert stored.amount == Decimal("9999999999999999.99")


def test_ledger_row_needs_an_existing_document() -> None:
    init_db()
    with Session(get_engine()) as session:
        session.add(_transaction(doc_id=999))
        with pytest.raises(IntegrityError):
            session.commit()


def _app() -> AppTest:
    return AppTest.from_file(str(PROJECT_ROOT / "ui" / "streamlit_app.py")).run(timeout=60)


def _logged_in_app() -> AppTest:
    app = AppTest.from_file(str(PROJECT_ROOT / "ui" / "streamlit_app.py"))
    init_db()
    app.session_state["login_token"] = start_session()
    return app.run(timeout=60)


def _click(app: AppTest, label: str) -> None:
    next(b for b in app.button if b.label == label).click()
    app.run(timeout=60)


def _submit(app: AppTest, *values: str) -> None:
    for field, value in zip(app.text_input, values, strict=True):
        field.input(value)
    _click(app, "Continue" if len(values) == 2 else "Create account")


def _titles(app: AppTest) -> list[str]:
    return [title.value for title in app.title]


def test_first_run_creates_account_then_logout_and_login() -> None:
    app = _app()
    assert [b.label for b in app.sidebar.button] == ["Log in"]
    assert not app.text_input

    _click(app, "Log in")
    _submit(app, "tester", "synthetic-pass", "different-pass")
    assert app.error[0].value == "The passwords do not match."
    assert not has_account()

    _submit(app, "tester", "synthetic-pass", "synthetic-pass")
    assert not app.exception
    assert _titles(app) == ["Investment Dashboard"]

    _click(app, "Log out")
    assert _titles(app) == ["KoshView"]

    _click(app, "Log in")
    _submit(app, "tester", "wrong-password")
    assert app.error[0].value == "Wrong username or password."
    assert _titles(app) == ["KoshView"]

    _submit(app, "Tester ", "synthetic-pass")
    assert _titles(app) == ["Investment Dashboard"]


def test_account_rules_and_password_storage() -> None:
    init_db()
    with pytest.raises(ValueError, match="at least"):
        create_account("tester", "short")
    create_account("tester", "synthetic-pass")
    with pytest.raises(ValueError, match="already exists"):
        create_account("second", "synthetic-pass")

    with Session(get_engine()) as session:
        stored = session.query(User).one().password_hash
    assert "synthetic-pass" not in stored
    assert authenticate("tester", "synthetic-pass")
    assert not authenticate("second", "synthetic-pass")

    delete_account()
    assert not authenticate("tester", "synthetic-pass")


def test_account_reset_logs_out_open_tabs() -> None:
    app = _logged_in_app()
    token = app.session_state["login_token"]
    assert is_session_active(token)

    delete_account()
    app.run(timeout=60)

    assert not is_session_active(token)
    assert _titles(app) == ["KoshView"]


def test_streamlit_app_renders() -> None:
    app = _logged_in_app()

    assert not app.exception
    assert _titles(app) == ["Investment Dashboard"]
    assert [b.label for b in app.sidebar.button] == ["Log out"]


def test_dark_mode_toggle_switches_theme() -> None:
    app = _logged_in_app()
    original = config.get_option("theme.base")
    try:
        app.toggle[0].set_value(True).run(timeout=60)
        assert config.get_option("theme.base") == "dark"
        app.toggle[0].set_value(False).run(timeout=60)
        assert config.get_option("theme.base") == "light"
    finally:
        config.set_option("theme.base", original)
