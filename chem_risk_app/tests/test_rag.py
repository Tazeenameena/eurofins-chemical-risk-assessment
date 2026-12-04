"""
Tests for the RAG pipeline. They need no API key and no model download:
dense retrieval uses a small hashing embedder, and the LLM call is replaced
by a stub.

Run from chem_risk_app/:   python -m pytest tests -q
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from modules import extractor  # noqa: E402
from modules.extractor import NOT_FOUND_SENTINEL, extract_with_sources  # noqa: E402
from modules.rag import chunking, embeddings, retriever  # noqa: E402
from modules.rag.chunking import chunk_document  # noqa: E402
from modules.rag.index import HybridIndex, tokenize  # noqa: E402

SAMPLE_SDS = """=== lysing_reagent_sds.pdf ===
--- Page 1 ---
SAFETY DATA SHEET
SECTION 1: Identification of the substance/mixture and of the company/undertaking
1.1 Product identifier
Trade name: HemaLyse Reagent 500 mL
1.2 Relevant identified uses: In vitro diagnostic reagent for haematology analysers.
1.3 Details of the supplier: Example Diagnostics Ltd, 1 Science Park, Cambridge, UK
SECTION 2: Hazards identification
2.1 Classification of the substance or mixture
Flam. Liq. 2, H225; Acute Tox. 3, H301; STOT SE 1, H370
2.2 Label elements
Signal word: Danger
Hazard statements
H225 Highly flammable liquid and vapour.
H301 Toxic if swallowed.
H370 Causes damage to organs.
Precautionary statements
P210 Keep away from heat, hot surfaces, sparks, open flames and other ignition sources. No smoking.
P280 Wear protective gloves/protective clothing/eye protection/face protection.
--- Page 2 ---
SECTION 3: Composition/information on ingredients
Methanol CAS 67-56-1 concentration 10-25 %
SECTION 4: First aid measures
Inhalation: move to fresh air. Skin contact: rinse skin with water. Eye contact: rinse cautiously with water for several minutes.
Ingestion: call a poison centre immediately.
SECTION 5: Firefighting measures
Suitable extinguishing media: alcohol-resistant foam, carbon dioxide, dry powder.
SECTION 6: Accidental release measures
Absorb spillage with inert absorbent material. Remove all sources of ignition.
SECTION 7: Handling and storage
Store at 2-30 C in a well-ventilated place. Keep container tightly closed.
SECTION 8: Exposure controls/personal protection
Eye protection: safety glasses with side shields. Hand protection: nitrile gloves.
--- Page 3 ---
SECTION 11: Toxicological information
Routes of exposure: inhalation, skin, eye, ingestion.
SECTION 12: Ecological information
Not classified as hazardous to the aquatic environment.
SECTION 13: Disposal considerations
Dispose of contents in accordance with local regulations.
"""


class HashEmbedder(embeddings.Embedder):
    """Deterministic bag-of-words embedder for tests (no model download)."""

    name = "test:hash"

    def embed(self, texts, query=False):
        out = np.zeros((len(texts), 256), dtype="float32")
        for row, text in enumerate(texts):
            for tok in tokenize(text):
                out[row, int(hashlib.md5(tok.encode()).hexdigest(), 16) % 256] += 1.0
        return embeddings._normalise(out)


@pytest.fixture(autouse=True)
def offline_models(monkeypatch):
    monkeypatch.setattr(retriever, "get_embedder", lambda: HashEmbedder())
    monkeypatch.setattr(retriever, "get_reranker", lambda: None)


# ---------------------------------------------------------------- chunking
def test_sections_and_pages_are_detected():
    chunks = chunk_document(SAMPLE_SDS)
    sections = {c.section for c in chunks}
    assert {1, 2, 3, 4, 5, 6, 7, 8, 11, 12, 13} <= sections
    sec3 = next(c for c in chunks if c.section == 3)
    assert sec3.page == 2 and sec3.source == "lysing_reagent_sds.pdf"
    assert all(c.id.startswith("S") for c in chunks)


def test_subsection_numbers_are_not_headings():
    # "2.1 Classification ..." must stay inside section 2
    assert chunking.detect_section("2.1 Classification of the substance", 2) is None
    assert chunking.detect_section("4 hours exposure at 20 C", 3) is None
    assert chunking.detect_section("SECTION 8: Exposure controls/personal protection", 7) == 8


def test_long_sections_are_windowed_with_overlap():
    # 4 heading words + 496 body words = 500 words -> windows at 0, 150, 300
    text = "SECTION 2: Hazards identification\n" + " ".join(f"w{i}" for i in range(496))
    chunks = chunk_document(text, window=200, overlap=50)
    assert len(chunks) == 3 and all(c.section == 2 for c in chunks)
    assert chunks[0].text.split()[-50:] == chunks[1].text.split()[:50]


# ---------------------------------------------------------------- retrieval
def test_hybrid_search_finds_the_right_section():
    chunks = chunk_document(SAMPLE_SDS)
    index = HybridIndex(chunks, embedder=HashEmbedder())
    assert index.dense_enabled
    top = index.search("personal protective equipment gloves eye protection", k=1, prefer_sections={8})
    assert top[0][0].section == 8
    top = index.search("H301", k=1)
    assert "H301" in top[0][0].text


def test_bm25_only_mode_works_without_embeddings():
    index = HybridIndex(chunk_document(SAMPLE_SDS), embedder=None)
    assert not index.dense_enabled
    assert index.search("CAS 67-56-1 methanol", k=1)[0][0].section == 3


def test_prepare_rag_labels_and_hints():
    rag = retriever.prepare_rag(SAMPLE_SDS)
    assert rag.dense
    assert rag.field_hints["ppe_requirements"][0] in rag.passages
    assert rag.passages[rag.field_hints["ppe_requirements"][0]].section == 8
    assert "[S1]" in rag.context


# ---------------------------------------------------------------- grounding
def _stub_reply(monkeypatch, fields):
    monkeypatch.setattr(extractor, "ask_json", lambda system, user: {"fields": fields})


def test_cited_values_are_kept(monkeypatch):
    rag = retriever.prepare_rag(SAMPLE_SDS)
    s2 = rag.field_hints["signal_word"][0]
    _stub_reply(monkeypatch, {"signal_word": {"value": "Danger", "sources": [s2]}})
    data, cit = extract_with_sources(rag, SAMPLE_SDS)
    assert data["signal_word"] == "Danger"
    assert cit["signal_word"]["status"] == "supported"
    assert cit["signal_word"]["sources"][0]["label"] == s2
    assert data["fire_hazards"] == NOT_FOUND_SENTINEL  # not returned -> not found


def test_uncited_value_is_removed(monkeypatch):
    rag = retriever.prepare_rag(SAMPLE_SDS)
    _stub_reply(monkeypatch, {"storage_conditions": {"value": "Store below -20 C", "sources": []}})
    data, cit = extract_with_sources(rag, SAMPLE_SDS)
    assert data["storage_conditions"] == NOT_FOUND_SENTINEL
    assert cit["storage_conditions"]["status"] == "unsupported"


def test_invented_codes_and_cas_numbers_are_removed(monkeypatch):
    rag = retriever.prepare_rag(SAMPLE_SDS)
    s = rag.field_hints["h_statements"][0]
    value = "H225: Highly flammable liquid and vapour.\nH350: May cause cancer.\nH301: Toxic if swallowed."
    _stub_reply(monkeypatch, {
        "h_statements": {"value": value, "sources": [s]},
        "ingredients": {"value": "Methanol, CAS 67-56-1, 10-25 %\nEthanol, CAS 64-17-5, 5 %", "sources": [s]},
    })
    data, cit = extract_with_sources(rag, SAMPLE_SDS)
    assert "H350" not in data["h_statements"] and "H225" in data["h_statements"]
    assert cit["h_statements"]["status"] == "partially_supported"
    assert "64-17-5" not in data["ingredients"] and "67-56-1" in data["ingredients"]


def test_labels_not_shown_to_the_model_are_ignored(monkeypatch):
    rag = retriever.prepare_rag(SAMPLE_SDS)
    _stub_reply(monkeypatch, {"signal_word": {"value": "Danger", "sources": ["S999"]}})
    data, cit = extract_with_sources(rag, SAMPLE_SDS)
    assert data["signal_word"] == NOT_FOUND_SENTINEL
    assert cit["signal_word"]["status"] == "unsupported"
