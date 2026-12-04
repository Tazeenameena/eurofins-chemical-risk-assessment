"""
modules/eurofins_template.py
============================
Fills the Eurofins "CHEMICAL RISK ASSESSMENT" form (Form HSF25) exactly as
laid out in the sample RA (e.g. RA-Haem-Methanol.docx).

Unlike the generic placeholder filler, this writes straight into the form's
table cells. The original file is used as the base, so the header, footer,
Eurofins logo, borders, colour-coded risk matrix and document protection
(editable regions) are kept exactly as in the sample.

Public API
----------
    EUROFINS_TEMPLATE_PATH          built-in copy of the form
    is_eurofins_template(bytes)     True if an uploaded .docx is this form
    build_eurofins_data(...)        AI-written data for every cell
    fill_eurofins_template(bytes, ra) -> bytes of the completed .docx
    pictograms_for(h_codes)         GHS pictogram codes for a list of H-codes
"""

from __future__ import annotations

import copy
import io
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, List

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Emu
from docx.text.paragraph import Paragraph

from .extractor import NOT_FOUND_SENTINEL
from .llm import ask_json

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
EUROFINS_TEMPLATE_PATH = ASSETS_DIR / "eurofins_RA_template.docx"
PICTOGRAM_DIR = ASSETS_DIR / "ghs_pictograms"

# Rows of the "Area" table (last table of the form), in order.
AREAS = [
    "Use in Laboratory",
    "Handling & Transportation",
    "Storage",
    "Waste",
    "Other Use",
]

DEFAULT_DEPARTMENT = "Autolab- Haematology"
DEFAULT_LOCATION = "Haematology BTR – Eurofins Biomnis"
DEFAULT_FIRST_AID_FACILITIES = "Yes, eye wash station and first aid kit at the laboratory."
DEFAULT_USERS = "Laboratory personnel, employees at stores."


# --------------------------------------------------------------------------
# Detection
# --------------------------------------------------------------------------
def is_eurofins_template(template_bytes: bytes) -> bool:
    """Recognise the Eurofins HSF25 chemical risk assessment form."""
    try:
        doc = Document(io.BytesIO(template_bytes))
        t = doc.tables
        if len(t) < 6:
            return False
        first = t[0].rows[0].cells[0].text.strip().lower()
        area = t[5].rows[0].cells[0].text.strip().lower()
        risk = t[4].rows[0].cells[0].text.strip().lower()
        return first.startswith("product name") and area.startswith("area") and "risk matrix" in risk
    except Exception:
        return False


def load_builtin_template() -> bytes:
    return EUROFINS_TEMPLATE_PATH.read_bytes()


# --------------------------------------------------------------------------
# GHS pictograms (derived from H-codes, never guessed by the AI)
# --------------------------------------------------------------------------
def _h_numbers(text: str) -> set:
    return {int(n) for n in re.findall(r"\bH(\d{3})", text or "")}


def pictograms_for(h_text: str) -> List[str]:
    n = _h_numbers(h_text)
    pics = []
    if n & {200, 201, 202, 203, 204, 240, 241}:
        pics.append("GHS01")
    if n & {220, 221, 222, 223, 224, 225, 226, 228, 229, 230, 231, 232, 241, 242, 250, 251, 252, 260, 261}:
        pics.append("GHS02")
    if n & {270, 271, 272}:
        pics.append("GHS03")
    if n & {280, 281}:
        pics.append("GHS04")
    if n & {290, 314, 318}:
        pics.append("GHS05")
    if n & {300, 301, 310, 311, 330, 331}:
        pics.append("GHS06")
    exclam = n & {302, 312, 332, 315, 317, 319, 335, 336, 420}
    if "GHS06" in pics:          # skull replaces the exclamation mark
        exclam = set()
    if "GHS05" in pics:          # corrosion replaces skin / eye irritation
        exclam -= {315, 319}
    if exclam:
        pics.append("GHS07")
    if n & {304, 334, 340, 341, 350, 351, 360, 361, 362, 370, 371, 372, 373}:
        pics.append("GHS08")
    if n & {400, 410, 411}:
        pics.append("GHS09")
    return pics


# --------------------------------------------------------------------------
# Building the form data
# --------------------------------------------------------------------------
_STATEMENT_RE = re.compile(
    r"^\s*[-•*]?\s*((?:EUH\d{3}|[HP]\d{3}[A-Za-z]*)(?:\s*\+\s*[HP]\d{3}[A-Za-z]*)*)\s*[:\-–]?\s*(.*)$"
)


