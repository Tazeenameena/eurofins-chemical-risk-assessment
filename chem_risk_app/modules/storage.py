"""
modules/storage.py
==================
One place the app calls to save and load assessments.

* Production (Supabase configured): data goes to the signed-in user's rows in
  Supabase Postgres. Row Level Security means a user can only ever read or
  write their own assessments.
* Local mode: falls back to the existing SQLite file in data/.

Row shapes are identical to modules.database so the UI code doesn't care:
  list rows:  (id, product_name, manufacturer, risk_rating, template_name, created_at)
  full row:   (id, product_name, manufacturer, risk_rating, template_name, data_json, created_at)
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import List, Optional, Tuple

from modules import auth, database

_LIST_COLS = "id, product_name, manufacturer, risk_rating, template_name, created_at"


def _short_ts(value: str) -> str:
    """'2026-10-19T01:24:05.123+00:00' -> '2026-10-19 01:24' for display."""
    return (value or "").replace("T", " ")[:16]


class Store:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.remote = auth.auth_enabled()
        if not self.remote:
            database.init_db(db_path)

    # ---------------------------------------------------------------- save
    def save(self, product_name: str, manufacturer: str, risk_rating: str,
             data_json: str, template_name: str) -> int:
        if not self.remote:
            return database.save_assessment(
                self.db_path, product_name, manufacturer, risk_rating, data_json, template_name
            )
        res = (
            auth.get_client()
            .table("assessments")
            .insert({
                "product_name": product_name or "Unnamed product",
                "manufacturer": manufacturer or "Unknown",
                "risk_rating": risk_rating or "N/A",
                "template_name": template_name or "template.docx",
                "data_json": json.loads(data_json),
            })
            .execute()
        )
        return res.data[0]["id"]

    # ---------------------------------------------------------------- list
    def list(self, limit: int = 100) -> List[Tuple]:
        if not self.remote:
            return database.fetch_assessments(self.db_path, limit)
        res = (
            auth.get_client()
            .table("assessments")
            .select(_LIST_COLS)
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return [
            (r["id"], r["product_name"], r["manufacturer"], r["risk_rating"],
             r["template_name"], _short_ts(r["created_at"]))
            for r in res.data
        ]

    # ---------------------------------------------------------------- get
    def get(self, assessment_id: int) -> Optional[Tuple]:
        if not self.remote:
            return database.fetch_assessment_by_id(self.db_path, assessment_id)
        res = (
            auth.get_client()
            .table("assessments")
            .select("*")
            .eq("id", assessment_id)
            .limit(1)
            .execute()
        )
        if not res.data:
            return None
        r = res.data[0]
        return (r["id"], r["product_name"], r["manufacturer"], r["risk_rating"],
                r["template_name"], json.dumps(r["data_json"], ensure_ascii=False),
                _short_ts(r["created_at"]))

    # ------------------------------------------------------- free-trial usage
    def profile(self) -> Optional[dict]:
        """The user's profile row (plan, extractions_used, free_limit, subscription_status, ...)
        or None in local mode."""
        if not self.remote:
            return None
        user = auth.current_user()
        res = (
            auth.get_client()
            .table("profiles")
            .select("*")  # works before and after supabase/stripe.sql has been run
            .eq("id", user["id"])
            .limit(1)
            .execute()
        )
        return res.data[0] if res.data else None

    def use_extraction(self) -> bool:
        """
        Count one AI extraction. False if the user's free trial is used up.
        The check runs inside Postgres, so it can't be bypassed from the browser.
        """
        if not self.remote:
            return True
        res = auth.get_client().rpc("use_extraction").execute()
        return bool(res.data)
