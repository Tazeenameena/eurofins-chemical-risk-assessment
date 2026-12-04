"""
modules/rag
===========
Retrieval-augmented generation (RAG) for ChemRiskAssess AI.

    chunking.py        SDS-section-aware chunking with source/section/page metadata
    embeddings.py      BGE embeddings (local) or OpenAI embeddings, BGE reranker
    index.py           Hybrid BM25 + FAISS index with reciprocal rank fusion
    knowledge_base.py  Laboratory SOPs / approved assessments in knowledge_base/
    retriever.py       Per-field retrieval and the labelled context sent to the LLM
"""

from .chunking import Chunk, chunk_document
from .embeddings import status as embedding_status
from .index import HybridIndex
from .knowledge_base import KB_DIR, knowledge_base_files, load_knowledge_base
from .retriever import FIELD_QUERIES, RagContext, prepare_rag


def rag_status() -> dict:
    """Summary of the retrieval setup, for the settings page."""
    info = embedding_status()
    info["knowledge_base_dir"] = str(KB_DIR)
    info["knowledge_base_files"] = knowledge_base_files()
    return info


__all__ = [
    "Chunk", "chunk_document", "HybridIndex", "RagContext", "prepare_rag",
    "FIELD_QUERIES", "load_knowledge_base", "knowledge_base_files", "rag_status", "KB_DIR",
]
