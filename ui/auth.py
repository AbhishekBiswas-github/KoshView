"""Login screen and sidebar account button.

A login lasts until "Log out" or a password reset. The browser keeps a random token
in a cookie, which survives reloads and restarts of the app.
"""

import streamlit as st

from app.services import auth

_KEY = "login_token"
_COOKIE = "koshview_login"
# Browsers cap a cookie's life at 400 days. Each visit starts the period again.
_COOKIE_SECONDS = 400 * 24 * 60 * 60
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
    st.session_state[_KEY] = auth.start_session()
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
    st.session_state[_KEY] = auth.start_session()
    st.rerun()


def is_logged_in() -> bool:
    """Check this tab's token, or the browser's cookie after a reload.

    The database is asked on every run, so a password reset also ends open tabs.
    """
    token = st.session_state.get(_KEY) or st.context.cookies.get(_COOKIE)
    if not isinstance(token, str) or not auth.is_session_active(token):
        st.session_state.pop(_KEY, None)
        return False
    st.session_state[_KEY] = token
    return True


def remember_login() -> None:
    """Save the token in the browser. Streamlit can read cookies but not set them."""
    token = st.session_state.get(_KEY)
    if token:
        # Safe to place in the script: is_logged_in() matched it to a token we issued.
        st.html(
            f"<script>document.cookie = '{_COOKIE}={token}; Max-Age={_COOKIE_SECONDS};"
            " Path=/; SameSite=Strict';</script>",
            unsafe_allow_javascript=True,
        )


def _show_form() -> None:
    st.session_state[_SHOW_FORM] = True


def _log_out() -> None:
    # The cookie may linger in the browser, but its token no longer works.
    auth.end_session(st.session_state.get(_KEY, ""))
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
