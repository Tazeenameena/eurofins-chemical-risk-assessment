"""
modules/rag/knowledge_base.py
=============================
The laboratory knowledge base: SOPs, previously approved risk assessments and
reference documents placed in chem_risk_app/knowledge_base/.

It is used when drafting the laboratory-practice parts of the form (handling,
storage, waste, emergency arrangements), so the wording follows what the
laboratory has already approved. It is never used as a source of hazard data:
H-/P-statements always come from the manufacturer's own documents.

The index is built the first time it is needed and rebuilt automatically when
a file in the folder is added, changed or removed.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import List, Optional, Tuple

from ..document_reader import read_document
from .chunking import Chunk, chunk_document
from .embeddings import get_embedder
from .index import HybridIndex

log = logging.getLogger(__name__)

KB_DIR = Path(__file__).resolve().parents[2] / "knowledge_base"
SUPPORTED = {".pdf", ".docx", ".txt", ".md"}
_IGNORED = {"readme.md"}

_cache: dict = {"fingerprint": None, "index": None, "files": []}


def _files(kb_dir: Path) -> List[Path]:
    if not kb_dir.is_dir():
        return []
    return sorted(
        p for p in kb_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in SUPPORTED and p.name.lower() not in _IGNORED
    )


def _fingerprint(files: List[Path]) -> Tuple:
    return tuple((str(p), p.stat().st_size, int(p.stat().st_mtime)) for p in files)


def _read(path: Path) -> str:
    if path.suffix.lower() in (".txt", ".md"):
        return path.read_text(encoding="utf-8", errors="ignore")
    return read_document(path.read_bytes(), path.name)


def load_knowledge_base(kb_dir: Path = KB_DIR) -> Optional[HybridIndex]:
    """Return the knowledge-base index, or None if the folder has no usable files."""
    files = _files(kb_dir)
    fp = _fingerprint(files)
    if fp == _cache["fingerprint"]:
        return _cache["index"]

    chunks: List[Chunk] = []
    loaded = []
    for path in files:
        try:
            text = _read(path)
        except Exception as exc:
            log.warning("Knowledge base: skipped %s (%s)", path.name, exc)
            continue
        rel = str(path.relative_to(kb_dir))
        chunks.extend(chunk_document(text, default_source=rel, kind="knowledge_base"))
        loaded.append(rel)

    for i, c in enumerate(chunks, start=1):  # ids unique across files
        c.id = f"K{i}"

    index = HybridIndex(chunks, embedder=get_embedder()) if chunks else None
    _cache.update(fingerprint=fp, index=index, files=loaded)
    return index


def knowledge_base_files() -> List[str]:
    load_knowledge_base()
    return list(_cache["files"])
