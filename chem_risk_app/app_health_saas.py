"""
AI Chemical Risk Assessment Generator
=====================================
A Streamlit web application for medical laboratories that extracts chemical
safety information from manufacturer documents (SDS / MSDS / IFU) and
auto-fills a user-supplied Word risk-assessment template.

Designed to support ISO 15189, COSHH, UKAS and INAB documentation workflows.

DISCLAIMER: This tool is for documentation support only. All generated
assessments must be reviewed and signed off by a competent person before use.
"""

import os
import io
import json
import sqlite3
from datetime import datetime
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

# Local modules
from modules.document_reader import read_document
from modules.extractor import extract_with_sources, EXTRACTION_FIELDS
from modules.rag import load_knowledge_base, prepare_rag, rag_status
from modules.llm import AIError, ai_configured, model_name
from modules.risk_engine import generate_lab_risk_sections
from modules.template_filler import fill_template, validate_template
from modules import auth
from modules.storage import Store
from modules.eurofins_template import (
    AREAS as RA_AREAS,
    build_eurofins_data,
    default_meta,
    fill_eurofins_template,
    is_eurofins_template,
    load_builtin_template,
    overall_rating,
    pictograms_for,
)

APP_NAME = "ChemRiskAssess AI"

BUILTIN_TEMPLATE_LABEL = "Eurofins Chemical Risk Assessment form (HSF25) — built-in"
UPLOAD_TEMPLATE_LABEL = "Upload my own Word template"

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------
load_dotenv()
APP_DIR = Path(__file__).parent
DATA_DIR = APP_DIR / "data"
OUTPUT_DIR = APP_DIR / "outputs"
DATA_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "assessments.db"

st.set_page_config(
    page_title=f"{APP_NAME} | Chemical Risk Assessment",
    page_icon="⚕️",
    layout="wide",
    initial_sidebar_state="expanded",
)


def get_store() -> Store:
    """Per-session storage (Supabase in production, SQLite locally)."""
    return Store(DB_PATH)


# --------------------------------------------------------------------------
# Custom CSS — professional medical-lab aesthetic
# --------------------------------------------------------------------------

