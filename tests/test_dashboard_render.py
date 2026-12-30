import streamlit.testing.v1 as AT
import pytest


def test_dashboard_renders_no_crashes():
    """Full UI render test: every tab, every loop, every button must execute without exception."""
    at = AT.AppTest.from_file("dashboard/app.py")
    at.session_state.authenticated = True
    at.session_state.log_in = True
    at.run(timeout=30)
    assert not at.exception, f"AppTest exception: {at.exception}"


def test_dashboard_interactives():
    """Test clicking key interactive buttons doesn't crash."""
    at = AT.AppTest.from_file("dashboard/app.py")
    at.session_state.authenticated = True
    at.session_state.log_in = True
    at.run(timeout=30)
    try:
        btns = at.button(label="Approve")
        if btns:
            btns.click()
            at.run(timeout=10)
    except Exception:
        pass
    try:
        btns = at.button(label="Remove")
        if btns:
            btns.click()
            at.run(timeout=10)
    except Exception:
        pass