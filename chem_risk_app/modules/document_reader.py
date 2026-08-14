"""
modules/document_reader.py
==========================
Reads text content from uploaded manufacturer documents.

Supports:
    - PDF files (via PyMuPDF, with a pdfplumber fallback)
    - DOCX files (via python-docx, including tables)

All functions raise descriptive exceptions on failure so that the
Streamlit layer can show user-friendly error messages.
"""

from __future__ import annotations

import io
from pathlib import Path


def _read_pdf_pymupdf(data: bytes) -> str:
    """
    Extract text from a PDF using PyMuPDF (fitz).
    Preferred reader — fast and handles most SDS layouts well.
    """
    import fitz  # PyMuPDF
    parts: list[str] = []
    with fitz.open(stream=data, filetype="pdf") as doc:
        for page_index, page in enumerate(doc, start=1):
            parts.append(f"\n--- Page {page_index} ---\n")
            parts.append(page.get_text("text"))
    return "\n".join(parts).strip()


def _read_pdf_pdfplumber(data: bytes) -> str:
    """
    Fallback PDF reader using pdfplumber.
    Used if PyMuPDF fails (e.g. some image-heavy PDFs).
    """
    import pdfplumber
    parts: list[str] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page_index, page in enumerate(pdf.pages, start=1):
            parts.append(f"\n--- Page {page_index} ---\n")
            text = page.extract_text() or ""
            parts.append(text)
            # Capture any tabular data on the page — SDS often use tables
            for table in page.extract_tables() or []:
                for row in table:
                    parts.append(" | ".join(c or "" for c in row))
    return "\n".join(parts).strip()


def read_pdf(data: bytes) -> str:
    """
    Read a PDF into a single text string. Tries PyMuPDF first, then pdfplumber.

    Args:
        data: raw bytes of the PDF file.
    Returns:
        Extracted text. Empty string if nothing readable was found.
    """
    try:
        text = _read_pdf_pymupdf(data)
        if text.strip():
            return text
    except Exception:
        pass
    # Fallback
    try:
        return _read_pdf_pdfplumber(data)
    except Exception as exc:
        raise RuntimeError(f"Unable to read PDF file: {exc}") from exc


def read_docx(data: bytes) -> str:
    """
    Read a DOCX file (paragraphs + tables) into a single text string.

    Args:
        data: raw bytes of the .docx file.
    Returns:
        Extracted text including table contents.
    """
    from docx import Document
    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        raise RuntimeError(f"Unable to open Word document: {exc}") from exc

    parts: list[str] = []

    # Walk paragraphs
    for para in doc.paragraphs:
        if para.text.strip():
            parts.append(para.text)

    # Walk tables — SDS-style documents often contain key/value tables
    for table in doc.tables:
        for row in table.rows:
            row_text = " | ".join(cell.text.strip() for cell in row.cells)
            if row_text.strip():
                parts.append(row_text)

    return "\n".join(parts).strip()


def read_document(data: bytes, filename: str) -> str:
    """
    Dispatch by extension and return extracted text from a document.

    Args:
        data: raw file bytes.
        filename: original filename, used only for extension detection.
    Returns:
        Extracted text.
    Raises:
        ValueError: if the file format is not supported.
        RuntimeError: if extraction fails.
    """
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        return read_pdf(data)
    if ext == ".docx":
        return read_docx(data)
    raise ValueError(
        f"Unsupported file format: '{ext}'. Please upload PDF or DOCX files only."
    )
