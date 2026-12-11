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
                    payload_json TEXT NOT NULL,
                    account_hash TEXT,
                    auth_verifier TEXT
                )
                """
            )
            # Safe schema migration for existing SQLite databases
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(wrapped_reports)").fetchall()}
            if "account_hash" not in cols:
                conn.execute("ALTER TABLE wrapped_reports ADD COLUMN account_hash TEXT")
            if "auth_verifier" not in cols:
                conn.execute("ALTER TABLE wrapped_reports ADD COLUMN auth_verifier TEXT")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_wrapped_account_hash ON wrapped_reports (account_hash, created_at DESC)"
            )
            conn.commit()

    def save(
        self,
        payload: dict[str, Any],
        is_demo: bool = False,
        *,
        account_hash: str | None = None,
        auth_verifier: str | None = None,
    ) -> str:
        """Persist a Wrapped report and return its URL-safe share ID."""
        share_id = secrets.token_urlsafe(8)
        year = int(payload.get("year", datetime.now(timezone.utc).year))
        created_at = datetime.now(timezone.utc).isoformat()
        stored = {**payload, "share_id": share_id, "is_demo": is_demo, "created_at": created_at}
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO wrapped_reports (share_id, year, is_demo, created_at, payload_json, account_hash, auth_verifier)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (share_id, year, 1 if is_demo else 0, created_at, json.dumps(stored), account_hash, auth_verifier),
            )
            conn.commit()
        return share_id

    def find_cached_candidates(self, account_hash: str) -> list[tuple[str, str]]:
        """Return (share_id, auth_verifier) pairs for matching account_hash, newest first."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT share_id, auth_verifier
                FROM wrapped_reports
                WHERE account_hash = ? AND is_demo = 0 AND auth_verifier IS NOT NULL
                ORDER BY created_at DESC
                LIMIT 5
                """,
                (account_hash,),
            ).fetchall()
        return [(r["share_id"], r["auth_verifier"]) for r in rows]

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
