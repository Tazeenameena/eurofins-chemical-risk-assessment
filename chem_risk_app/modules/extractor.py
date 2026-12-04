"""
modules/extractor.py
====================
Extracts structured chemical safety data from SDS / IFU document text using
retrieval-augmented generation (RAG).

Pipeline:
    1. modules.rag chunks the documents by SDS section and retrieves the most
       relevant passages for each of the 16 fields (BM25 + dense embeddings,
       reciprocal rank fusion, optional cross-encoder reranking).
    2. The LLM (modules.llm) fills every field from those labelled passages
       only, and returns the labels of the passages it used.
    3. A grounding check runs on the answer:
         - a value with no valid citation is removed and flagged;
         - H-, P- and EUH-codes and CAS numbers that do not occur anywhere in
           the uploaded documents are removed and flagged.

Critical rule: the extractor never invents information. If a field cannot be
supported by the source text it is set to NOT_FOUND_SENTINEL
("Not specified in manufacturer document.").
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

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

# Base code only (H360, not H360Fd): PDF text often runs letters into the code
# ("H225Highly flammable"), so suffixes are not compared.
_CODE_RE = re.compile(r"\b(EUH\s?\d{3}|[HP]\s?\d{3})(?!\d)")
_CAS_RE = re.compile(r"\b(\d{2,7}-\d{2}-\d)\b")


# --------------------------------------------------------------------------
# Prompt
# --------------------------------------------------------------------------
def _build_llm_prompt(rag) -> str:
    lines = []
    for key, label in EXTRACTION_FIELDS.items():
        hints = rag.field_hints.get(key) or []
        hint = f" (most relevant passages: {', '.join('[' + h + ']' for h in hints)})" if hints else ""
        lines.append(f'  - "{key}": {label}{hint}')
    fields_block = "\n".join(lines)

    return f"""You are a chemical-safety documentation assistant supporting an ISO 15189
medical laboratory. Below are numbered passages retrieved from the manufacturer
documents (Safety Data Sheet, Instructions for Use, product insert or technical
sheet). Each passage starts with its label, for example [S3], and its location.

Fill in each field listed below using ONLY these passages.

STRICT RULES:
1. Use ONLY information explicitly present in the passages. NEVER invent, infer
   or add knowledge of your own.
2. For every field, list in "sources" the labels of the passages that contain
   the information you used (e.g. ["S2", "S3"]).
3. If the passages do not contain the information, set "value" to the EXACT
   string "{NOT_FOUND_SENTINEL}" and "sources" to [].
4. For H-statements and P-statements, put each code and its full text on its own
   line (e.g. "H319: Causes serious eye irritation."), exactly as in the passage.
5. For PPE, put each item on its own line.
6. Professional, factual, laboratory-appropriate wording. No commentary.

Fields:
{fields_block}

Return a JSON object of this shape and nothing else:
{{"fields": {{"product_name": {{"value": "...", "sources": ["S1"]}}, ...one entry for every field...}}}}

Passages:
{rag.context}
"""


# --------------------------------------------------------------------------
# Grounding checks
# --------------------------------------------------------------------------
def _norm_code(code: str) -> str:
    return re.sub(r"\s+", "", code).upper()


def _codes_in(text: str) -> set:
    return {_norm_code(c) for c in _CODE_RE.findall(text or "")}


def _remove_unsupported_codes(value: str, doc_codes: set, doc_cas: set) -> Tuple[str, List[str]]:
    """Drop lines whose H/P/EUH code or CAS number never occurs in the uploaded documents."""
    kept, removed = [], []
    for line in value.splitlines():
        codes = _codes_in(line)
        cas = set(_CAS_RE.findall(line))
        bad = sorted((codes - doc_codes) | (cas - doc_cas))
        if bad:
            removed.extend(bad)
        else:
            kept.append(line)
    return "\n".join(kept).strip(), removed


def _check_field(key: str, entry, rag, doc_codes: set, doc_cas: set) -> Tuple[str, dict]:
    """Apply the grounding rules to one field. Returns (value, citation record)."""
    cited_format = isinstance(entry, dict)
    if cited_format:
        value, sources = entry.get("value", ""), entry.get("sources") or []
    else:
        value, sources = entry, []

    if isinstance(value, list):
        value = "\n".join(str(v) for v in value)
    value = str(value or "").strip()
    if not value or value.lower() in ("n/a", "na", "none", "null"):
        value = NOT_FOUND_SENTINEL
    if isinstance(sources, str):
        sources = [sources]
    labels = []
    for s in sources:
        lab = str(s).strip().strip("[]")
        if lab in rag.passages and lab not in labels:
            labels.append(lab)

    record = {"status": "supported", "note": "", "sources": rag.cite(labels)}

    if value == NOT_FOUND_SENTINEL:
        record.update(status="not_found", sources=[])
        return value, record

    if cited_format and not labels:
        record.update(
            status="unsupported",
            note=("Removed: the AI did not cite any passage for this value. "
                  f"It had suggested: \"{value[:300]}\""),
        )
        return NOT_FOUND_SENTINEL, record

    if not cited_format:
        record.update(status="uncited", note="The AI returned no citation for this field. Check it against the SDS.")

    cleaned, removed = _remove_unsupported_codes(value, doc_codes, doc_cas)
    if removed:
        record.update(
            status="partially_supported",
            note="Removed because they do not appear in the uploaded documents: " + ", ".join(removed),
        )
        value = cleaned or NOT_FOUND_SENTINEL
    return value, record


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------
def extract_with_sources(rag, document_text: Optional[str] = None) -> Tuple[Dict[str, str], Dict[str, dict]]:
    """
    Extract the 16 safety fields from a prepared RagContext.

    Returns (data, citations):
        data       field -> value (NOT_FOUND_SENTINEL when unsupported)
        citations  field -> {"status", "note", "sources": [{"label", "location", "text"}]}
    Raises AIError if the AI is not configured or the request fails.
    """
    if not rag.chunks:
        raise AIError(
            "No readable text was found in the uploaded document(s). "
            "If the PDF is a scan, run it through OCR first."
        )

    full_text = document_text or "\n".join(c.text for c in rag.chunks)
    doc_codes = _codes_in(full_text)
    doc_cas = set(_CAS_RE.findall(full_text))

    reply = ask_json(
        "You are a precise extraction assistant. Return valid JSON only. "
        "Use only the passages provided and cite them. Never invent information.",
        _build_llm_prompt(rag),
    )
    fields = reply.get("fields", reply) if isinstance(reply, dict) else {}

    data: Dict[str, str] = {}
    citations: Dict[str, dict] = {}
    for key in EXTRACTION_FIELDS:
        value, record = _check_field(key, fields.get(key, NOT_FOUND_SENTINEL), rag, doc_codes, doc_cas)
        data[key] = value
        citations[key] = record
    return data, citations


def extract_chemical_data(document_text: str) -> Dict[str, str]:
    """
    Backwards-compatible wrapper: run retrieval and extraction on raw text and
    return only the field values.
    """
    if not document_text or not document_text.strip():
        raise AIError(
            "No readable text was found in the uploaded document(s). "
            "If the PDF is a scan, run it through OCR first."
        )
    from .rag import load_knowledge_base, prepare_rag

    rag = prepare_rag(document_text, kb_index=load_knowledge_base())
    data, _ = extract_with_sources(rag, document_text)
    return data
