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
        email = st.text_input("Email", placeholder="you@laboratory.com")
        password = st.text_input("Password", type="password", placeholder="Your password")
        submitted = st.form_submit_button("Sign in")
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
        email = st.text_input("Work email", placeholder="you@laboratory.com")
        password = st.text_input("Password", type="password", placeholder=f"At least {MIN_PASSWORD_LEN} characters")
        password2 = st.text_input("Confirm password", type="password", placeholder="Repeat your password")
        agree = st.checkbox(
            "I understand AI output is a draft that must be reviewed by a competent person"
        )
        submitted = st.form_submit_button("Create free account")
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
        st.markdown('<div class="auth-hint">We\'ll email you a 6-digit code.</div>', unsafe_allow_html=True)
        email = st.text_input("Email", key="reset_email", placeholder="you@laboratory.com")
        sent = st.form_submit_button("Send code")
    if sent and email:
        try:
            client.auth.reset_password_for_email(email.strip().lower())
        except Exception:
            pass
        # Same message either way, so the form can't be used to check who has an account.
        st.success("If an account exists for that email, a 6-digit code is on its way.")

    with st.form("reset_confirm_form"):
        code = st.text_input("6-digit code", placeholder="123456", max_chars=8)
        new_pw = st.text_input("New password", type="password", placeholder=f"At least {MIN_PASSWORD_LEN} characters")
        done = st.form_submit_button("Set new password")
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


_AUTH_CSS = """
<style>
/* Two-column sign-in layout that reuses the app's design tokens */
.auth-aside {
    position:relative; overflow:hidden; height:100%;
    padding:2.1rem 2rem; border-radius:20px; color:#fff;
    background:
        linear-gradient(125deg, rgba(255,255,255,.06), rgba(255,255,255,0)),
        linear-gradient(140deg, #0B1F33 0%, #11395B 55%, #1D5E91 100%);
    box-shadow:0 14px 40px rgba(11,31,51,.12);
}
.auth-aside:after {
    content:""; position:absolute; width:300px; height:300px; border-radius:50%;
    right:-120px; bottom:-140px; border:40px solid rgba(255,255,255,.06);
}
.auth-aside h2 {
    color:#fff !important; font-size:1.65rem; line-height:1.2; font-weight:760;
    letter-spacing:-.03em; margin:0 0 .7rem 0; padding:0;
}
.auth-aside p {color:#DCE9F6; font-size:.92rem; line-height:1.6; margin:0 0 1.3rem 0;}
.auth-points {list-style:none; padding:0; margin:0 0 1.4rem 0;}
.auth-points li {
    display:flex; gap:.65rem; align-items:flex-start;
    color:#EDF6FF; font-size:.9rem; line-height:1.45; margin:0 0 .75rem 0;
}
.auth-check {
    flex:0 0 22px; height:22px; border-radius:7px; display:flex;
    align-items:center; justify-content:center; font-size:.75rem; font-weight:800;
    background:rgba(15,157,138,.22); color:#7FE3D3; border:1px solid rgba(127,227,211,.35);
}
.auth-foot {color:#BBD7F4; font-size:.75rem; position:relative; z-index:1;}

/* The form card */
.st-key-auth_card {
    background:var(--surface); border:1px solid var(--line); border-radius:20px;
    padding:1.8rem 1.8rem 1.4rem 1.8rem; box-shadow:0 10px 30px rgba(11,31,51,.06);
}
.auth-card-title {font-size:1.3rem; font-weight:750; color:var(--navy); letter-spacing:-.02em; margin:0;}
.auth-card-sub {color:var(--muted); font-size:.86rem; margin:.25rem 0 1rem 0;}

/* Tabs as a segmented control */
.st-key-auth_card [role="tablist"] {
    display:flex; gap:.25rem; background:var(--bg); padding:.3rem;
    border-radius:12px; border:1px solid var(--line); box-shadow:none;
}
.st-key-auth_card [data-testid="stTab"] {
    flex:1; justify-content:center; text-align:center; border-radius:9px;
    padding:.5rem .4rem; margin:0; border:0; transition:background .15s ease;
}
.st-key-auth_card [data-testid="stTab"] p {color:var(--muted) !important; font-weight:650; font-size:.86rem;}
.st-key-auth_card [data-testid="stTab"][aria-selected="true"] {
    background:var(--surface); box-shadow:0 1px 4px rgba(11,31,51,.12);
}
.st-key-auth_card [data-testid="stTab"][aria-selected="true"] p {color:var(--navy) !important;}
.st-key-auth_card .react-aria-SelectionIndicator {display:none !important;}

/* Forms: no extra box, full-width brand button */
.st-key-auth_card [data-testid="stForm"] {border:0; padding:.6rem 0 0 0;}
.st-key-auth_card label p {font-size:.82rem; font-weight:650; color:var(--ink);}
.st-key-auth_card [data-testid="stElementContainer"]:has([data-testid="stFormSubmitButton"]),
.st-key-auth_card [data-testid="stFormSubmitButton"] {width:100% !important;}
.st-key-auth_card [data-testid="stCheckbox"] label p {font-weight:400; color:var(--muted); font-size:.8rem;}
.stFormSubmitButton > button {
    width:100%; border-radius:10px !important; min-height:2.75rem; font-weight:700 !important;
    border:0 !important; color:#fff !important;
    background:linear-gradient(135deg, #174B73, #2563EB) !important;
    box-shadow:0 5px 14px rgba(37,99,235,.14); transition:all .15s ease;
}
.stFormSubmitButton > button:hover {transform:translateY(-1px); box-shadow:0 8px 20px rgba(37,99,235,.2);}
.auth-hint {color:var(--muted); font-size:.78rem; margin:.2rem 0 .6rem 0;}
.auth-legal {color:var(--muted); font-size:.74rem; text-align:center; margin-top:.8rem;}

@media (max-width: 760px) {
    .auth-aside {padding:1.5rem 1.3rem;}
    .auth-aside h2 {font-size:1.35rem;}
    .st-key-auth_card {padding:1.3rem 1.1rem 1rem 1.1rem;}
}
</style>
"""

