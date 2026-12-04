"""
modules/rag/retriever.py
========================
Turns the uploaded documents into the context the LLM sees.

For each of the 16 extraction fields a field-specific query is run against the
document index, with a bonus for the SDS section where that information is
normally found. The retrieved passages are labelled [S1], [S2], ... so the
model can cite them and the review screen can show them.

Knowledge-base passages (SOPs, approved assessments) are retrieved separately,
labelled [K1], [K2], ... and only offered for laboratory-practice wording.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .chunking import Chunk, chunk_document
from .embeddings import get_embedder, get_reranker
from .index import HybridIndex

# field -> (retrieval query, SDS sections where it normally appears)
FIELD_QUERIES: Dict[str, tuple] = {
    "product_name":          ("product name trade name product identifier", {1}),
    "manufacturer":          ("manufacturer supplier company name address details of the supplier", {1}),
    "intended_use":          ("intended use relevant identified uses in vitro diagnostic application", {1}),
    "hazard_classification": ("classification of the substance or mixture GHS CLP hazard class category", {2}),
    "signal_word":           ("signal word danger warning label elements", {2}),
    "h_statements":          ("hazard statements H-statements H code", {2}),
    "p_statements":          ("precautionary statements P-statements prevention response storage disposal", {2}),
    "ppe_requirements":      ("personal protective equipment eye face protection hand protection gloves "
                              "skin body protection respiratory protection", {8}),
    "storage_conditions":    ("conditions for safe storage temperature incompatible materials keep container closed", {7}),
    "spill_procedure":       ("accidental release measures spill containment cleaning up personal precautions", {6}),
    "first_aid":             ("first aid measures inhalation skin contact eye contact ingestion", {4}),
    "waste_disposal":        ("disposal considerations waste treatment methods", {13}),
    "fire_hazards":          ("fire-fighting measures extinguishing media special hazards combustion products", {5}),
    "ingredients":           ("composition information on ingredients CAS number concentration", {3}),
    "exposure_routes":       ("routes of exposure inhalation skin eye ingestion toxicological effects symptoms",
                              {11, 2, 4}),
    "environmental_hazards": ("ecological information aquatic toxicity environmental hazards", {12}),
}

# Extra information the Eurofins form asks for beyond the 16 fields.
# Retrieved into the same context; the extractor ignores these keys.
FORM_QUERIES: Dict[str, tuple] = {
    "_form_physical":     ("physical state appearance colour form odour vapour pressure volatility", {9}),
    "_form_target_organ": ("specific target organ toxicity STOT single repeated exposure", {11, 2}),
    "_form_identifiers":  ("CAS number EC number substance identifier", {3, 1}),
}

# Queries for the laboratory-practice parts of the form (knowledge base only).
AREA_QUERIES = [
    "use in laboratory handling procedure personal protective equipment",
    "handling and transportation of reagents within the laboratory",
    "storage of reagents in the laboratory",
    "waste disposal procedure laboratory chemical waste",
    "spill kit emergency procedure first aid facilities",
]

PER_FIELD_K = 4          # passages retrieved per field
MAX_DOC_CHARS = 24000    # budget for manufacturer passages in the prompt
MAX_KB_CHARS = 6000      # budget for knowledge-base passages in the prompt


@dataclass
class RagContext:
    """Everything the extractor and form builder need from retrieval."""

    chunks: List[Chunk]
    passages: Dict[str, Chunk]                 # label -> chunk, for every passage shown to the LLM
    field_hints: Dict[str, List[str]]          # field -> labels retrieved for it, best first
    context: str                               # labelled manufacturer passages
    kb_passages: Dict[str, Chunk] = field(default_factory=dict)
    kb_context: str = ""
    dense: bool = False
    reranked: bool = False

    def cite(self, labels: List[str]) -> List[dict]:
        """Citation records for the review screen."""
        out = []
        for lab in labels:
            c = self.passages.get(lab) or self.kb_passages.get(lab)
            if c:
                out.append({"label": lab, "location": c.location(), "text": c.text})
        return out


def _format(chunks: List[Chunk]) -> str:
    return "\n\n".join(f"[{c.id}] ({c.location()})\n{c.text}" for c in chunks)


def prepare_rag(document_text: str, kb_index: Optional[HybridIndex] = None) -> RagContext:
    """Chunk and index the uploaded documents, then retrieve context for every field."""
    chunks = chunk_document(document_text)
    index = HybridIndex(chunks, embedder=get_embedder())
    reranker = get_reranker() if len(chunks) > PER_FIELD_K else None

    field_hints: Dict[str, List[str]] = {}
    selected: Dict[str, Chunk] = {}
    for key, (query, sections) in {**FIELD_QUERIES, **FORM_QUERIES}.items():
        hits = index.search(query, k=PER_FIELD_K, prefer_sections=sections, reranker=reranker)
        field_hints[key] = [c.id for c, _ in hits]
        for c, _ in hits:
            selected[c.id] = c

    total = sum(len(c.text) for c in chunks)
    if total <= MAX_DOC_CHARS:
        shown = list(chunks)  # short document: show it all, still labelled for citation
    else:
        # Keep retrieved passages in document order, up to the budget,
        # filling from each field's best hit first so no field is left empty.
        order = {c.id: i for i, c in enumerate(chunks)}
        priority: List[str] = []
        for rank in range(PER_FIELD_K):
            for labels in field_hints.values():
                if rank < len(labels) and labels[rank] not in priority:
                    priority.append(labels[rank])
        keep, used = [], 0
        for lab in priority:
            c = selected[lab]
            if used + len(c.text) > MAX_DOC_CHARS:
                continue
            keep.append(c)
            used += len(c.text)
        shown = sorted(keep, key=lambda c: order[c.id])
        shown_ids = {c.id for c in shown}
        field_hints = {k: [l for l in v if l in shown_ids] for k, v in field_hints.items()}

    ctx = RagContext(
        chunks=chunks,
        passages={c.id: c for c in shown},
        field_hints=field_hints,
        context=_format(shown),
        dense=index.dense_enabled,
        reranked=reranker is not None,
    )

    if kb_index is not None and len(kb_index):
        # The start of the SDS (section 1) names the product, which helps match
        # product-specific SOPs and earlier assessments of the same reagent.
        product = chunks[0].text[:200] if chunks else ""
        kb_sel: Dict[str, Chunk] = {}
        for q in AREA_QUERIES:
            for c, _ in kb_index.search(f"{q} {product}", k=2):
                kb_sel.setdefault(c.id, c)
        keep, used = [], 0
        for c in kb_sel.values():
            if used + len(c.text) > MAX_KB_CHARS:
                break
            keep.append(c)
            used += len(c.text)
        ctx.kb_passages = {c.id: c for c in keep}
        ctx.kb_context = _format(keep)

    return ctx
