"""Login screen and sidebar account button.

The login lives in the Streamlit session, so reloading the page asks for it again.
"""

import streamlit as st

from app.services import auth

_KEY = "authenticated"
_SHOW_FORM = "show_login_form"


def _create_account_form() -> None:
    st.subheader("Create your account", anchor=False)
    st.caption("First run: choose the username and password that will protect this app.")
    with st.form("create_account"):
        username = st.text_input("Username", max_chars=auth.MAX_USERNAME_LENGTH)
        password = st.text_input("Password", type="password")
        confirmation = st.text_input("Confirm password", type="password")
        submitted = st.form_submit_button("Create account", type="primary")

    if not submitted:
        return
    if password != confirmation:
        st.error("The passwords do not match.")
        return
    try:
        auth.create_account(username, password)
    except ValueError as error:
        st.error(str(error))
        return
    st.session_state[_KEY] = True
    st.rerun()


def _login_form() -> None:
    st.subheader("Log in", anchor=False)
    with st.form("login"):
        username = st.text_input("Username", max_chars=auth.MAX_USERNAME_LENGTH)
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Continue", type="primary")

    if not submitted:
        return
    if not auth.authenticate(username, password):
        st.error("Wrong username or password.")
        return
    st.session_state[_KEY] = True
    st.rerun()


def is_logged_in() -> bool:
    return bool(st.session_state.get(_KEY))


def _show_form() -> None:
    st.session_state[_SHOW_FORM] = True


def _log_out() -> None:
    # Drop everything, so no financial data outlives the login.
    st.session_state.clear()


def sidebar_account() -> None:
    """The sidebar button: log in when logged out, log out when logged in."""
    if is_logged_in():
        st.button("Log out", icon=":material/logout:", on_click=_log_out, width="stretch")
    else:
        st.button(
            "Log in",
            icon=":material/login:",
            type="primary",
            on_click=_show_form,
            width="stretch",
        )


def login_screen() -> None:
    """The main area when logged out. The form appears after the sidebar button."""
    if not st.session_state.get(_SHOW_FORM):
        st.info("Log in from the sidebar to see your dashboard, ITR and documents.")
        return
    form_column, _ = st.columns([2, 1])
    with form_column:
        if auth.has_account():
            _login_form()
        else:
            _create_account_form()
