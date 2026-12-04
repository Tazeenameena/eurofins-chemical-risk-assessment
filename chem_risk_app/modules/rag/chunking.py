"""
modules/rag/chunking.py
=======================
Splits manufacturer documents into chunks that can be retrieved and cited.

Safety Data Sheets follow the 16-section GHS layout, so the text is first cut
at section headings and only then into overlapping word windows. Every chunk
keeps its source file, SDS section and page, which is what the review screen
shows next to each extracted field.

The reader in modules.document_reader writes "--- Page N ---" markers, and the
app writes "=== filename ===" before each uploaded file; both are used here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional, Tuple

SDS_SECTIONS = {
    1: "Identification",
    2: "Hazard identification",
    3: "Composition / information on ingredients",
    4: "First-aid measures",
    5: "Fire-fighting measures",
    6: "Accidental release measures",
    7: "Handling and storage",
    8: "Exposure controls / personal protection",
    9: "Physical and chemical properties",
    10: "Stability and reactivity",
    11: "Toxicological information",
    12: "Ecological information",
    13: "Disposal considerations",
    14: "Transport information",
    15: "Regulatory information",
    16: "Other information",
}

# Words that must appear in a heading line for it to count as that section.
# This stops numbered lines in the body text ("4 hours", "2 x 50 mL") from
# being mistaken for section headings.
_SECTION_KEYWORDS = {
    1: ("identification", "product identifier"),
    2: ("hazard",),
    3: ("composition", "ingredient"),
    4: ("first aid", "first-aid"),
    5: ("fire",),
    6: ("accidental release", "spill"),
    7: ("handling", "storage"),
    8: ("exposure control", "personal protection"),
    9: ("physical", "chemical properties"),
    10: ("stability", "reactivity"),
    11: ("toxicolog",),
    12: ("ecolog", "environment"),
    13: ("disposal",),
    14: ("transport",),
    15: ("regulatory",),
    16: ("other information",),
}

_HEADING_RE = re.compile(
    r"^\s*(?:section|abschnitt|rubrique)?\s*(\d{1,2})(?![.,]\d)\s*[:.)\-–]?\s+(.{3,90})$",
    re.IGNORECASE,
)
_PAGE_RE = re.compile(r"^\s*---\s*Page\s+(\d+)\s*---\s*$", re.IGNORECASE)
_FILE_RE = re.compile(r"^\s*===\s*(.+?)\s*===\s*$")


@dataclass
class Chunk:
    """One retrievable passage with enough metadata to cite it."""

    text: str
    source: str
    section: Optional[int] = None
    page: Optional[int] = None
    kind: str = "document"  # "document" (uploaded SDS/IFU) or "knowledge_base"
    id: str = ""

    @property
    def section_title(self) -> str:
        return SDS_SECTIONS.get(self.section, "") if self.section else ""

    def location(self) -> str:
        """Human-readable position, e.g. 'methanol_sds.pdf · SDS section 2 (Hazard identification) · page 1'."""
        parts = [self.source]
        if self.section:
            parts.append(f"SDS section {self.section} ({self.section_title})")
        if self.page:
            parts.append(f"page {self.page}")
        return " · ".join(parts)


def detect_section(line: str, current: int) -> Optional[int]:
    """Return the SDS section number if `line` is a section heading, else None."""
    m = _HEADING_RE.match(line)
    if not m:
        return None
    num, title = int(m.group(1)), m.group(2).lower()
    if not 1 <= num <= 16:
        return None
    # Headings appear in order; a lower number inside the same file is body text.
    # Section 1 may restart the count (e.g. after a table of contents).
    if num < current and num != 1:
        return None
    if not any(k in title for k in _SECTION_KEYWORDS[num]):
        return None
    return num


def _windows(words: List[Tuple[str, Optional[int]]], size: int, overlap: int):
    """Yield overlapping windows of (word, page) pairs."""
    if not words:
        return
    step = max(1, size - overlap)
    for start in range(0, len(words), step):
        window = words[start:start + size]
        if window:
            yield window
        if start + size >= len(words):
            break


def chunk_document(
    text: str,
    default_source: str = "uploaded document",
    kind: str = "document",
    window: int = 220,
    overlap: int = 40,
) -> List[Chunk]:
    """
    Split document text into section-aware chunks.

    window / overlap are in words; 220 words is roughly 300 tokens, which keeps
    each SDS sub-section (e.g. all of section 8) in one or two chunks.
    """
    segments: List[dict] = []
    current = {"source": default_source, "section": None, "words": []}
    page: Optional[int] = None
    section_no = 0

    def close():
        if current["words"]:
            segments.append(dict(current))

    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        fm = _FILE_RE.match(line)
        if fm:
            close()
            current = {"source": fm.group(1), "section": None, "words": []}
            page, section_no = None, 0
            continue
        pm = _PAGE_RE.match(line)
        if pm:
            page = int(pm.group(1))
            continue
        sec = detect_section(line, section_no)
        if sec is not None:
            close()
            section_no = sec
            current = {"source": current["source"], "section": sec, "words": []}
        current["words"].extend((w, page) for w in line.split())
    close()

    chunks: List[Chunk] = []
    for seg in segments:
        for win in _windows(seg["words"], window, overlap):
            chunks.append(Chunk(
                text=" ".join(w for w, _ in win),
                source=seg["source"],
                section=seg["section"],
                page=win[0][1],
                kind=kind,
            ))
    prefix = "S" if kind == "document" else "K"
    for i, c in enumerate(chunks, start=1):
        c.id = f"{prefix}{i}"
    return chunks