def inject_css() -> None:
    """Inject a polished healthcare SaaS visual system."""
    st.markdown(
        """
        <style>
        /* ---------- Design tokens ---------- */
        :root {
            --navy: #0B1F33;
            --navy-2: #123A5A;
            --blue: #2563EB;
            --blue-soft: #EAF2FF;
            --teal: #0F9D8A;
            --teal-soft: #EAF8F5;
            --ink: #172033;
            --muted: #667085;
            --line: #E5EAF0;
            --surface: #FFFFFF;
            --bg: #F5F8FB;
            --warning-bg: #FFF8E8;
            --warning-line: #F2B84B;
            --success: #178A63;
            --danger: #C2414A;
        }

        /* ---------- App shell ---------- */
        html, body, [data-testid="stAppViewContainer"] {
            background: var(--bg);
            color: var(--ink);
        }

        [data-testid="stAppViewContainer"] > .main {
            background:
                radial-gradient(circle at 85% 0%, rgba(37,99,235,.06), transparent 24rem),
                var(--bg);
        }

        .block-container {
            max-width: 1180px;
            padding-top: 1.15rem;
            padding-bottom: 3rem;
        }

        /* Remove Streamlit visual noise */
        #MainMenu {visibility: hidden;}
        footer {visibility: hidden;}
        header[data-testid="stHeader"] {background: transparent;}
        [data-testid="stToolbar"] {right: 1rem;}

        /* ---------- Header ---------- */
        .saas-topbar {
            display:flex;
            align-items:center;
            justify-content:space-between;
            gap:1rem;
            margin-bottom:1rem;
        }

        .brand-lockup {
            display:flex;
            align-items:center;
            gap:.75rem;
        }

        .brand-mark {
            width:42px;
            height:42px;
            border-radius:12px;
            display:flex;
            align-items:center;
            justify-content:center;
            color:#fff;
            font-size:1.15rem;
            background:linear-gradient(145deg, var(--navy-2), var(--blue));
            box-shadow:0 8px 22px rgba(37,99,235,.18);
        }

        .brand-title {
            font-size:1rem;
            line-height:1.1;
            font-weight:750;
            color:var(--navy);
            letter-spacing:-.015em;
        }

        .brand-subtitle {
            color:var(--muted);
            font-size:.78rem;
            margin-top:.2rem;
        }

        .status-chip {
            display:inline-flex;
            align-items:center;
            gap:.45rem;
            padding:.45rem .7rem;
            border-radius:999px;
            background:var(--teal-soft);
            color:#0B7568;
            border:1px solid #CFEDE7;
            font-size:.78rem;
            font-weight:650;
            white-space:nowrap;
        }

        .status-chip.off {
            background:#FDECEE;
            color:#A42E3A;
            border-color:#F5C6CB;
        }

        .status-chip.off .status-dot {
            background:var(--danger);
        }

        .status-dot {
            width:7px;
            height:7px;
            border-radius:50%;
            background:var(--teal);
            display:inline-block;
        }

        .hero {
            position:relative;
            overflow:hidden;
            padding:2rem 2.1rem;
            border-radius:20px;
            margin-bottom:1.15rem;
            color:#fff;
            background:
                linear-gradient(125deg, rgba(255,255,255,.06), rgba(255,255,255,0)),
                linear-gradient(125deg, #0B1F33 0%, #11395B 54%, #1D5E91 100%);
            box-shadow:0 14px 40px rgba(11,31,51,.12);
        }

        .hero:after {
            content:"";
            position:absolute;
            width:280px;
            height:280px;
            border-radius:50%;
            right:-90px;
            top:-130px;
            border:42px solid rgba(255,255,255,.06);
        }

        .eyebrow {
            display:inline-block;
            font-size:.73rem;
            font-weight:750;
            letter-spacing:.09em;
            text-transform:uppercase;
            color:#BBD7F4;
            margin-bottom:.65rem;
        }

        .hero h1 {
            color:#fff !important;
            font-size:2rem;
            line-height:1.16;
            font-weight:760;
            letter-spacing:-.035em;
            margin:0;
            max-width:760px;
        }

        .hero p {
            max-width:780px;
            color:#DCE9F6;
            font-size:.95rem;
            line-height:1.65;
            margin:.8rem 0 0 0;
        }

        .hero-badges {
            display:flex;
            flex-wrap:wrap;
            gap:.5rem;
            margin-top:1.15rem;
        }

        .hero-badge {
            padding:.35rem .65rem;
            border:1px solid rgba(255,255,255,.17);
            background:rgba(255,255,255,.08);
            border-radius:999px;
            color:#EDF6FF;
            font-size:.72rem;
            font-weight:600;
        }

        /* ---------- Safety notice ---------- */
        .safety-notice {
            display:flex;
            gap:.85rem;
            align-items:flex-start;
            padding:1rem 1.05rem;
            background:var(--warning-bg);
            border:1px solid #F3DFAB;
            border-left:4px solid var(--warning-line);
            border-radius:12px;
            color:#694E12;
            font-size:.85rem;
            line-height:1.55;
            margin-bottom:1.2rem;
        }

        .notice-icon {
            font-size:1rem;
            line-height:1.3;
        }

        /* ---------- Page intro / mini metrics ---------- */
        .page-intro {
            display:flex;
            align-items:flex-end;
            justify-content:space-between;
            gap:1rem;
            margin:.25rem 0 1rem;
        }

        .page-intro h2 {
            color:var(--navy) !important;
            font-size:1.35rem !important;
            letter-spacing:-.025em;
            margin:0 !important;
        }

        .page-intro p {
            color:var(--muted);
            font-size:.86rem;
            margin:.35rem 0 0;
        }

        .progress-strip {
            display:grid;
            grid-template-columns:repeat(5,1fr);
            gap:.55rem;
            margin-bottom:1.15rem;
        }

        .progress-item {
            background:#fff;
            border:1px solid var(--line);
            border-radius:10px;
            padding:.65rem .75rem;
            min-height:62px;
        }

        .progress-item .n {
            font-size:.69rem;
            font-weight:800;
            color:var(--blue);
            letter-spacing:.06em;
            text-transform:uppercase;
        }

        .progress-item .t {
            color:var(--navy);
            font-size:.78rem;
            font-weight:650;
            line-height:1.25;
            margin-top:.2rem;
        }

        /* ---------- Cards ---------- */
        .section-card {
            background:var(--surface);
            border:1px solid var(--line);
            border-radius:16px;
            padding:1.25rem 1.35rem .85rem;
            margin-bottom:1rem;
            box-shadow:0 4px 16px rgba(22,34,51,.035);
        }

        .step-header {
            display:flex;
            align-items:flex-start;
            gap:.8rem;
            margin-bottom:.75rem;
        }

        .step-num {
            min-width:34px;
            height:34px;
            border-radius:10px;
            display:flex;
            align-items:center;
            justify-content:center;
            color:#fff;
            background:linear-gradient(145deg, var(--navy-2), var(--blue));
            font-size:.77rem;
            font-weight:800;
            box-shadow:0 4px 12px rgba(37,99,235,.14);
        }

        .step-copy h3 {
            color:var(--navy) !important;
            font-size:1rem !important;
            font-weight:720 !important;
            margin:0 !important;
        }

        .step-copy p {
            color:var(--muted);
            font-size:.82rem;
            line-height:1.45;
            margin:.18rem 0 0;
        }

        /* ---------- Streamlit widgets ---------- */
        [data-testid="stFileUploader"] {
            background:#FAFCFE;
            border:1px dashed #C8D6E5;
            border-radius:12px;
            padding:.15rem;
        }

        [data-testid="stFileUploader"] section {
            background:#FAFCFE;
            border:0;
            border-radius:12px;
        }

        .stButton > button,
        .stDownloadButton > button {
            border-radius:10px !important;
            min-height:2.65rem;
            font-weight:680 !important;
            border:0 !important;
            transition:all .15s ease;
        }

        .stButton > button {
            background:linear-gradient(135deg, #174B73, #2563EB) !important;
            color:#fff !important;
            box-shadow:0 5px 14px rgba(37,99,235,.14);
        }

        .stButton > button:hover {
            transform:translateY(-1px);
            box-shadow:0 8px 20px rgba(37,99,235,.2);
        }

        .stDownloadButton > button {
            background:linear-gradient(135deg, #087D70, #0F9D8A) !important;
            color:#fff !important;
        }

        .stTextInput input,
        .stTextArea textarea,
        [data-baseweb="select"] > div {
            border-radius:9px !important;
            border-color:#D9E2EC !important;
            background:#FCFDFE !important;
            color:var(--ink) !important;
            -webkit-text-fill-color:var(--ink) !important;
            caret-color:var(--ink) !important;
        }

        .stTextInput input::placeholder,
        .stTextArea textarea::placeholder {
            color:#98A2B3 !important;
            -webkit-text-fill-color:#98A2B3 !important;
        }

        [data-testid="stTabs"] button {
            font-weight:650;
        }

        /* ---------- Risk pills ---------- */
        .risk-low,
        .risk-medium,
        .risk-high {
            display:inline-block;
            padding:.35rem .7rem;
            border-radius:999px;
            font-weight:720;
            font-size:.78rem;
        }
        .risk-low {background:#EAF8F1;color:#166A4C;}
        .risk-medium {background:#FFF6DB;color:#9A6400;}
        .risk-high {background:#FDECEE;color:#A42E3A;}

        /* ---------- Sidebar ---------- */
        section[data-testid="stSidebar"] {
            background:#0E2235 !important;
            border-right:0;
        }

        section[data-testid="stSidebar"] > div {
            padding-top:1rem;
        }

        section[data-testid="stSidebar"] * {
            color:#EAF1F7;
        }

        .side-brand {
            padding:.45rem .2rem 1rem;
        }

        .side-brand-title {
            color:#fff;
            font-weight:760;
            font-size:1rem;
        }

        .side-brand-sub {
            color:#9FB4C7;
            font-size:.74rem;
            margin-top:.2rem;
        }

        .side-section {
            color:#86A3BA !important;
            font-size:.68rem;
            letter-spacing:.09em;
            text-transform:uppercase;
            font-weight:800;
            margin:1rem 0 .45rem;
        }

        section[data-testid="stSidebar"] [role="radiogroup"] label {
            background:transparent;
            border-radius:9px;
            padding:.22rem .28rem;
        }

        section[data-testid="stSidebar"] [role="radiogroup"] label:hover {
            background:rgba(255,255,255,.06);
        }

        .workflow-mini {
            color:#B7C8D7;
            font-size:.75rem;
            line-height:1.75;
        }

        .api-ok, .api-off {
            display:inline-flex;
            align-items:center;
            gap:.4rem;
            font-size:.73rem;
            font-weight:650;
            padding:.38rem .55rem;
            border-radius:999px;
            margin-top:.25rem;
        }

        .api-ok {
            background:rgba(15,157,138,.14);
            color:#8BE0D4 !important;
            border:1px solid rgba(15,157,138,.2);
        }

        .api-off {
            background:rgba(194,65,74,.15);
            color:#FFB2B8 !important;
            border:1px solid rgba(194,65,74,.2);
        }

        /* ---------- Footer ---------- */
        .app-footer {
            display:flex;
            align-items:center;
            justify-content:space-between;
            flex-wrap:wrap;
            gap:.5rem 1.5rem;
            color:#8492A3;
            font-size:.74rem;
            padding:1.1rem 0 .3rem;
            margin-top:1.5rem;
            border-top:1px solid var(--line);
        }

        .app-credit {
            display:inline-flex;
            align-items:center;
            gap:.4rem;
            color:#A3AEBB;
            font-size:.7rem;
            letter-spacing:.02em;
            white-space:nowrap;
            transition:color .2s ease;
        }

        .app-credit .mark {
            width:5px;
            height:5px;
            border-radius:1px;
            transform:rotate(45deg);
            background:linear-gradient(145deg, var(--teal), var(--blue));
            opacity:.6;
        }

        .app-credit b {
            font-weight:650;
            color:#8492A3;
            transition:color .2s ease;
        }

        .app-credit:hover,
        .app-credit:hover b {
            color:var(--navy);
        }

        /* ---------- Responsive ---------- */
        @media (max-width: 850px) {
            .hero {padding:1.55rem 1.3rem;}
            .hero h1 {font-size:1.55rem;}
            .progress-strip {grid-template-columns:1fr 1fr;}
            .status-chip {display:none;}
            .app-footer {justify-content:center; text-align:center;}
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

# --------------------------------------------------------------------------
# UI helpers
# --------------------------------------------------------------------------

def render_header(show_hero: bool = True) -> None:
    """Render the SaaS header and (optionally) the hero."""
    llm_ready = ai_configured()
    status_text = "AI engine connected" if llm_ready else "AI engine not connected"
    chip_cls = "" if llm_ready else " off"
    st.markdown(
        f"""
        <div class="saas-topbar">
            <div class="brand-lockup">
                <div class="brand-mark">✚</div>
                <div>
                    <div class="brand-title">{APP_NAME}</div>
                    <div class="brand-subtitle">Chemical safety intelligence for laboratories</div>
                </div>
            </div>
            <div class="status-chip{chip_cls}"><span class="status-dot"></span>{status_text}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if not show_hero:
        return
    st.markdown(
        f"""
        <div class="hero">
            <div class="eyebrow">Clinical Laboratory Safety · AI Assisted</div>
            <h1>Build chemical risk assessments faster, with evidence kept in view.</h1>
            <p>
                Convert manufacturer SDS, IFU and technical documentation into a structured,
                editable laboratory risk assessment while keeping professional review at the centre
                of the workflow.
            </p>
            <div class="hero-badges">
                <span class="hero-badge">ISO 15189 workflows</span>
                <span class="hero-badge">COSHH support</span>
                <span class="hero-badge">UKAS / INAB ready</span>
                <span class="hero-badge">Editable Word output</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_disclaimer() -> None:
    """Render the professional-review notice."""
    st.markdown(
        """
        <div class="safety-notice">
            <div class="notice-icon">⚠</div>
            <div>
                <strong>Professional review required.</strong>
                AI-generated content is documentation support only. A competent laboratory manager,
                health & safety professional or other authorised reviewer must verify the source data,
                site-specific controls and final assessment before use.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_step_header(step: int, title: str, description: str) -> None:
    """Render a consistent workflow step heading."""
    st.markdown(
        f"""
        <div class="step-header">
            <div class="step-num">{step:02d}</div>
            <div class="step-copy">
                <h3>{title}</h3>
                <p>{description}</p>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_sidebar() -> str:
    """Render sidebar navigation and return the selected page."""
    with st.sidebar:
        st.markdown(
            f"""
            <div class="side-brand">
                <div class="side-brand-title">✚ {APP_NAME}</div>
                <div class="side-brand-sub">Chemical Risk Assessment</div>
            </div>
            <div class="side-section">Workspace</div>
            """,
            unsafe_allow_html=True,
        )

        page = st.radio(
            "Select a section",
            ["📄  New assessment", "🗂️  Assessment history", "⚙️  Settings & info"],
            label_visibility="collapsed",
        )

        st.markdown('<div class="side-section">Workflow</div>', unsafe_allow_html=True)
        st.markdown(
            """
            <div class="workflow-mini">
                01 &nbsp; Upload source documents<br>
                02 &nbsp; Add Word template<br>
                03 &nbsp; Extract safety data<br>
                04 &nbsp; Review & edit<br>
                05 &nbsp; Generate assessment
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.markdown('<div class="side-section">Governance</div>', unsafe_allow_html=True)
        st.caption(
            "Supports ISO 15189, COSHH, UKAS / INAB and CLP / GHS documentation workflows."
        )

        user = auth.current_user()
        if user:
            st.markdown('<div class="side-section">Account</div>', unsafe_allow_html=True)
            st.caption(user["email"])
            if st.button("Sign out", use_container_width=True):
                auth.logout()
                st.rerun()
            return page

        st.markdown('<div class="side-section">System status</div>', unsafe_allow_html=True)
        if ai_configured():
            st.markdown('<div class="api-ok">● AI extraction connected</div>', unsafe_allow_html=True)
        else:
            st.markdown('<div class="api-off">● AI key not configured</div>', unsafe_allow_html=True)

    return page

def render_sources(field_key: str) -> None:
    """Show the passages a field was taken from, and any grounding warning."""
    cit = (st.session_state.get("citations") or {}).get(field_key)
    if not cit:
        return
    if cit.get("note"):
        st.caption(f"⚠️ {cit['note']}")
    sources = cit.get("sources") or []
    if sources:
        with st.expander(f"Sources ({len(sources)})"):
            for s in sources:
                st.markdown(f"**[{s['label']}]** {s['location']}")
                st.caption(s["text"][:700] + ("…" if len(s["text"]) > 700 else ""))


def render_eurofins_review() -> None:
    """Editable view of every cell that goes into the Eurofins RA form."""
    import pandas as pd

    ra = dict(st.session_state.eurofins_ra)
    st.caption(
        "This is exactly what will be written into the Eurofins Chemical Risk Assessment form. "
        "Check each value against the SDS and edit where needed."
    )

    def txt(key, label, height=None):
        if height:
            ra[key] = st.text_area(label, value=ra.get(key, ""), height=height, key=f"ra_{key}")
        else:
            ra[key] = st.text_input(label, value=ra.get(key, ""), key=f"ra_{key}")

    st.markdown("**Product & location**")
    c1, c2 = st.columns(2)
    with c1:
        txt("product_name", "Product Name")
        txt("department", "Department")
        txt("exposure_monitoring", "Is Exposure Monitoring Required")
    with c2:
        txt("cas_number", "CAS Number")
        txt("location", "Location")
        txt("first_aid_facilities", "First Aid")
    txt("emergency_procedures", "Emergency Procedures", 80)
    txt("ppe", "Personal Protective Equipment Used and/or Required (one line per paragraph)", 120)

    st.markdown("**General information**")
    c1, c2 = st.columns(2)
    with c1:
        txt("substance_type", "Substance Type")
        txt("form", "Form")
        txt("sds_reviewed", "SDS Received & Reviewed")
    with c2:
        txt("supplier", "Supplier")
        txt("end_user", "End User")

    st.markdown("**Details / Information – Chemical & Use**")
    txt("use_description", "Use description")
    txt("target_organ", "Target organ toxicity (leave blank if not applicable)")
    txt("hazard_statements", "Hazard statements (one per line, e.g. H225: Highly flammable liquid and vapour)", 140)
    pics = pictograms_for(ra.get("hazard_statements", ""))
    st.caption("Hazard symbols that will be added: " + (", ".join(pics) if pics else "none"))
    txt("precautionary_statements", "Precautionary statements (one per line, e.g. P210: Keep away from heat…)", 160)

    st.markdown("**First Aid & Fire Fighting Measures**")
    c1, c2 = st.columns(2)
    with c1:
        txt("first_aid_text", "First Aid", 260)
    with c2:
        txt("fire_fighting_text", "Fire Fighting", 260)

    st.markdown("**Hazards associated with the chemical**")
    txt("hazards_summary", "Hazards associated with the chemical", 80)
    c1, c2, c3 = st.columns(3)
    with c1:
        txt("routes_of_exposure", "Route of Exposure (one per line)", 110)
    with c2:
        txt("dustiness_volatility", "Dustiness or Volatility")
        txt("users_exposed", "Users and others exposed")
    with c3:
        txt("duration_of_contact", "Duration of contact with Chemical", 110)

    st.markdown("**Risk rating by area**")
    st.caption(
        "Severity: 1 Negligible · 2 Minor · 3 Moderate · 4 Major · 5 Extreme.  "
        "Likelihood: 1 Rare · 2 Unlikely · 3 Possible · 4 Likely · 5 Almost certain.  "
        "'Risk Rating (following improvements)' = residual severity × residual likelihood."
    )
    score_cfg = {
        c: st.column_config.NumberColumn(c.replace("_", " ").capitalize(), min_value=1, max_value=5, step=1)
        for c in ["severity", "likelihood", "residual_severity", "residual_likelihood"]
    }
    # The editor must always receive the same starting data; its edits are kept under its key.
    if "ra_areas_base" not in st.session_state:
        st.session_state["ra_areas_base"] = [dict(a) for a in ra["areas"]]
    areas_df = st.data_editor(
        pd.DataFrame(st.session_state["ra_areas_base"], columns=[
            "area", "applicable", "measures", "severity", "likelihood",
            "additional_measures", "residual_severity", "residual_likelihood",
        ]),
        key="ra_areas_editor",
        hide_index=True,
        disabled=["area"],
        column_config={
            "area": st.column_config.TextColumn("Area"),
            "applicable": st.column_config.CheckboxColumn("Applicable"),
            "measures": st.column_config.TextColumn("Protection and prevention measures", width="large"),
            "additional_measures": st.column_config.TextColumn("Additional measures required"),
            **score_cfg,
        },
    )
    areas = []
    for a in areas_df.to_dict("records"):
        for k in ("severity", "likelihood", "residual_severity", "residual_likelihood"):
            try:
                a[k] = min(5, max(1, int(a[k])))
            except (TypeError, ValueError):
                a[k] = 1
        a["applicable"] = bool(a["applicable"])
        a["measures"] = "" if a["measures"] is None else str(a["measures"])
        a["additional_measures"] = "" if a["additional_measures"] is None else str(a["additional_measures"])
        areas.append(a)
    ra["areas"] = areas

    c1, c2 = st.columns(2)
    with c1:
        txt("assessor", "Risk Assessment carried out by (initials)")
    with c2:
        txt("assess_date", "Assessment date (dd/mm/yyyy)")

    st.session_state.eurofins_ra = ra


# --------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------
def page_new_assessment() -> None:
    """Main workflow page — upload, extract, review, generate."""

    # ---- Session state defaults
    if "extracted_data" not in st.session_state:
        st.session_state.extracted_data = None
    if "template_bytes" not in st.session_state:
        st.session_state.template_bytes = None
    if "template_name" not in st.session_state:
        st.session_state.template_name = None
    if "raw_text" not in st.session_state:
        st.session_state.raw_text = ""
    if "lab_sections" not in st.session_state:
        st.session_state.lab_sections = None
    if "generated_doc" not in st.session_state:
        st.session_state.generated_doc = None
    if "eurofins_ra" not in st.session_state:
        st.session_state.eurofins_ra = None
    if "citations" not in st.session_state:
        st.session_state.citations = {}
    if "rag" not in st.session_state:
        st.session_state.rag = None

    st.markdown(
        """
        <div class="page-intro">
            <div>
                <h2>New chemical risk assessment</h2>
                <p>Follow the five-step workflow. You can review and edit all AI-derived content before generating the document.</p>
            </div>
        </div>
        <div class="progress-strip">
            <div class="progress-item"><div class="n">Step 01</div><div class="t">Source documents</div></div>
            <div class="progress-item"><div class="n">Step 02</div><div class="t">Word template</div></div>
            <div class="progress-item"><div class="n">Step 03</div><div class="t">AI extraction</div></div>
            <div class="progress-item"><div class="n">Step 04</div><div class="t">Clinical review</div></div>
            <div class="progress-item"><div class="n">Step 05</div><div class="t">Generate output</div></div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # ---- Step 1: Upload manufacturer documents
    st.markdown('<div class="section-card">', unsafe_allow_html=True)
    render_step_header(
        1,
        "Upload manufacturer documents",
        "Add one or more Safety Data Sheets (SDS / MSDS), IFUs, product inserts or technical sheets. Accepted formats: PDF and DOCX.",
    )
    manufacturer_files = st.file_uploader(
        "Manufacturer documents",
        type=["pdf", "docx"],
        accept_multiple_files=True,
        key="manuf_uploader",
        label_visibility="collapsed",
    )
    st.markdown("</div>", unsafe_allow_html=True)

    # ---- Step 2: Upload blank template
    st.markdown('<div class="section-card">', unsafe_allow_html=True)
    render_step_header(
        2,
        "Choose the risk assessment template",
        "Use the built-in Eurofins Chemical Risk Assessment form, or upload your own .docx template.",
    )
    template_choice = st.radio(
        "Template",
        [BUILTIN_TEMPLATE_LABEL, UPLOAD_TEMPLATE_LABEL],
        key="template_choice",
        label_visibility="collapsed",
    )
    if template_choice == BUILTIN_TEMPLATE_LABEL:
        st.session_state.template_bytes = load_builtin_template()
        st.session_state.template_name = "Eurofins_HSF25_Chemical_Risk_Assessment.docx"
    else:
        template_file = st.file_uploader(
            "Risk assessment template",
            type=["docx"],
            key="tmpl_uploader",
            label_visibility="collapsed",
        )
        if template_file is not None:
            st.session_state.template_bytes = template_file.getvalue()
            st.session_state.template_name = template_file.name
        elif st.session_state.template_name == "Eurofins_HSF25_Chemical_Risk_Assessment.docx":
            st.session_state.template_bytes = None
            st.session_state.template_name = None
    st.markdown("</div>", unsafe_allow_html=True)

    eurofins_mode = bool(st.session_state.template_bytes) and is_eurofins_template(
        st.session_state.template_bytes
    )
    if eurofins_mode and template_choice == UPLOAD_TEMPLATE_LABEL:
        st.info("Eurofins Chemical Risk Assessment form detected — it will be filled in cell by cell.")

    # ---- Step 3: Extract
    st.markdown('<div class="section-card">', unsafe_allow_html=True)
    render_step_header(
        3,
        "Extract chemical safety data",
        "The AI reads the uploaded manufacturer documents and structures the safety information for review.",
    )
    col1, col2 = st.columns([1, 3])
    with col1:
        extract_btn = st.button("🔍 Extract data", use_container_width=True)
    with col2:
        st.caption(
            "Click to run AI extraction on the uploaded manufacturer documents. "
            "Missing fields will be marked: *Not specified in manufacturer document.*"
        )

    if extract_btn:
        store = get_store()
        prof = store.profile() if auth.current_user() else None
        trial_used_up = bool(
            prof and prof.get("plan") != "pro"
            and prof.get("extractions_used", 0) >= prof.get("free_limit", 0)
        )
        if not manufacturer_files:
            st.error("Please upload at least one manufacturer document (SDS / IFU).")
        elif not ai_configured():
            st.error(
                "The AI engine is not connected, so documents can't be processed. "
                "The app owner needs to add OPENAI_API_KEY to the app's secrets."
            )
        elif trial_used_up:
            st.error(
                "You've used all your free assessments. Contact us to upgrade to the Pro plan "
                "and keep generating risk assessments."
            )
        else:
            with st.spinner("Reading documents, retrieving the relevant passages and extracting safety data…"):
                try:
                    # Concatenate text from all uploaded documents
                    combined_text_parts = []
                    for f in manufacturer_files:
                        text = read_document(f.getvalue(), f.name)
                        combined_text_parts.append(f"\n\n=== {f.name} ===\n\n{text}")
                    combined_text = "\n".join(combined_text_parts)

                    # Retrieval: chunk + index the documents, fetch passages per field
                    # and the laboratory's own SOPs / approved assessments
                    rag = prepare_rag(combined_text, kb_index=load_knowledge_base())

                    # Generation: the LLM fills each field from the cited passages only
                    extracted, citations = extract_with_sources(rag, combined_text)
                    lab_sections = generate_lab_risk_sections(extracted)

                    # Build every cell of the Eurofins form
                    ra = None
                    if eurofins_mode:
                        ra = build_eurofins_data(combined_text, extracted, lab_sections, rag=rag)
                        ra.update(default_meta())

                    # Count the assessment only once the AI has succeeded
                    if not store.use_extraction():
                        raise AIError(
                            "You've used all your free assessments. Contact us to upgrade to the "
                            "Pro plan and keep generating risk assessments."
                        )

                    # Reset review widgets so they show the new data
                    for k in list(st.session_state.keys()):
                        if k in ("sev_box", "lik_box") or (
                            k != "lab_sections" and str(k).startswith(("ra_", "field_", "lab_"))
                        ):
                            del st.session_state[k]

                    st.session_state.raw_text = combined_text
                    st.session_state.rag = rag
                    st.session_state.citations = citations
                    st.session_state.extracted_data = extracted
                    st.session_state.lab_sections = lab_sections
                    st.session_state.eurofins_ra = ra
                    st.session_state.generated_doc = None

                    flagged = sum(
                        1 for c in citations.values()
                        if c["status"] in ("unsupported", "partially_supported", "uncited")
                    )
                    st.success(
                        f"Extraction complete — {len(extracted)} fields processed from "
                        f"{len(rag.chunks)} retrieved passages."
                        + (f" {flagged} field(s) flagged for checking." if flagged else "")
                    )
                except Exception as e:
                    st.error(f"Extraction failed: {e}")
    st.markdown("</div>", unsafe_allow_html=True)

    # ---- Step 4: Review & edit
    if st.session_state.extracted_data:
        st.markdown('<div class="section-card">', unsafe_allow_html=True)
        render_step_header(
            4,
            "Review and edit extracted information",
            "Verify every field against the source documentation and edit where needed. Missing information remains explicitly marked rather than invented.",
        )

        if eurofins_mode and st.session_state.eurofins_ra is None:
            with st.spinner("Preparing the Eurofins risk assessment form with AI…"):
                try:
                    ra = build_eurofins_data(
                        st.session_state.raw_text,
                        st.session_state.extracted_data,
                        st.session_state.lab_sections,
                        rag=st.session_state.get("rag"),
                    )
                    ra.update(default_meta())
                    st.session_state.eurofins_ra = ra
                except AIError as e:
                    st.error(f"Could not prepare the Eurofins form: {e}")

        if eurofins_mode and st.session_state.eurofins_ra:
            tab_form, tab_manuf, tab_lab = st.tabs(
                ["📑 Eurofins RA form", "📋 Extracted from documents", "🔬 Laboratory risk sections"]
            )
            with tab_form:
                render_eurofins_review()
        else:
            tab_manuf, tab_lab = st.tabs(["📋 Extracted from documents", "🔬 Laboratory risk sections"])

        with tab_manuf:
            updated = {}
            for field_key, field_label in EXTRACTION_FIELDS.items():
                current_value = st.session_state.extracted_data.get(field_key, "")
                # Use a text area for longer fields, text input for short ones
                long_fields = {
                    "h_statements", "p_statements", "ppe_requirements",
                    "spill_procedure", "first_aid", "waste_disposal",
                    "ingredients", "fire_hazards", "exposure_routes",
                    "environmental_hazards", "storage_conditions",
                    "hazard_classification", "intended_use",
                }
                if field_key in long_fields:
                    updated[field_key] = st.text_area(
                        field_label,
                        value=current_value,
                        height=100,
                        key=f"field_{field_key}",
                    )
                else:
                    updated[field_key] = st.text_input(
                        field_label,
                        value=current_value,
                        key=f"field_{field_key}",
                    )
                render_sources(field_key)
            st.session_state.extracted_data = updated

        with tab_lab:
            st.caption(
                "These laboratory-specific sections are derived from the manufacturer data and your local context. "
                "Edit them to reflect your laboratory's actual practices."
            )
            lab_updated = {}
            for sect_key, sect_label in [
                ("use_in_laboratory", "Use in laboratory"),
                ("storage", "Storage"),
                ("waste_disposal_lab", "Waste disposal (laboratory procedure)"),
                ("spill_management", "Spill management"),
                ("ppe_lab", "PPE required in laboratory"),
                ("emergency_controls", "Emergency controls"),
            ]:
                lab_updated[sect_key] = st.text_area(
                    sect_label,
                    value=st.session_state.lab_sections.get(sect_key, ""),
                    height=100,
                    key=f"lab_{sect_key}",
                )

            st.markdown("**Risk rating matrix**")
            rc1, rc2, rc3, rc4 = st.columns(4)
            with rc1:
                lab_updated["severity"] = st.selectbox(
                    "Severity",
                    ["1 — Negligible", "2 — Minor", "3 — Moderate", "4 — Major", "5 — Catastrophic"],
                    index=["1","2","3","4","5"].index(
                        st.session_state.lab_sections.get("severity", "3")[0]
                    ),
                    key="sev_box",
                )
            with rc2:
                lab_updated["likelihood"] = st.selectbox(
                    "Likelihood",
                    ["1 — Rare", "2 — Unlikely", "3 — Possible", "4 — Likely", "5 — Almost certain"],
                    index=["1","2","3","4","5"].index(
                        st.session_state.lab_sections.get("likelihood", "3")[0]
                    ),
                    key="lik_box",
                )
            sev_n = int(lab_updated["severity"][0])
            lik_n = int(lab_updated["likelihood"][0])
            score = sev_n * lik_n
            if score <= 6:
                rating, pill = "Low", "risk-low"
            elif score <= 14:
                rating, pill = "Medium", "risk-medium"
            else:
                rating, pill = "High", "risk-high"
            lab_updated["risk_rating"] = f"{rating} ({score})"
            lab_updated["residual_risk"] = st.session_state.lab_sections.get(
                "residual_risk", "Low to medium with all controls in place."
            )

            with rc3:
                st.markdown("**Risk score**")
                st.markdown(f"### {score}")
            with rc4:
                st.markdown("**Rating**")
                st.markdown(f'<span class="{pill}">{rating}</span>', unsafe_allow_html=True)

            lab_updated["residual_risk"] = st.text_area(
                "Residual risk (after controls applied)",
                value=lab_updated["residual_risk"],
                height=80,
                key="lab_residual",
            )
            st.session_state.lab_sections = lab_updated

        st.markdown("</div>", unsafe_allow_html=True)

        # ---- Step 5: Generate
        st.markdown('<div class="section-card">', unsafe_allow_html=True)
        render_step_header(
            5,
            "Generate completed risk assessment",
            "Create an editable Word document using your reviewed data and the laboratory template uploaded in Step 2.",
        )

        c1, c2 = st.columns([1, 3])
        with c1:
            gen_btn = st.button("📝 Generate document", use_container_width=True)
        with c2:
            st.caption(
                "The completed assessment will be produced in editable Word format using your uploaded template."
            )

        if gen_btn:
            if not st.session_state.template_bytes:
                st.error("Please upload a blank risk assessment template in Step 2.")
            else:
                with st.spinner("Filling template and generating Word document…"):
                    try:
                        # Merge all data into one dict for the template filler
                        merged = {**st.session_state.extracted_data, **st.session_state.lab_sections}
                        merged["assessment_date"] = datetime.now().strftime("%d %B %Y")
                        merged["assessment_id"] = f"CRA-{datetime.now().strftime('%Y%m%d-%H%M%S')}"

                        if eurofins_mode:
                            ra = st.session_state.eurofins_ra
                            validation = {"placeholders_found": -1}
                            output_bytes = fill_eurofins_template(st.session_state.template_bytes, ra)
                            merged["eurofins_form"] = ra
                            merged["product_name"] = ra.get("product_name") or merged.get("product_name")
                            merged["risk_rating"] = overall_rating(ra)
                        else:
                            validation = validate_template(st.session_state.template_bytes)
                            output_bytes = fill_template(st.session_state.template_bytes, merged)
                        st.session_state.generated_doc = output_bytes

                        # Persist to database
                        get_store().save(
                            product_name=merged.get("product_name", "Unnamed product"),
                            manufacturer=merged.get("manufacturer", "Unknown"),
                            risk_rating=merged.get("risk_rating", "N/A"),
                            data_json=json.dumps(
                                {**merged, "sources": st.session_state.get("citations") or {}},
                                ensure_ascii=False,
                            ),
                            template_name=st.session_state.template_name or "template.docx",
                        )
                        st.success("Document generated successfully and saved to assessment history.")
                        if validation.get("placeholders_found", 0) == 0:
                            st.info(
                                "No `{{placeholder}}` tags were detected in your template — "
                                "a structured appendix containing all extracted data was appended to the document."
                            )
                    except Exception as e:
                        st.error(f"Document generation failed: {e}")

        if st.session_state.generated_doc:
            if eurofins_mode and st.session_state.eurofins_ra:
                ra = st.session_state.eurofins_ra
                dept = (ra.get("department") or "Lab").split("-")[-1].strip()[:4] or "Lab"
                name = ra.get("product_name") or "Chemical"
                safe = "".join(c if c.isalnum() else "-" for c in f"{dept}-{name}").strip("-")
                filename = f"RA-{safe}.docx"
            else:
                product_safe = (
                    st.session_state.extracted_data.get("product_name", "assessment")
                    .replace(" ", "_").replace("/", "-")
                )
                filename = f"Risk_Assessment_{product_safe}_{datetime.now().strftime('%Y%m%d')}.docx"
            st.download_button(
                label="⬇ Download completed risk assessment (.docx)",
                data=st.session_state.generated_doc,
                file_name=filename,
                mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                use_container_width=True,
            )
        st.markdown("</div>", unsafe_allow_html=True)


def page_history() -> None:
    """Display previously generated assessments stored in SQLite."""
    st.markdown('<div class="section-card">', unsafe_allow_html=True)
    st.markdown("### Assessment history")
    st.caption("Your previously generated risk assessments are listed below.")

    rows = get_store().list()
    if not rows:
        st.info("No assessments stored yet. Generate one from the *New assessment* page.")
        st.markdown("</div>", unsafe_allow_html=True)
        return

    import pandas as pd
    df = pd.DataFrame(
        rows,
        columns=["ID", "Product", "Manufacturer", "Risk rating", "Template", "Created at"],
    )
    st.dataframe(df, use_container_width=True, hide_index=True)

    st.markdown("---")
    selected = st.selectbox(
        "Select an assessment to view details",
        options=[r[0] for r in rows],
        format_func=lambda x: f"#{x} — {next(r[1] for r in rows if r[0] == x)}",
    )
    if selected:
        record = get_store().get(selected)
        if record:
            data = json.loads(record[5])
            st.json(data)
    st.markdown("</div>", unsafe_allow_html=True)


def page_settings() -> None:
    """Settings and information page."""
    st.markdown('<div class="section-card">', unsafe_allow_html=True)
    st.markdown("### Settings & information")

    user = auth.current_user()
    if user:
        st.markdown("**Your account**")
        st.text(f"Signed in as: {user['email']}")
        prof = get_store().profile() or {}
        if prof.get("plan") == "pro":
            st.success("Plan: Pro — unlimited assessments")
        else:
            used, limit = prof.get("extractions_used", 0), prof.get("free_limit", 0)
            st.info(f"Plan: Free trial — {max(limit - used, 0)} of {limit} free assessments left")
    else:
        st.markdown("**LLM configuration**")
        if ai_configured():
            st.success("✅ OPENAI_API_KEY is configured.")
        else:
            st.error(
                "❌ `OPENAI_API_KEY` is not configured. Documents can't be processed until "
                "an OpenAI API key is added to the app's secrets."
            )
        st.text(f"Current model: {model_name()}")

    st.markdown("**Retrieval (RAG)**")
    rs = rag_status()
    st.text(f"Embeddings: {rs['embeddings']}")
    if rs["embeddings_note"]:
        st.caption(rs["embeddings_note"] + " — keyword (BM25) retrieval is used.")
    st.text(f"Reranker: {rs['reranker']}")
    if rs["reranker_note"]:
        st.caption(rs["reranker_note"])
    kb_files = rs["knowledge_base_files"]
    st.text(f"Knowledge base: {len(kb_files)} document(s)")
    if kb_files:
        st.caption(", ".join(kb_files[:20]) + (" …" if len(kb_files) > 20 else ""))
    else:
        st.caption("Add SOPs and approved risk assessments to the knowledge_base folder.")

    st.markdown("---")
    st.markdown("**About this tool**")
    st.markdown(
        """
        The **AI Chemical Risk Assessment Generator** is a documentation support tool designed for medical
        laboratories operating under ISO 15189 quality management systems. It assists with the drafting of
        chemical risk assessments by extracting key safety information from manufacturer documents and
        populating a laboratory-supplied Word template.

        **Important limitations:**
        - This tool does not replace competent professional review.
        - All AI-generated content must be verified against the original SDS / IFU.
        - Site-specific risks, local procedures, and regulatory context must be added by a qualified person.
        - The tool will never invent missing information; unfound fields are explicitly marked.

        **Regulatory references:**
        - ISO 15189:2022 — Medical laboratories: requirements for quality and competence
        - Regulation (EC) No 1907/2006 (REACH)
        - Regulation (EC) No 1272/2008 (CLP / GHS)
        - Control of Substances Hazardous to Health Regulations 2002 (COSHH)
        """
    )
    st.markdown("</div>", unsafe_allow_html=True)


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def main() -> None:
    inject_css()
    render_header(show_hero=not auth.needs_login())
    auth.require_login()  # stops here until the visitor signs in (production only)
    render_disclaimer()

    page = render_sidebar()

    if page.strip().startswith("📄"):
        page_new_assessment()
    elif "Assessment history" in page:
        page_history()
    else:
        page_settings()

    st.markdown(
        f"""
        <div class="app-footer">
            <span>{APP_NAME} · Chemical Risk Assessment · Documentation support only · Professional review required</span>
            <span class="app-credit"><span class="mark"></span>Created by <b>Tazeen Ameena</b> &amp; <b>Shehz</b></span>
        </div>
        """,
        unsafe_allow_html=True,
    )


if __name__ == "__main__":
    main()