def _clean(v) -> str:
    v = "" if v is None else str(v).strip()
    return "" if v == NOT_FOUND_SENTINEL else v


def _lines(v) -> str:
    if isinstance(v, list):
        return "\n".join(str(x).strip() for x in v if str(x).strip())
    return _clean(v)


def _empty_area(name: str) -> Dict:
    return {
        "area": name, "applicable": name != "Other Use", "measures": "",
        "severity": 3, "likelihood": 2, "additional_measures": "No further action required",
        "residual_severity": 3, "residual_likelihood": 2,
    }


def _base_data(text: str, ex: Dict[str, str], lab: Dict[str, str]) -> Dict:
    """Starting values taken from the extracted fields; the AI answer replaces them.

    Only used to fill a cell if the AI leaves that key out of its reply.
    """
    h_text = _clean(ex.get("h_statements"))
    n = _h_numbers(h_text)
    cas = re.search(r"CAS[\s\-]*(?:No\.?|Number|RN)?\s*[:.]?\s*(\d{2,7}-\d{2}-\d)", text or "", re.I)
    sev = int(str(lab.get("severity", "3"))[0]) if lab else 3
    lik = int(str(lab.get("likelihood", "3"))[0]) if lab else 3
    inhal = bool(n & {330, 331, 332, 334, 335, 336, 370, 372})
    use = _clean(ex.get("intended_use"))
    storage = _clean(ex.get("storage_conditions"))
    waste = _clean(ex.get("waste_disposal"))
    spill = _clean(ex.get("spill_procedure"))

    areas = []
    for name in AREAS:
        a = _empty_area(name)
        a["severity"] = a["residual_severity"] = sev
        a["likelihood"] = a["residual_likelihood"] = lik if name == "Use in Laboratory" else max(1, lik - 1)
        areas.append(a)
    areas[0]["measures"] = (
        f"Used for {use or 'in-vitro diagnostic'} according to good laboratory practice. "
        "Wear appropriate PPE (gloves, lab coat, safety glasses).\n"
        "Avoid eating, drinking, or smoking during use.\nUse only as directed in IFU."
    )
    areas[1]["measures"] = (
        "Handled and transported by trained lab staff only.\n"
        "Ensure chemical containers are upright, sealed, and labelled.\n"
        "Use PPE while handling. Do not mix with incompatible materials.\n"
        "Transport in a secure, leak-proof container."
    )
    areas[2]["measures"] = (storage + "\n" if storage else "") + "Keep tightly closed, Follow handling SOP."
    areas[3]["measures"] = (waste or "Dispose of in accordance with local regulations.") + \
        "\nAvoid releasing into drains, Label all waste."

    return {
        "product_name": _clean(ex.get("product_name")),
        "cas_number": cas.group(1) if cas else "",
        "exposure_monitoring": "Yes - inhalation hazard identified in SDS" if inhal
        else "No - no significant inhalation hazard identified in SDS",
        "emergency_procedures": "Arrangements in the event of spillages: Chemical spill kit available. "
        + (spill + " " if spill else "")
        + "In case of contact with skin or eyes, rinse immediately with water.",
        "ppe": "Personal protective equipment.\n" + (_clean(ex.get("ppe_requirements")) or NOT_FOUND_SENTINEL),
        "substance_type": _clean(ex.get("hazard_classification")),
        "supplier": _clean(ex.get("manufacturer")),
        "form": NOT_FOUND_SENTINEL,
        "use_description": use,
        "target_organ": "",
        "hazard_statements": h_text,
        "precautionary_statements": _clean(ex.get("p_statements")),
        "first_aid_text": _clean(ex.get("first_aid")) or NOT_FOUND_SENTINEL,
        "fire_fighting_text": _clean(ex.get("fire_hazards")) or NOT_FOUND_SENTINEL,
        "hazards_summary": _clean(ex.get("hazard_classification")),
        "routes_of_exposure": "\n".join(
            r for r in ["Skin", "Eye", "Inhalation", "Ingestion"]
            if r.lower() in _clean(ex.get("exposure_routes")).lower()
        ),
        "dustiness_volatility": "NA",
        "users_exposed": DEFAULT_USERS,
        "duration_of_contact": "Exposure time when handling 2–3 minutes during pipetting or analyser loading.",
        "areas": areas,
    }


