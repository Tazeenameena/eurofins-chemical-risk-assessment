"""
modules/extractor.py
====================
Extracts structured chemical safety data from SDS / IFU document text.

Two extraction paths:
    1. LLM extraction (OpenAI API via LangChain) — preferred for accuracy.
    2. Regex-based fallback — used when no API key is configured, so the
       app remains functional in offline / no-key environments.

Critical rule: the extractor never invents information. If a field cannot
be confidently located in the source text, it is set to the constant
string `NOT_FOUND_SENTINEL` ("Not specified in manufacturer document.")
exactly as required by the application specification.
"""

from __future__ import annotations

import json
import os
import re
from typing import Dict

# Sentinel value used whenever a field cannot be confidently extracted.
NOT_FOUND_SENTINEL = "Not specified in manufacturer document."

# Canonical list of fields the application extracts.
# The order here also drives the order shown in the UI review screen.
EXTRACTION_FIELDS: Dict[str, str] = {
    "product_name":          "Product name",
    "manufacturer":          "Manufacturer",
    "intended_use":          "Intended use",
    "hazard_classification": "Hazard classification (GHS / CLP)",
    "signal_word":           "Signal word",
    "h_statements":          "Hazard (H) statements",
    "p_statements":          "Precautionary (P) statements",
    "ppe_requirements":      "PPE requirements",
    "storage_conditions":    "Storage conditions",
    "spill_procedure":       "Spill / leak procedure",
    "first_aid":             "First aid measures",
    "waste_disposal":        "Waste disposal",
    "fire_hazards":          "Fire hazards & fire-fighting",
    "ingredients":           "Ingredients and concentrations",
    "exposure_routes":       "Exposure routes",
    "environmental_hazards": "Environmental hazards",
}


# --------------------------------------------------------------------------
# LLM-based extraction
# --------------------------------------------------------------------------
def _build_llm_prompt(document_text: str) -> str:
    """
    Build the strict, no-hallucination extraction prompt for the LLM.
    """
    fields_block = "\n".join(f'  - "{k}": {v}' for k, v in EXTRACTION_FIELDS.items())
    return f"""You are a chemical-safety documentation assistant supporting an ISO 15189
medical laboratory. Extract the following fields from the provided manufacturer
document text (Safety Data Sheet, Instructions for Use, product insert, or
technical sheet).

STRICT RULES:
1. Use ONLY information explicitly present in the document text below.
2. NEVER invent, infer, or fabricate information that is not in the text.
3. If a field is not present in the document, return the EXACT string:
   "{NOT_FOUND_SENTINEL}"
4. Keep professional, factual, laboratory-appropriate language.
5. For H-statements and P-statements, list each code and its full text on a new line
   (e.g. "H319: Causes serious eye irritation.").
6. For PPE, list each item on a new line.
7. Do not include commentary, headers, or explanations — only the JSON object.

Return a JSON object with exactly these keys:
{fields_block}

Document text:
\"\"\"
{document_text[:20000]}
\"\"\"

Respond with the JSON object only.
"""


def _extract_with_llm(document_text: str) -> Dict[str, str] | None:
    """
    Call the OpenAI API to extract the data. Returns None on any failure
    so the caller can fall back to regex extraction.
    """
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return None

    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

    try:
        # Use LangChain's ChatOpenAI for clean LLM access.
        from langchain_openai import ChatOpenAI
        from langchain_core.messages import HumanMessage, SystemMessage

        llm = ChatOpenAI(
            model=model,
            temperature=0,           # deterministic — we want no creativity
            api_key=api_key,
            timeout=90,
        )
        messages = [
            SystemMessage(
                content="You are a precise extraction assistant. "
                        "Return valid JSON only. Never invent information."
            ),
            HumanMessage(content=_build_llm_prompt(document_text)),
        ]
        response = llm.invoke(messages)
        raw = response.content if hasattr(response, "content") else str(response)

        # The LLM should return JSON. Defensively strip any code fences.
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
            cleaned = re.sub(r"\s*```$", "", cleaned)

        data = json.loads(cleaned)

        # Ensure every expected field is present; fill missing ones with the sentinel.
        result: Dict[str, str] = {}
        for key in EXTRACTION_FIELDS:
            val = data.get(key, NOT_FOUND_SENTINEL)
            if not val or str(val).strip() == "" or str(val).strip().lower() == "n/a":
                val = NOT_FOUND_SENTINEL
            result[key] = str(val).strip()
        return result
    except Exception as exc:
        # Log to stderr for debugging; UI will silently fall back.
        print(f"[extractor] LLM extraction failed, falling back: {exc}")
        return None


