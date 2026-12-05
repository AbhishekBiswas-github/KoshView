"""Every test gets its own SQLite file and no LLM access."""

from collections.abc import Iterator
from pathlib import Path

import pytest
import streamlit as st

from app.config import Settings, get_settings
from app.db.session import get_engine


@pytest.fixture(autouse=True)
def temp_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'db' / 'test.db').as_posix()}")
    get_settings.cache_clear()
    get_engine.cache_clear()
    st.cache_resource.clear()  # the app caches "database is ready"
    yield
    get_engine().dispose()
    get_settings.cache_clear()
    get_engine.cache_clear()


@pytest.fixture(autouse=True)
def no_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    """A key in the developer's .env must never be used by the tests."""
    monkeypatch.setattr(
        "app.agents.llm.get_settings", lambda: Settings(_env_file=None, anthropic_api_key=None)
    )