_PROMPT = """You are a laboratory Health & Safety specialist completing the Eurofins
"CHEMICAL RISK ASSESSMENT" form (Form HSF25) for a clinical diagnostics laboratory.

Use the manufacturer document text (SDS / IFU) as the source of truth for hazard,
first-aid, fire-fighting, storage and disposal information. Do not invent H- or
P-statements that are not in the document. Where a field is laboratory practice
(users exposed, duration of contact, handling measures), write sensible standard
laboratory wording in the style of the example. UK English. Short, factual wording.

STYLE EXAMPLE (Methanol, abbreviated):
- exposure_monitoring: "Yes - due to high volatility and toxicity"
- emergency_procedures: "Arrangements in the event of spillages: Chemical spill kit available. In case of contact with skin or eyes, rinse immediately with water."
- ppe: "Personal protective equipment.\\nVentilate area. Remove ignition sources. Eye/face protection: safety glasses with side shields (or goggles).\\nHand protection: Nitrile gloves/ Chemical-resistant gloves\\nSkin and body protection: Wear suitable protective clothing especially in case of spill control. Appropriate footwear."
- substance_type: "Flammable liquid, pure substance"; form: "Colourless, volatile liquid"
- use_description: "Used as a reagent and fixative Avoid exposure"
- target_organ: "Implicated in target organ toxicity (eyes, nervous system)."
- first_aid_text: "Inhalation: ...\\n\\nEye contact: ...\\n\\nSkin contact: ...\\n\\nIngestion: ...\\nSelf-protection of the first aider: ...\\n\\nMost important symptoms and effects, both acute and delayed\\n...\\n\\nIndication of any immediate medical attention and special treatment needed\\nNote to doctors: ..."
- fire_fighting_text: "Suitable extinguisher media - ...\\n\\nLarge Fire CAUTION: ...\\n\\nUnsuitable extinguishing media: ..."
- hazards_summary: "Very high volatility (Vapour pressure 128 hPa at 20°C), Flammable, toxic if swallowed, target organ toxicity."
- duration_of_contact: "Exposure time when handling (removing from packaging and placing on the rack) 2–3 minutes during pipetting or analyser loading."
- area "Use in Laboratory" measures: "Used for In-vitro diagnostic according to good laboratory practice. Wear appropriate PPE (gloves, lab coat, safety glasses).\\nAvoid eating, drinking, or smoking during use.\\nUse only as directed in IFU."

Return ONLY a JSON object with exactly these keys (all values are strings unless stated):
{{
 "product_name", "cas_number" (or "Mixture - see SDS"), "exposure_monitoring",
 "emergency_procedures", "ppe" (lines separated by \\n), "substance_type", "supplier",
 "form", "use_description", "target_organ" (or ""),
 "hazard_statements" (one per line, "H225: Highly flammable liquid and vapour"),
 "precautionary_statements" (one per line, "P210: Keep away from heat ..."),
 "first_aid_text", "fire_fighting_text", "hazards_summary",
 "routes_of_exposure" (one per line from Skin, Eye, Inhalation, Ingestion),
 "dustiness_volatility" (e.g. "High volatility" or "NA"), "users_exposed", "duration_of_contact",
 "areas": [ 4 objects in this order: "Use in Laboratory", "Handling & Transportation", "Storage", "Waste",
   each {{"area": name, "applicable": true, "measures": "lines separated by \\n",
          "severity": 1-5, "likelihood": 1-5, "additional_measures": "No further action required" or the action,
          "residual_severity": 1-5, "residual_likelihood": 1-5}} ]
}}
Severity: 1 Negligible, 2 Minor, 3 Moderate, 4 Major, 5 Extreme.
Likelihood: 1 Rare, 2 Unlikely, 3 Possible, 4 Likely, 5 Almost certain.
Residual = after the additional measures (same as initial if none are needed).

Data already extracted from the documents (reviewed by the user):
{extracted}

Manufacturer document passages (labelled [S1], [S2], ... and retrieved for this
form; the source of truth for all hazard information):
\"\"\"
{text}
\"\"\"

Laboratory reference passages (labelled [K1], [K2], ...; SOPs and previously
approved risk assessments from this laboratory). Use them ONLY to match the
laboratory's established wording for handling, storage, waste, emergency
arrangements, users exposed and duration of contact. NEVER take hazard
statements, classifications or first-aid advice from them:
\"\"\"
{lab_refs}
\"\"\"
"""