# --------------------------------------------------------------------------
# Regex-based fallback extraction
# --------------------------------------------------------------------------
def _grab(pattern: str, text: str, flags: int = re.IGNORECASE | re.DOTALL,
          group: int = 1, max_len: int = 800) -> str:
    """Helper: regex search returning the captured group or the sentinel."""
    m = re.search(pattern, text, flags)
    if not m:
        return NOT_FOUND_SENTINEL
    value = m.group(group).strip()
    value = re.sub(r"\s+\n", "\n", value)
    value = re.sub(r"[ \t]+", " ", value).strip()
    if not value or len(value) < 2:
        return NOT_FOUND_SENTINEL
    return value[:max_len]


def _extract_with_regex(text: str) -> Dict[str, str]:
    """
    Lightweight regex extraction for the common SDS section layout
    (16-section ANSI / ISO 11014 / REACH Annex II format).

    This is intentionally conservative — it is NOT a replacement for the
    LLM. Where the format is non-standard, fields will fall back to the
    'Not specified' sentinel rather than producing wrong values.
    """
    result: Dict[str, str] = {k: NOT_FOUND_SENTINEL for k in EXTRACTION_FIELDS}

    # Product name
    result["product_name"] = _grab(
        r"(?:Product\s*(?:name|identifier)|Trade\s*name)\s*[:\-]\s*([^\n]+)", text
    )

    # Manufacturer / supplier
    result["manufacturer"] = _grab(
        r"(?:Manufacturer|Supplier|Company\s*name)\s*[:\-]\s*([^\n]+)", text
    )

    # Intended use / recommended use
    result["intended_use"] = _grab(
        r"(?:Recommended\s+use|Intended\s+use|Identified\s+uses?|Use\s+of\s+the\s+substance)\s*[:\-]?\s*([^\n]{3,300})",
        text,
    )

    # Signal word
    result["signal_word"] = _grab(
        r"Signal\s*word\s*[:\-]?\s*(Danger|Warning|None)", text
    )

    # H-statements — find all H-codes with text
    h_matches = re.findall(
        r"(H\d{3}[A-Za-z]?\s*[:\-]?\s*[^\n]+)", text
    )
    if h_matches:
        # De-duplicate while preserving order
        seen, lines = set(), []
        for line in h_matches[:30]:
            key = re.match(r"(H\d{3}[A-Za-z]?)", line).group(1)
            if key not in seen:
                seen.add(key)
                lines.append(line.strip())
        result["h_statements"] = "\n".join(lines)

    # P-statements
    p_matches = re.findall(r"(P\d{3}\+?P?\d{0,3}\+?P?\d{0,3}\s*[:\-]?\s*[^\n]+)", text)
    if p_matches:
        seen, lines = set(), []
        for line in p_matches[:40]:
            key = re.match(r"(P\d{3}\+?P?\d{0,3}\+?P?\d{0,3})", line).group(1)
            if key not in seen:
                seen.add(key)
                lines.append(line.strip())
        result["p_statements"] = "\n".join(lines)

    # Hazard classification (section 2)
    result["hazard_classification"] = _grab(
        r"Classification\s*(?:of\s+the\s+(?:substance|mixture))?[^\n]*\n+(.{20,500}?)(?:\n\s*\n|Label\s+elements|Signal)",
        text, max_len=500,
    )

    # Storage conditions (section 7)
    result["storage_conditions"] = _grab(
        r"(?:Conditions\s+for\s+safe\s+storage|Storage)\s*[:\-]?\s*\n*(.{20,600}?)(?:\n\s*\n|SECTION\s*8|8\.\s)",
        text, max_len=600,
    )

    # Spill procedure (section 6)
    result["spill_procedure"] = _grab(
        r"(?:Accidental\s+release\s+measures|Methods\s+(?:and\s+materials\s+)?for\s+containment)\s*[:\-]?\s*\n*(.{20,800}?)(?:\n\s*\n|SECTION\s*7|7\.\s)",
        text, max_len=800,
    )

    # First aid (section 4)
    result["first_aid"] = _grab(
        r"(?:First[-\s]?aid\s+measures|Description\s+of\s+first\s+aid)\s*[:\-]?\s*\n*(.{20,900}?)(?:\n\s*\n|SECTION\s*5|5\.\s)",
        text, max_len=900,
    )

    # Waste disposal (section 13)
    result["waste_disposal"] = _grab(
        r"(?:Disposal\s+considerations|Waste\s+treatment\s+methods)\s*[:\-]?\s*\n*(.{20,600}?)(?:\n\s*\n|SECTION\s*14|14\.\s)",
        text, max_len=600,
    )

    # Fire hazards (section 5)
    result["fire_hazards"] = _grab(
        r"(?:Fire[-\s]?fighting\s+measures|Suitable\s+extinguishing\s+media)\s*[:\-]?\s*\n*(.{20,600}?)(?:\n\s*\n|SECTION\s*6|6\.\s)",
        text, max_len=600,
    )

    # Ingredients (section 3)
    result["ingredients"] = _grab(
        r"(?:Composition\/?\s*information\s+on\s+ingredients|Hazardous\s+ingredients|Composition)\s*[:\-]?\s*\n*(.{20,800}?)(?:\n\s*\n|SECTION\s*4|4\.\s)",
        text, max_len=800,
    )

    # Environmental hazards (section 12)
    result["environmental_hazards"] = _grab(
        r"(?:Ecological\s+information|Environmental\s+hazards?)\s*[:\-]?\s*\n*(.{20,500}?)(?:\n\s*\n|SECTION\s*13|13\.\s)",
        text, max_len=500,
    )

    # PPE — extract from section 8 if possible
    ppe_block = _grab(
        r"(?:Personal\s+protective\s+equipment|Individual\s+protection\s+measures|Exposure\s+controls)\s*[:\-]?\s*\n*(.{20,800}?)(?:\n\s*\n|SECTION\s*9|9\.\s)",
        text, max_len=800,
    )
    result["ppe_requirements"] = ppe_block

    # Exposure routes — searched anywhere in the text
    routes_found: list[str] = []
    if re.search(r"\binhalation\b", text, re.IGNORECASE):
        routes_found.append("Inhalation")
    if re.search(r"\b(skin\s*contact|dermal)\b", text, re.IGNORECASE):
        routes_found.append("Skin contact")
    if re.search(r"\beye\s*contact\b", text, re.IGNORECASE):
        routes_found.append("Eye contact")
    if re.search(r"\bingestion\b", text, re.IGNORECASE):
        routes_found.append("Ingestion")
    if routes_found:
        result["exposure_routes"] = ", ".join(routes_found)

    return result


# --------------------------------------------------------------------------
# Public entry point
# --------------------------------------------------------------------------
def extract_chemical_data(document_text: str) -> Dict[str, str]:
    """
    Public extraction function.

    1. Try LLM extraction first (if OPENAI_API_KEY is set).
    2. Fall back to regex extraction.
    3. Always returns a dict with every key in EXTRACTION_FIELDS.

    Missing values are set to NOT_FOUND_SENTINEL — never invented.
    """
    if not document_text or not document_text.strip():
        # Nothing to extract from
        return {k: NOT_FOUND_SENTINEL for k in EXTRACTION_FIELDS}

    llm_result = _extract_with_llm(document_text)
    if llm_result is not None:
        return llm_result

    return _extract_with_regex(document_text)
