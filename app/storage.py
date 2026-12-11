"""Lightweight SQLite store for shareable Garmin Wrapped snapshots.

Stores ONLY sanitized, aggregated Wrapped JSON payloads (never credentials,
session tokens, or raw GPS tracks).
"""

from __future__ import annotations

import json
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class WrappedStore:
    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS wrapped_reports (
                    share_id TEXT PRIMARY KEY,
                    year INTEGER NOT NULL,
                    is_demo INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def save(self, payload: dict[str, Any], is_demo: bool = False) -> str:
        """Persist a Wrapped report and return its URL-safe share ID."""
        share_id = secrets.token_urlsafe(8)
        year = int(payload.get("year", datetime.now(timezone.utc).year))
        created_at = datetime.now(timezone.utc).isoformat()
        stored = {**payload, "share_id": share_id, "is_demo": is_demo, "created_at": created_at}
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO wrapped_reports (share_id, year, is_demo, created_at, payload_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (share_id, year, 1 if is_demo else 0, created_at, json.dumps(stored)),
            )
            conn.commit()
        return share_id

    def get(self, share_id: str) -> dict[str, Any] | None:
        """Load a Wrapped report by its share ID."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM wrapped_reports WHERE share_id = ?",
                (share_id,),
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["payload_json"])
