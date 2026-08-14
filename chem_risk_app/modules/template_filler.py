"""
modules/template_filler.py
==========================
Fills a user-uploaded Word (.docx) risk-assessment template with the
extracted chemical safety data.

Two strategies are used in combination:

1. Placeholder replacement
   - Replaces tokens like {{product_name}}, {{hazard_classification}}, etc.
   - Tokens are case-insensitive and may use any of these delimiters:
       {{name}}   <name>   [name]   <<name>>
   - Both paragraph text and table cell text are scanned.

2. Appendix injection
   - Whether or not placeholders are present, the filler appends a
     structured "AI-extracted data" appendix at the end of the document.
   - This guarantees that the output always contains the full extracted
     information, even when the user's template has no placeholders.

The resulting document is returned as bytes ready for download.
"""

from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Dict

from docx import Document
from docx.shared import Pt, RGBColor, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH


# Each placeholder maps to a key in the data dict. Order matters only for the appendix.
PLACEHOLDER_MAP = {
    "product_name":          "Product name",
    "manufacturer":          "Manufacturer",
    "intended_use":          "Intended use",
    "hazard_classification": "Hazard classification",
    "signal_word":           "Signal word",
    "h_statements":          "Hazard (H) statements",
    "p_statements":          "Precautionary (P) statements",
    "ppe_requirements":      "PPE requirements (manufacturer)",
    "storage_conditions":    "Storage conditions",
    "spill_procedure":       "Spill procedure (manufacturer)",
    "first_aid":             "First aid measures",
    "waste_disposal":        "Waste disposal (manufacturer)",
    "fire_hazards":          "Fire hazards & fire-fighting",
    "ingredients":           "Ingredients and concentrations",
    "exposure_routes":       "Exposure routes",
    "environmental_hazards": "Environmental hazards",
    # Laboratory-derived sections
    "use_in_laboratory":     "Use in laboratory",
    "storage":               "Storage (laboratory)",
    "waste_disposal_lab":    "Waste disposal (laboratory procedure)",
    "spill_management":      "Spill management",
    "ppe_lab":               "PPE required in laboratory",
    "emergency_controls":    "Emergency controls",
    "severity":              "Severity",
    "likelihood":            "Likelihood",
    "risk_rating":           "Risk rating",
    "residual_risk":         "Residual risk",
    # Meta
    "assessment_date":       "Assessment date",
    "assessment_id":         "Assessment reference",
}


# --------------------------------------------------------------------------
# Placeholder detection & replacement
# --------------------------------------------------------------------------
def _placeholder_patterns(key: str) -> list[re.Pattern]:
    """Return compiled patterns matching the supported placeholder syntaxes."""
    k = re.escape(key)
    return [
        re.compile(r"\{\{\s*" + k + r"\s*\}\}", re.IGNORECASE),
        re.compile(r"<<\s*" + k + r"\s*>>", re.IGNORECASE),
        re.compile(r"<\s*" + k + r"\s*>",   re.IGNORECASE),
        re.compile(r"\[\s*" + k + r"\s*\]", re.IGNORECASE),
    ]


def _replace_in_paragraph(paragraph, data: Dict[str, str]) -> int:
    """
    Replace placeholders in a single paragraph. Returns the number of
    substitutions performed.

    To preserve formatting where possible, we work on the full paragraph
    text. If any placeholder is found, all runs are cleared and one run
    is written with the substituted text — this is a simple but reliable
    approach that handles placeholders split across multiple runs.
    """
    if not paragraph.text:
        return 0

    original = paragraph.text
    new_text = original
    substitutions = 0

    for key in PLACEHOLDER_MAP:
        for pattern in _placeholder_patterns(key):
            if pattern.search(new_text):
                value = str(data.get(key, "")).strip() or "Not specified in manufacturer document."
                new_text, n = pattern.subn(value, new_text)
                substitutions += n

    if substitutions and new_text != original:
        # Clear all existing runs and write one consolidated run.
        for run in paragraph.runs:
            run.text = ""
        if paragraph.runs:
            paragraph.runs[0].text = new_text
        else:
            paragraph.add_run(new_text)

    return substitutions


