"""
modules/extractor.py
====================
Extracts structured chemical safety data from SDS / IFU document text.

Extraction is done by the AI (OpenAI, via modules.llm). There is no
non-AI fallback: if the AI is not configured or fails, AIError is raised
and the app shows the reason instead of producing a weaker draft.

Critical rule: the extractor never invents information. If a field cannot
be confidently located in the source text, it is set to the constant
string `NOT_FOUND_SENTINEL` ("Not specified in manufacturer document.")
exactly as required by the application specification.
"""

from __future__ import annotations

from typing import Dict

from .llm import AIError, ask_json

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
{document_text[:40000]}
\"\"\"

Respond with the JSON object only.
"""


def extract_chemical_data(document_text: str) -> Dict[str, str]:
    """
    Extract the safety fields with the AI.

    Always returns a dict with every key in EXTRACTION_FIELDS. Fields the
    document does not contain are set to NOT_FOUND_SENTINEL — never invented.
    Raises AIError if the AI is not configured or the request fails.
    """
    if not document_text or not document_text.strip():
        raise AIError(
            "No readable text was found in the uploaded document(s). "
            "If the PDF is a scan, run it through OCR first."
        )

    data = ask_json(
        "You are a precise extraction assistant. Return valid JSON only. Never invent information.",
        _build_llm_prompt(document_text),
    )

    result: Dict[str, str] = {}
    for key in EXTRACTION_FIELDS:
        val = data.get(key, NOT_FOUND_SENTINEL)
        if isinstance(val, list):
            val = "\n".join(str(v) for v in val)
        if not val or str(val).strip() == "" or str(val).strip().lower() == "n/a":
            val = NOT_FOUND_SENTINEL
        result[key] = str(val).strip()
    return result
