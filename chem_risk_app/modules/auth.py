"""
modules/auth.py
===============
Login / sign-up for the Streamlit app, backed by Supabase Auth.

How it works
------------
* If SUPABASE_URL and SUPABASE_ANON_KEY are set, every visitor must sign in.
  Each browser session gets its OWN Supabase client (kept in
  st.session_state, never shared between users), so database requests carry
  that user's login token and Row Level Security only returns their data.
* If those variables are not set, the app runs in "local mode": no login,
  data saved to the local SQLite file. Use this only on your own computer.
"""

from __future__ import annotations

import os
import re
import time
from typing import Optional

import streamlit as st

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD_LEN = 8


def auth_enabled() -> bool:
    """True when Supabase is configured (production mode)."""
    return bool(os.getenv("SUPABASE_URL") and os.getenv("SUPABASE_ANON_KEY"))


def _new_client():
    from supabase import create_client

    return create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_ANON_KEY"])


def get_client():
    """This browser session's Supabase client (created on first use)."""
    if "sb_client" not in st.session_state:
        st.session_state.sb_client = _new_client()
    return st.session_state.sb_client


def current_user() -> Optional[dict]:
    """The signed-in user as {'id', 'email'}, or None."""
    return st.session_state.get("auth_user")


def _store_session(session) -> None:
    st.session_state.auth_user = {"id": session.user.id, "email": session.user.email}
    st.session_state.auth_expires_at = session.expires_at or (time.time() + 3600)
    st.session_state.auth_refresh_token = session.refresh_token


def _ensure_fresh_session() -> bool:
    """Refresh the login token shortly before it expires. False = log out."""
    if not current_user():
        return False
    if time.time() < st.session_state.get("auth_expires_at", 0) - 120:
        return True
    try:
        res = get_client().auth.refresh_session(st.session_state.get("auth_refresh_token"))
        if res and res.session:
            _store_session(res.session)
            return True
    except Exception:
        pass
    logout()
    return False


def logout() -> None:
    try:
        if "sb_client" in st.session_state:
            st.session_state.sb_client.auth.sign_out()
    except Exception:
        pass
    # Clear everything so the next user on this browser starts clean.
    for key in list(st.session_state.keys()):
        del st.session_state[key]


def _friendly_error(exc: Exception) -> str:
    msg = str(exc)
    low = msg.lower()
    if "invalid login credentials" in low:
        return "Email or password is incorrect."
    if "email not confirmed" in low:
        return "Please confirm your email first — check your inbox for the link we sent."
    if "already registered" in low or "already exists" in low:
        return "An account with this email already exists. Try signing in."
    if "rate limit" in low:
        return "Too many attempts. Please wait a minute and try again."
    return "Something went wrong. Please try again."


def _login_form(client) -> None:
    with st.form("login_form"):
        email = st.text_input("Email")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign in", use_container_width=True)
    if submitted:
        if not email or not password:
            st.error("Enter your email and password.")
            return
        try:
            res = client.auth.sign_in_with_password(
                {"email": email.strip().lower(), "password": password}
            )
            _store_session(res.session)
            st.rerun()
        except Exception as e:  # noqa: BLE001
            st.error(_friendly_error(e))


def _signup_form(client) -> None:
    with st.form("signup_form"):
        email = st.text_input("Work email")
        password = st.text_input(f"Password (at least {MIN_PASSWORD_LEN} characters)", type="password")
        password2 = st.text_input("Repeat password", type="password")
        agree = st.checkbox(
            "I understand AI output is a draft that must be reviewed by a competent person."
        )
        submitted = st.form_submit_button("Create account", use_container_width=True)
    if submitted:
        email = (email or "").strip().lower()
        if not _EMAIL_RE.match(email):
            st.error("Enter a valid email address.")
        elif len(password or "") < MIN_PASSWORD_LEN:
            st.error(f"Password must be at least {MIN_PASSWORD_LEN} characters.")
        elif password != password2:
            st.error("Passwords don't match.")
        elif not agree:
            st.error("Please tick the box to continue.")
        else:
            try:
                redirect = os.getenv("APP_URL")
                opts = {"email_redirect_to": redirect} if redirect else {}
                res = client.auth.sign_up({"email": email, "password": password, "options": opts})
                if res.session:  # email confirmation turned off in Supabase
                    _store_session(res.session)
                    st.rerun()
                st.success("Account created. Check your email and click the confirmation link, then sign in.")
            except Exception as e:  # noqa: BLE001
                st.error(_friendly_error(e))


def _reset_form(client) -> None:
    """
    Two-step reset using a 6-digit code from the email (works inside Streamlit,
    which can't read the tokens a reset *link* puts in the URL).
    Requires the Supabase "Reset password" email template to include {{ .Token }}.
    """
    with st.form("reset_request_form"):
        email = st.text_input("Email", key="reset_email")
        sent = st.form_submit_button("1. Email me a reset code", use_container_width=True)
    if sent and email:
        try:
            client.auth.reset_password_for_email(email.strip().lower())
        except Exception:
            pass
        # Same message either way, so the form can't be used to check who has an account.
        st.success("If an account exists for that email, a 6-digit code is on its way.")

    with st.form("reset_confirm_form"):
        code = st.text_input("Code from the email")
        new_pw = st.text_input(f"New password (at least {MIN_PASSWORD_LEN} characters)", type="password")
        done = st.form_submit_button("2. Set new password", use_container_width=True)
    if done:
        email = (st.session_state.get("reset_email") or "").strip().lower()
        if not email or not code or len(new_pw or "") < MIN_PASSWORD_LEN:
            st.error(f"Enter your email above, the code, and a password of at least {MIN_PASSWORD_LEN} characters.")
            return
        try:
            res = client.auth.verify_otp({"email": email, "token": code.strip(), "type": "recovery"})
            client.auth.update_user({"password": new_pw})
            _store_session(res.session)
            st.rerun()
        except Exception:
            st.error("That code is wrong or has expired. Request a new one.")


def require_login() -> Optional[dict]:
    """
    Show the sign-in screen until the visitor is logged in.

    Returns the user dict, or None in local mode. Calls st.stop() while the
    visitor is not signed in, so nothing below this call runs for them.
    """
    if not auth_enabled():
        return None

    if _ensure_fresh_session():
        return current_user()

    client = get_client()
    _, mid, _ = st.columns([1, 1.4, 1])
    with mid:
        st.markdown("### Sign in to continue")
        tab_in, tab_up, tab_reset = st.tabs(["Sign in", "Create account", "Forgot password"])
        with tab_in:
            _login_form(client)
        with tab_up:
            _signup_form(client)
        with tab_reset:
            _reset_form(client)
    st.stop()