def _replace_in_tables(doc, data: Dict[str, str]) -> int:
    """Recursively replace placeholders in every table cell."""
    count = 0
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    count += _replace_in_paragraph(paragraph, data)
                # Nested tables (rare but possible)
                for nested in cell.tables:
                    for nrow in nested.rows:
                        for ncell in nrow.cells:
                            for npar in ncell.paragraphs:
                                count += _replace_in_paragraph(npar, data)
    return count


# --------------------------------------------------------------------------
# Appendix builder
# --------------------------------------------------------------------------
def _add_styled_heading(doc, text: str, level: int = 1) -> None:
    """Add a heading paragraph styled in the laboratory-document palette."""
    para = doc.add_paragraph()
    run = para.add_run(text)
    run.bold = True
    run.font.size = Pt(14 if level == 1 else 12)
    run.font.color.rgb = RGBColor(0x0B, 0x3D, 0x91)  # corporate navy


def _add_kv_table(doc, items: list[tuple[str, str]]) -> None:
    """Add a two-column key/value table to the document."""
    table = doc.add_table(rows=len(items), cols=2)
    table.style = "Light Grid Accent 1"
    for row, (label, value) in zip(table.rows, items):
        row.cells[0].text = label
        row.cells[1].text = value or "Not specified in manufacturer document."
        # Style the label cell
        for paragraph in row.cells[0].paragraphs:
            for run in paragraph.runs:
                run.bold = True


