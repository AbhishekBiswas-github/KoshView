"""Streamlit entry point: `uv run streamlit run ui/streamlit_app.py`."""

import sys
from pathlib import Path

import streamlit as st
from streamlit import config

# Streamlit puts only this file's folder on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.session import init_db  # noqa: E402
from ui.auth import (  # noqa: E402
    is_logged_in,
    login_screen,
    remember_login,
    sidebar_account,
)
from ui.dashboard import dashboard_page  # noqa: E402
from ui.documents import documents_page  # noqa: E402
from ui.theme import theme_toggle  # noqa: E402

BRAND = "KoshView"
ASSETS = Path(__file__).resolve().parent / "assets"
LOGO = str(ASSETS / "logo.svg")

DISCLAIMER = (
    "This tool assists with organising financial data and preparing tax information. "
    "It does not constitute tax or investment advice. Verify all figures before filing, "
    "or consult a qualified Chartered Accountant."
)


@st.cache_resource
def _prepare_database() -> None:
    init_db()


def _itr() -> None:
    st.title("ITR Preparation", anchor=False)
    st.info("Tax computation arrives in Phase 2, and the ITR tab in Phase 3.")


def _welcome() -> None:
    st.title(BRAND, anchor=False)
    st.caption("Your investments and income tax return, in one place.")


def main() -> None:
    st.set_page_config(
        page_title=BRAND, page_icon=LOGO, layout="wide", initial_sidebar_state="expanded"
    )
    _prepare_database()
    theme = "dark" if config.get_option("theme.base") == "dark" else "light"
    st.logo(str(ASSETS / f"wordmark_{theme}.svg"), size="large", icon_image=LOGO)

    logged_in = is_logged_in()
    # The pages are registered even when logged out, so a reload keeps the current
    # address. They are hidden and never run until the user logs in.
    page = st.navigation(
        [
            st.Page(
                dashboard_page,
                title="Investment Dashboard",
                icon=":material/monitoring:",
                url_path="dashboard",
                default=True,
            ),
            st.Page(_itr, title="ITR", icon=":material/receipt_long:", url_path="itr"),
            st.Page(
                documents_page,
                title="Documents & Review",
                icon=":material/folder_open:",
                url_path="documents",
            ),
        ],
        position="sidebar" if logged_in else "hidden",
    )

    with st.sidebar:
        sidebar_account()
        st.divider()
        theme_toggle()

    if logged_in:
        page.run()
    else:
        _welcome()
        login_screen()

    st.divider()
    st.caption(DISCLAIMER)
    if logged_in:
        remember_login()


main()