def _normalise(ai: Dict, base: Dict) -> Dict:
    """Merge the AI output over the starting values; make every value editable text."""
    out = dict(base)
    for k in base:
        if k == "areas" or k not in ai:
            continue
        v = _lines(ai[k])
        if v:
            out[k] = v
    ai_areas = {str(a.get("area", "")).strip().lower(): a for a in ai.get("areas", []) if isinstance(a, dict)}
    areas = []
    for b in base["areas"]:
        a = ai_areas.get(b["area"].lower())
        if not a:
            areas.append(b)
            continue
        merged = dict(b)
        merged["measures"] = _lines(a.get("measures")) or b["measures"]
        merged["additional_measures"] = _clean(a.get("additional_measures")) or b["additional_measures"]
        merged["applicable"] = bool(a.get("applicable", True))
        for k in ("severity", "likelihood", "residual_severity", "residual_likelihood"):
            try:
                merged[k] = min(5, max(1, int(a.get(k, b[k]))))
            except (TypeError, ValueError):
                pass
        areas.append(merged)
    out["areas"] = areas
    return out


def build_eurofins_data(document_text: str, extracted: Dict[str, str],
                        lab_sections: Dict[str, str] | None = None, rag=None) -> Dict:
    """Return the data for every cell of the Eurofins form, written by the AI.

    rag: the RagContext from modules.rag.prepare_rag. When given, the AI sees the
    retrieved manufacturer passages and the laboratory's own SOPs / approved
    assessments from the knowledge base instead of the raw document text.

    Raises AIError if the AI is not configured or the request fails.
    """
    base = _base_data(document_text, extracted or {}, lab_sections or {})
    if rag is not None and rag.context:
        text, lab_refs = rag.context, (rag.kb_context or "None available.")
    else:
        text, lab_refs = (document_text or "")[:40000], "None available."
    ai = ask_json(
        "You complete laboratory chemical risk assessment forms. Return valid JSON only.",
        _PROMPT.format(
            extracted=json.dumps(extracted or {}, ensure_ascii=False, indent=1),
            text=text,
            lab_refs=lab_refs,
        ),
    )
    return _normalise(ai, base)


def default_meta() -> Dict[str, str]:
    return {
        "department": DEFAULT_DEPARTMENT,
        "location": DEFAULT_LOCATION,
        "first_aid_facilities": DEFAULT_FIRST_AID_FACILITIES,
        "end_user": "Laboratory Personnel",
        "sds_reviewed": "Yes",
        "assessor": "",
        "assess_date": datetime.now().strftime("%d/%m/%Y"),
    }


def overall_rating(ra: Dict) -> str:
    """Highest initial Severity x Likelihood across applicable areas (for history)."""
    scores = [int(a["severity"]) * int(a["likelihood"]) for a in ra.get("areas", []) if a.get("applicable")]
    if not scores:
        return "N/A"
    s = max(scores)
    return f"{'Low' if s <= 6 else 'Medium' if s <= 14 else 'High'} ({s})"


# --------------------------------------------------------------------------
# Writing into the form
# --------------------------------------------------------------------------
_W_P = qn("w:p")
_PERM_START, _PERM_END = qn("w:permStart"), qn("w:permEnd")


def _set_cell(cell, paragraphs: List[str], pictures: List[Path] | None = None) -> None:
    """Replace a cell's content, keeping its paragraph formatting and editable-region markers."""
    tc = cell._tc
    first_p = tc.find(_W_P)
    ppr = first_p.find(qn("w:pPr")) if first_p is not None else None
    ppr = copy.deepcopy(ppr) if ppr is not None else None

    perm_starts = list(tc.iter(_PERM_START))
    perm_ends = list(tc.iter(_PERM_END))
    for child in list(tc):
        if child.tag != qn("w:tcPr"):
            tc.remove(child)

    new_ps = []

    def new_p():
        p = OxmlElement("w:p")
        if ppr is not None:
            p.append(copy.deepcopy(ppr))
        tc.append(p)
        new_ps.append(p)
        return p

    for text in (paragraphs or [""]):
        p = new_p()
        for i, line in enumerate(str(text).split("\n")):
            r = OxmlElement("w:r")
            if i:
                r.append(OxmlElement("w:br"))
            t = OxmlElement("w:t")
            t.set(qn("xml:space"), "preserve")
            t.text = line
            r.append(t)
            p.append(r)

    for path in pictures or []:
        Paragraph(new_p(), cell).add_run().add_picture(str(path), width=Emu(960000))

    anchor = new_ps[0]
    pos = 1 if anchor.find(qn("w:pPr")) is not None else 0
    for e in reversed(perm_starts):
        anchor.insert(pos, e)
    for e in perm_ends:
        new_ps[-1].append(e)


