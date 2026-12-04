"""
modules/rag/index.py
====================
Hybrid retrieval index: BM25 keyword search + dense vector search (FAISS),
combined with reciprocal rank fusion (RRF) and optionally reranked with a
cross-encoder.

Why hybrid: SDS fields are a mix of exact tokens (H319, P305+P351+P338,
CAS 67-56-1) that keyword search finds best, and paraphrased free text
("keep away from sources of ignition" vs "store away from heat") that dense
embeddings find best. RRF merges the two rankings without needing their
scores to be on the same scale.
"""

from __future__ import annotations

import re
from typing import Iterable, List, Optional, Sequence, Tuple

import numpy as np

from .chunking import Chunk
from .embeddings import CrossEncoderReranker, Embedder

RRF_K = 60  # standard constant from Cormack et al. (2009)

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[-+][a-z0-9]+)*")


def tokenize(text: str) -> List[str]:
    """Lower-case tokens that keep codes such as 'h319', '67-56-1' and 'p305+p351+p338' intact."""
    return _TOKEN_RE.findall((text or "").lower())


class HybridIndex:
    def __init__(self, chunks: Sequence[Chunk], embedder: Optional[Embedder] = None):
        self.chunks: List[Chunk] = list(chunks)
        self.embedder = embedder
        self._bm25 = None
        self._faiss = None
        self._vectors: Optional[np.ndarray] = None

        if not self.chunks:
            return

        from rank_bm25 import BM25Okapi

        self._bm25 = BM25Okapi([tokenize(c.text) or ["_"] for c in self.chunks])

        if embedder is not None:
            vectors = embedder.embed([c.text for c in self.chunks])
            self._vectors = vectors
            try:
                import faiss

                index = faiss.IndexFlatIP(vectors.shape[1])  # inner product = cosine on normalised vectors
                index.add(vectors)
                self._faiss = index
            except ImportError:
                self._faiss = None  # numpy fallback in _dense_ranking

    # ------------------------------------------------------------ rankings
    def __len__(self) -> int:
        return len(self.chunks)

    @property
    def dense_enabled(self) -> bool:
        return self._vectors is not None

    def _bm25_ranking(self, query: str, n: int) -> List[int]:
        if self._bm25 is None:
            return []
        scores = self._bm25.get_scores(tokenize(query))
        order = np.argsort(-scores)[:n]
        return [int(i) for i in order if scores[i] > 0]

    def _dense_ranking(self, query: str, n: int) -> List[int]:
        if self._vectors is None or self.embedder is None:
            return []
        q = self.embedder.embed([query], query=True)
        n = min(n, len(self.chunks))
        if self._faiss is not None:
            _, idx = self._faiss.search(q, n)
            return [int(i) for i in idx[0] if i >= 0]
        sims = self._vectors @ q[0]
        return [int(i) for i in np.argsort(-sims)[:n]]

    # -------------------------------------------------------------- search
    def search(
        self,
        query: str,
        k: int = 5,
        candidates: int = 20,
        prefer_sections: Iterable[int] = (),
        reranker: Optional[CrossEncoderReranker] = None,
        rerank_top: int = 10,
    ) -> List[Tuple[Chunk, float]]:
        """
        Return the k best chunks for `query` as (chunk, score), best first.

        prefer_sections: SDS sections where this information normally lives;
        chunks from them get a bonus equal to a first-place rank in one list.
        """
        if not self.chunks:
            return []
        fused = {}
        for ranking in (self._bm25_ranking(query, candidates), self._dense_ranking(query, candidates)):
            for rank, i in enumerate(ranking):
                fused[i] = fused.get(i, 0.0) + 1.0 / (RRF_K + rank + 1)

        preferred = set(prefer_sections)
        if preferred:
            bonus = 1.0 / (RRF_K + 1)
            for i, c in enumerate(self.chunks):
                if c.section in preferred:
                    fused[i] = fused.get(i, 0.0) + bonus

        ranked = sorted(fused.items(), key=lambda kv: -kv[1])

        if reranker is not None and ranked:
            head = ranked[:rerank_top]
            scores = reranker.score(query, [self.chunks[i].text for i, _ in head])
            # Section preference already decided which chunks reach the head;
            # the reranker only decides their order.
            head = sorted(zip((i for i, _ in head), scores), key=lambda kv: -kv[1])
            ranked = head + ranked[rerank_top:]

        return [(self.chunks[i], float(s)) for i, s in ranked[:k]]
