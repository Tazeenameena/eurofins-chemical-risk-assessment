"""
modules/rag/embeddings.py
=========================
Dense text embeddings and the optional cross-encoder reranker.

Backends (set RAG_EMBEDDINGS):
    local   - BGE sentence-embedding model run on this machine with
              sentence-transformers (default; no document text leaves the server)
    openai  - OpenAI text-embedding-3-small (needs OPENAI_API_KEY)
    none    - no dense retrieval; BM25 keyword search only

If the chosen backend cannot be loaded, retrieval falls back to BM25 only and
rag_status() reports why, so the app keeps working.
"""

from __future__ import annotations

import logging
import os
from typing import List, Optional

import numpy as np

log = logging.getLogger(__name__)

DEFAULT_LOCAL_MODEL = "BAAI/bge-base-en-v1.5"
DEFAULT_RERANK_MODEL = "BAAI/bge-reranker-base"
DEFAULT_OPENAI_MODEL = "text-embedding-3-small"

# BGE v1.5 models expect this instruction in front of short retrieval queries.
_BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


def _normalise(vectors: np.ndarray) -> np.ndarray:
    vectors = np.asarray(vectors, dtype="float32")
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return vectors / norms


class Embedder:
    """Interface: embed(texts, query) -> L2-normalised float32 array (n, dim)."""

    name = "base"

    def embed(self, texts: List[str], query: bool = False) -> np.ndarray:  # pragma: no cover
        raise NotImplementedError


class LocalBGEEmbedder(Embedder):
    def __init__(self, model_name: str = DEFAULT_LOCAL_MODEL):
        from sentence_transformers import SentenceTransformer

        self.model_name = model_name
        self.name = f"local:{model_name}"
        self._model = SentenceTransformer(model_name, device="cpu")

    def embed(self, texts: List[str], query: bool = False) -> np.ndarray:
        if query and "bge" in self.model_name.lower():
            texts = [_BGE_QUERY_PREFIX + t for t in texts]
        vecs = self._model.encode(texts, batch_size=16, normalize_embeddings=True, show_progress_bar=False)
        return _normalise(vecs)


class OpenAIEmbedder(Embedder):
    def __init__(self, model_name: str = DEFAULT_OPENAI_MODEL):
        from openai import OpenAI

        if not os.getenv("OPENAI_API_KEY", "").strip():
            raise RuntimeError("OPENAI_API_KEY is not set")
        self.model_name = model_name
        self.name = f"openai:{model_name}"
        self._client = OpenAI(timeout=60)

    def embed(self, texts: List[str], query: bool = False) -> np.ndarray:
        out = []
        for i in range(0, len(texts), 64):
            resp = self._client.embeddings.create(model=self.model_name, input=texts[i:i + 64])
            out.extend(d.embedding for d in resp.data)
        return _normalise(np.array(out))


class CrossEncoderReranker:
    """Re-scores (query, passage) pairs with a BGE cross-encoder."""

    def __init__(self, model_name: str = DEFAULT_RERANK_MODEL):
        from sentence_transformers import CrossEncoder

        self.name = model_name
        self._model = CrossEncoder(model_name, device="cpu", max_length=512)

    def score(self, query: str, passages: List[str]) -> List[float]:
        if not passages:
            return []
        return [float(s) for s in self._model.predict([(query, p) for p in passages], show_progress_bar=False)]


# --------------------------------------------------------------------------
# Lazily created singletons (models are loaded once per process)
# --------------------------------------------------------------------------
_embedder: Optional[Embedder] = None
_embedder_error: str = ""
_embedder_loaded = False
_reranker: Optional[CrossEncoderReranker] = None
_reranker_error: str = ""
_reranker_loaded = False


def backend_setting() -> str:
    return (os.getenv("RAG_EMBEDDINGS", "local") or "local").strip().lower()


def get_embedder() -> Optional[Embedder]:
    """The configured embedder, or None if dense retrieval is off or unavailable."""
    global _embedder, _embedder_error, _embedder_loaded
    if _embedder_loaded:
        return _embedder
    _embedder_loaded = True
    backend = backend_setting()
    try:
        if backend == "local":
            _embedder = LocalBGEEmbedder(os.getenv("RAG_EMBEDDING_MODEL", DEFAULT_LOCAL_MODEL))
        elif backend == "openai":
            _embedder = OpenAIEmbedder(os.getenv("RAG_EMBEDDING_MODEL", DEFAULT_OPENAI_MODEL))
        elif backend == "none":
            _embedder = None
            _embedder_error = "dense retrieval switched off (RAG_EMBEDDINGS=none)"
        else:
            _embedder_error = f"unknown RAG_EMBEDDINGS value '{backend}'"
    except Exception as exc:  # missing package, no network for the model download, ...
        _embedder = None
        _embedder_error = f"could not load {backend} embeddings: {exc}"
        log.warning("RAG: %s — using BM25 only", _embedder_error)
    return _embedder


def get_reranker() -> Optional[CrossEncoderReranker]:
    """The cross-encoder reranker if enabled (RAG_RERANK=1, default) and loadable."""
    global _reranker, _reranker_error, _reranker_loaded
    if _reranker_loaded:
        return _reranker
    _reranker_loaded = True
    if os.getenv("RAG_RERANK", "1").strip() in ("0", "false", "no", "off"):
        _reranker_error = "reranker switched off (RAG_RERANK=0)"
        return None
    try:
        _reranker = CrossEncoderReranker(os.getenv("RAG_RERANK_MODEL", DEFAULT_RERANK_MODEL))
    except Exception as exc:
        _reranker = None
        _reranker_error = f"could not load reranker: {exc}"
        log.warning("RAG: %s — skipping reranking", _reranker_error)
    return _reranker


def status() -> dict:
    """What is actually in use, for the settings page."""
    emb, rr = get_embedder(), get_reranker()
    return {
        "embeddings": emb.name if emb else "off",
        "embeddings_note": _embedder_error,
        "reranker": rr.name if rr else "off",
        "reranker_note": _reranker_error,
    }
