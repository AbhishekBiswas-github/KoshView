"""Light / dark toggle.

Streamlit has no public API for changing the theme from code, so this sets the
`theme.base` option through a private module. The option is shared by every open
session, which is acceptable for a single-user app. Re-check this after upgrading
Streamlit.
"""

import streamlit as st
from streamlit import config

_KEY = "dark_mode"


def _apply() -> None:
    config.set_option("theme.base", "dark" if st.session_state[_KEY] else "light")
    st.session_state["_theme_changed"] = True


def theme_toggle() -> None:
    st.session_state[_KEY] = config.get_option("theme.base") == "dark"
    st.toggle("🌙 Dark mode", key=_KEY, on_change=_apply)
    # The browser receives theme settings when a run starts, so run once more.
    if st.session_state.pop("_theme_changed", False):
        st.rerun()