def _append_appendix(doc, data: Dict[str, str]) -> None:
    """
    Append a complete structured appendix containing every extracted field
    and every laboratory-derived section. Guarantees output completeness
    regardless of the template content.
    """
    doc.add_page_break()
    _add_styled_heading(doc, "Appendix A — AI-extracted chemical safety data", level=1)

    para = doc.add_paragraph()
    para.add_run(
        "This appendix contains the structured data extracted from the manufacturer "
        "documents and the laboratory-specific risk sections derived from that data. "
        "All information must be reviewed and approved by a competent person before use."
    ).italic = True

    # Section A.1 — manufacturer-extracted
    _add_styled_heading(doc, "A.1 — Information extracted from manufacturer documents", level=2)
    manufacturer_items = [
        ("Product name",          data.get("product_name", "")),
        ("Manufacturer",          data.get("manufacturer", "")),
        ("Intended use",          data.get("intended_use", "")),
        ("Hazard classification", data.get("hazard_classification", "")),
        ("Signal word",           data.get("signal_word", "")),
        ("H-statements",          data.get("h_statements", "")),
        ("P-statements",          data.get("p_statements", "")),
        ("PPE (manufacturer)",    data.get("ppe_requirements", "")),
        ("Storage conditions",    data.get("storage_conditions", "")),
        ("Spill procedure",       data.get("spill_procedure", "")),
        ("First aid measures",    data.get("first_aid", "")),
        ("Waste disposal",        data.get("waste_disposal", "")),
        ("Fire hazards",          data.get("fire_hazards", "")),
        ("Ingredients",           data.get("ingredients", "")),
        ("Exposure routes",       data.get("exposure_routes", "")),
        ("Environmental hazards", data.get("environmental_hazards", "")),
    ]
    _add_kv_table(doc, manufacturer_items)

    # Section A.2 — laboratory-specific
    doc.add_paragraph()
    _add_styled_heading(doc, "A.2 — Laboratory-specific risk assessment", level=2)
    lab_items = [
        ("Use in laboratory",          data.get("use_in_laboratory", "")),
        ("Storage (laboratory)",       data.get("storage", "")),
        ("Waste disposal procedure",   data.get("waste_disposal_lab", "")),
        ("Spill management",           data.get("spill_management", "")),
        ("PPE in laboratory",          data.get("ppe_lab", "")),
        ("Emergency controls",         data.get("emergency_controls", "")),
        ("Severity",                   data.get("severity", "")),
        ("Likelihood",                 data.get("likelihood", "")),
        ("Risk rating",                data.get("risk_rating", "")),
        ("Residual risk",              data.get("residual_risk", "")),
    ]
    _add_kv_table(doc, lab_items)

    # Section A.3 — Meta and disclaimer
    doc.add_paragraph()
    _add_styled_heading(doc, "A.3 — Assessment metadata", level=2)
    meta_items = [
        ("Assessment reference", data.get("assessment_id", "")),
        ("Generated on",         data.get("assessment_date", datetime.now().strftime("%d %B %Y"))),
        ("Generated by",         "AI Chemical Risk Assessment Generator (documentation support tool)"),
        ("Review required by",   "Competent laboratory manager / health and safety officer"),
    ]
    _add_kv_table(doc, meta_items)

    doc.add_paragraph()
    disclaimer = doc.add_paragraph()
    disc_run = disclaimer.add_run(
        "DISCLAIMER: This document was drafted with AI assistance for documentation support. "
        "It must be reviewed, edited as necessary, and formally approved by a competent "
        "person before being placed in the laboratory quality management system. The AI "
        "extraction tool does not invent missing information; fields marked "
        "\u201cNot specified in manufacturer document\u201d require local input."
    )
    disc_run.italic = True
    disc_run.font.size = Pt(9)
    disc_run.font.color.rgb = RGBColor(0x5D, 0x4A, 0x00)


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------
def validate_template(template_bytes: bytes) -> Dict[str, int]:
    """
    Inspect a template and return diagnostic information.

    Returns:
        {
            "placeholders_found": int,
            "paragraphs": int,
            "tables": int,
        }
    """
    doc = Document(io.BytesIO(template_bytes))
    placeholders = 0
    for para in doc.paragraphs:
        for key in PLACEHOLDER_MAP:
            for pat in _placeholder_patterns(key):
                placeholders += len(pat.findall(para.text))
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for para in cell.paragraphs:
                    for key in PLACEHOLDER_MAP:
                        for pat in _placeholder_patterns(key):
                            placeholders += len(pat.findall(para.text))
    return {
        "placeholders_found": placeholders,
        "paragraphs": len(doc.paragraphs),
        "tables": len(doc.tables),
    }


def fill_template(template_bytes: bytes, data: Dict[str, str]) -> bytes:
    """
    Fill the uploaded Word template with the provided data and return the
    resulting .docx as bytes.

    Args:
        template_bytes: raw bytes of the user-uploaded .docx template.
        data: merged dict of extracted + laboratory-derived fields.

    Returns:
        Bytes of the generated .docx file.

    Raises:
        ValueError if the input is not a valid Word document.
    """
    if not template_bytes:
        raise ValueError("No template provided.")

    try:
        doc = Document(io.BytesIO(template_bytes))
    except Exception as exc:
        raise ValueError(f"The uploaded file is not a valid .docx template: {exc}") from exc

    # 1. Replace placeholders in body paragraphs
    for paragraph in doc.paragraphs:
        _replace_in_paragraph(paragraph, data)

    # 2. Replace placeholders in tables (and nested tables)
    _replace_in_tables(doc, data)

    # 3. Replace placeholders in headers / footers, if any
    for section in doc.sections:
        for hdr_ftr in (section.header, section.footer):
            for paragraph in hdr_ftr.paragraphs:
                _replace_in_paragraph(paragraph, data)
            for table in hdr_ftr.tables:
                for row in table.rows:
                    for cell in row.cells:
                        for paragraph in cell.paragraphs:
                            _replace_in_paragraph(paragraph, data)

    # 4. Always append the structured appendix
    _append_appendix(doc, data)

    # Save to bytes
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf.getvalue()