def _paras(text: str) -> List[str]:
    """Multi-line text -> list of paragraphs (blank lines kept, as in the form)."""
    text = "" if text is None else str(text).strip()
    return text.split("\n") if text else [""]


def _hazard_lines(h_text: str) -> str:
    out = []
    for line in _clean(h_text).split("\n"):
        if not line.strip():
            continue
        m = _STATEMENT_RE.match(line)
        if m and m.group(2).strip():
            out.append(f"-{m.group(2).strip().rstrip('.')} ({m.group(1).replace(' ', '')})")
        else:
            out.append(line.strip() if line.strip().startswith("-") else f"-{line.strip()}")
    return "\n".join(out)


def _precaution_lines(p_text: str) -> List[str]:
    out = []
    for line in _clean(p_text).split("\n"):
        if not line.strip():
            continue
        m = _STATEMENT_RE.match(line)
        out.append(f"{m.group(1)} - {m.group(2).strip()}" if m and m.group(2).strip() else line.strip())
    return out


def fill_eurofins_template(template_bytes: bytes, ra: Dict) -> bytes:
    """Write the reviewed form data into the Eurofins form and return the .docx bytes."""
    doc = Document(io.BytesIO(template_bytes))
    t = doc.tables

    # Table 0 — summary
    summary = [
        [ra.get("product_name", "")],
        [ra.get("cas_number", "")],
        [ra.get("department", "")],
        [ra.get("location", "")],
        [ra.get("exposure_monitoring", "")],
        [ra.get("first_aid_facilities", "")],
        [ra.get("emergency_procedures", ""), ""],
        _paras(ra.get("ppe", "")),
    ]
    for r, value in enumerate(summary):
        _set_cell(t[0].rows[r].cells[1], value)

    # Table 1 — general information
    for r, key in enumerate(["substance_type", "supplier", "form", "end_user", "sds_reviewed"], start=1):
        _set_cell(t[1].rows[r].cells[1], [ra.get(key, "")])

    # Table 2 — details, H / P statements, first aid, fire fighting
    details = ["", ra.get("use_description", ""), " Refer to IFU and SDS for handling guidance.", "",
               "The relevant hazard Statements are as below:"]
    if _clean(ra.get("target_organ")):
        details.append(ra["target_organ"])
    details.append(_hazard_lines(ra.get("hazard_statements", "")))
    details.append("Precautionary Statements:")
    details += _precaution_lines(ra.get("precautionary_statements", ""))
    details.append("")
    _set_cell(t[2].rows[1].cells[0], details)
    _set_cell(t[2].rows[4].cells[0], _paras(ra.get("first_aid_text", "")))
    _set_cell(t[2].rows[4].cells[1], _paras(ra.get("fire_fighting_text", "")))

    # Table 3 — hazards row with GHS pictograms
    pics = [PICTOGRAM_DIR / f"{c}.png" for c in pictograms_for(ra.get("hazard_statements", ""))]
    pics = [p for p in pics if p.exists()]
    row = t[3].rows[1].cells
    _set_cell(row[0], [ra.get("hazards_summary", "")])
    _set_cell(row[1], [] if pics else ["No GHS pictogram"], pictures=pics)
    _set_cell(row[2], _paras(ra.get("routes_of_exposure", "")))
    _set_cell(row[3], [ra.get("dustiness_volatility", "") or "NA"])
    _set_cell(row[4], [ra.get("users_exposed", "")])
    _set_cell(row[5], [ra.get("duration_of_contact", "")])

    # Table 4 — risk matrix is left untouched

    # Table 5 — risk rating per area
    signed = f"{ra.get('assessor', '')} {ra.get('assess_date', '')}".strip()
    areas = {a["area"]: a for a in ra.get("areas", [])}
    for i, name in enumerate(AREAS, start=1):
        if i >= len(t[5].rows):
            break
        a = areas.get(name)
        cells = t[5].rows[i].cells
        if not a or not a.get("applicable"):
            for c in range(1, 6):
                _set_cell(cells[c], ["Not applicable"])
            continue
        s, l = int(a["severity"]), int(a["likelihood"])
        rs, rl = int(a["residual_severity"]), int(a["residual_likelihood"])
        _set_cell(cells[1], [_clean(a.get("measures"))])
        _set_cell(cells[2], [f"Severity: {s}\nLikelihood: {l}"])
        _set_cell(cells[3], [_clean(a.get("additional_measures")) or "No further action required"])
        _set_cell(cells[4], [str(rs * rl)])
        _set_cell(cells[5], [signed])

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