_AUTH_ASIDE = """
<div class="auth-aside">
    <div class="eyebrow">Clinical Laboratory Safety · AI Assisted</div>
    <h2>Chemical risk assessments in minutes, not hours.</h2>
    <p>Turn manufacturer SDS and IFU documents into a structured, editable laboratory
    risk assessment, with professional review kept at the centre.</p>
    <ul class="auth-points">
        <li><span class="auth-check">✓</span>AI extraction of hazards, PPE, storage, spill and first-aid data</li>
        <li><span class="auth-check">✓</span>Fills your laboratory's Word template, ready to edit</li>
        <li><span class="auth-check">✓</span>Private, secure history of every assessment you create</li>
    </ul>
    <div class="hero-badges">
        <span class="hero-badge">ISO 15189 workflows</span>
        <span class="hero-badge">COSHH support</span>
        <span class="hero-badge">GHS / CLP</span>
    </div>
</div>
"""


def needs_login() -> bool:
    """True when sign-in is required and nobody is signed in yet."""
    return auth_enabled() and not _ensure_fresh_session()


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
    st.markdown(_AUTH_CSS, unsafe_allow_html=True)
    left, right = st.columns([1.05, 1], gap="large")
    with left:
        st.markdown(_AUTH_ASIDE, unsafe_allow_html=True)
    with right:
        with st.container(key="auth_card"):
            st.markdown(
                '<div class="auth-card-title">Welcome</div>'
                '<div class="auth-card-sub">Sign in or create an account to start your free trial.</div>',
                unsafe_allow_html=True,
            )
            tab_in, tab_up, tab_reset = st.tabs(["Sign in", "Create account", "Reset password"])
            with tab_in:
                _login_form(client)
            with tab_up:
                _signup_form(client)
            with tab_reset:
                _reset_form(client)
            st.markdown(
                '<div class="auth-legal">Documentation support only. AI output must be reviewed '
                'by a competent person before use.</div>',
                unsafe_allow_html=True,
            )
    st.stop()
