"""
modules/database.py
===================
Thin SQLite layer for storing and retrieving generated risk assessments.

The database stores metadata (product, manufacturer, risk rating, timestamp)
and the full JSON snapshot of the extracted + reviewed data, so previous
assessments can be re-opened, audited or re-exported later.

The schema is intentionally small and self-contained — no ORM needed.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import List, Tuple, Optional


# DDL — single table; created on first use.
_SCHEMA = """
CREATE TABLE IF NOT EXISTS assessments (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    product_name    TEXT    NOT NULL,
    manufacturer    TEXT    NOT NULL,
    risk_rating     TEXT    NOT NULL,
    template_name   TEXT    NOT NULL,
    data_json       TEXT    NOT NULL,
    created_at      TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_assessments_created
    ON assessments (created_at DESC);
"""


def _connect(db_path: Path) -> sqlite3.Connection:
    """Open a connection with sensible defaults."""
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db(db_path: Path) -> None:
    """Create the database file and schema if they do not already exist."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with _connect(db_path) as conn:
        conn.executescript(_SCHEMA)
        conn.commit()


def save_assessment(
    db_path: Path,
    product_name: str,
    manufacturer: str,
    risk_rating: str,
    data_json: str,
    template_name: str,
) -> int:
    """
    Persist a completed assessment.

    Returns:
        The autoincrement ID of the new row.
    """
    created_at = datetime.now().isoformat(timespec="seconds")
    with _connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO assessments
                (product_name, manufacturer, risk_rating, template_name, data_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (product_name, manufacturer, risk_rating, template_name, data_json, created_at),
        )
        conn.commit()
        return cur.lastrowid


def fetch_assessments(db_path: Path, limit: int = 100) -> List[Tuple]:
    """
    Return a list of (id, product_name, manufacturer, risk_rating, template_name, created_at)
    ordered newest first.
    """
    with _connect(db_path) as conn:
        cur = conn.execute(
            """
            SELECT id, product_name, manufacturer, risk_rating, template_name, created_at
            FROM assessments
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,),
        )
        return cur.fetchall()


def fetch_assessment_by_id(db_path: Path, assessment_id: int) -> Optional[Tuple]:
    """
    Return the full row for one assessment, or None if not found.
    Row order: (id, product_name, manufacturer, risk_rating, template_name,
                data_json, created_at)
    """
    with _connect(db_path) as conn:
        cur = conn.execute(
            """
            SELECT id, product_name, manufacturer, risk_rating, template_name,
                   data_json, created_at
            FROM assessments
            WHERE id = ?
            """,
            (assessment_id,),
        )
        return cur.fetchone()


def delete_assessment(db_path: Path, assessment_id: int) -> bool:
    """Delete a single assessment by ID. Returns True if a row was removed."""
    with _connect(db_path) as conn:
        cur = conn.execute(
            "DELETE FROM assessments WHERE id = ?", (assessment_id,)
        )
        conn.commit()
        return cur.rowcount > 0
