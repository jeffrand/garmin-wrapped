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
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS analytics_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    visitor_id TEXT NOT NULL,
                    share_id TEXT,
                    country TEXT,
                    region TEXT,
                    city TEXT,
                    referrer_host TEXT,
                    is_mobile INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_analytics_created ON analytics_events (created_at DESC)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_analytics_visitor ON analytics_events (visitor_id, event_type)"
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

    def record_event(
        self,
        *,
        event_type: str,
        visitor_id: str,
        share_id: str | None = None,
        country: str | None = None,
        region: str | None = None,
        city: str | None = None,
        referrer_host: str | None = None,
        is_mobile: bool = False,
    ) -> None:
        """Persist a lightweight, IP-free analytics event."""
        created_at = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO analytics_events
                  (created_at, event_type, visitor_id, share_id, country, region, city, referrer_host, is_mobile)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    created_at,
                    event_type[:48],
                    visitor_id[:64],
                    share_id[:32] if share_id else None,
                    country[:64] if country else None,
                    region[:64] if region else None,
                    city[:64] if city else None,
                    referrer_host[:120] if referrer_host else None,
                    1 if is_mobile else 0,
                ),
            )
            conn.commit()

    def get_metrics_summary(self) -> dict[str, Any]:
        """Compute simple product & sharing metrics from SQLite."""
        with self._connect() as conn:
            # Report counts
            rep_row = conn.execute(
                """
                SELECT
                    SUM(CASE WHEN is_demo = 0 THEN 1 ELSE 0 END) AS live_reports,
                    SUM(CASE WHEN is_demo = 1 THEN 1 ELSE 0 END) AS demo_reports,
                    COUNT(DISTINCT CASE WHEN is_demo = 0 AND account_hash IS NOT NULL THEN account_hash END) AS unique_garmin_accounts
                FROM wrapped_reports
                """
            ).fetchone()

            # Unique visitors & event totals
            unique_visitors = conn.execute(
                "SELECT COUNT(DISTINCT visitor_id) AS c FROM analytics_events"
            ).fetchone()["c"]

            mobile_visitors = conn.execute(
                "SELECT COUNT(DISTINCT visitor_id) AS c FROM analytics_events WHERE is_mobile = 1"
            ).fetchone()["c"]

            events_by_type = {
                r["event_type"]: r["c"]
                for r in conn.execute(
                    "SELECT event_type, COUNT(*) AS c FROM analytics_events GROUP BY event_type ORDER BY c DESC"
                ).fetchall()
            }

            # Audience segments: synced users vs demo users vs shared-only viewers
            shared_viewers_total = conn.execute(
                "SELECT COUNT(DISTINCT visitor_id) AS c FROM analytics_events WHERE event_type = 'shared_view'"
            ).fetchone()["c"]

            shared_only_viewers = conn.execute(
                """
                SELECT COUNT(DISTINCT visitor_id) AS c
                FROM analytics_events
                WHERE event_type = 'shared_view'
                  AND visitor_id NOT IN (
                    SELECT DISTINCT visitor_id FROM analytics_events
                    WHERE event_type IN ('sync_live_complete', 'sync_cache_hit', 'demo_complete')
                  )
                """
            ).fetchone()["c"]

            shared_to_synced = conn.execute(
                """
                SELECT COUNT(DISTINCT visitor_id) AS c
                FROM analytics_events
                WHERE event_type = 'shared_view'
                  AND visitor_id IN (
                    SELECT DISTINCT visitor_id FROM analytics_events
                    WHERE event_type IN ('sync_live_complete', 'sync_cache_hit', 'demo_complete')
                  )
                """
            ).fetchone()["c"]

            synced_visitors = conn.execute(
                """
                SELECT COUNT(DISTINCT visitor_id) AS c
                FROM analytics_events
                WHERE event_type IN ('sync_live_complete', 'sync_cache_hit')
                """
            ).fetchone()["c"]

            # Shares
            share_link_count = events_by_type.get("share_link", 0)
            share_png_count = events_by_type.get("share_png", 0)
            total_shares = share_link_count + share_png_count

            # Locations (from Cloudflare/proxy geo headers)
            loc_rows = conn.execute(
                """
                SELECT
                    COALESCE(NULLIF(country, ''), 'Unknown') AS country,
                    COALESCE(NULLIF(region, ''), '') AS region,
                    COALESCE(NULLIF(city, ''), '') AS city,
                    COUNT(*) AS events,
                    COUNT(DISTINCT visitor_id) AS unique_visitors
                FROM analytics_events
                GROUP BY country, region, city
                ORDER BY unique_visitors DESC, events DESC
                LIMIT 15
                """
            ).fetchall()
            locations = [dict(r) for r in loc_rows]

            # Top shared links
            top_links_rows = conn.execute(
                """
                SELECT
                    share_id,
                    SUM(CASE WHEN event_type = 'shared_view' THEN 1 ELSE 0 END) AS views,
                    COUNT(DISTINCT CASE WHEN event_type = 'shared_view' THEN visitor_id END) AS unique_viewers,
                    SUM(CASE WHEN event_type IN ('share_link', 'share_png') THEN 1 ELSE 0 END) AS shares
                FROM analytics_events
                WHERE share_id IS NOT NULL AND share_id != ''
                GROUP BY share_id
                ORDER BY views DESC, shares DESC
                LIMIT 10
                """
            ).fetchall()
            top_shared_links = [dict(r) for r in top_links_rows]

            # Top referrers (e.g., discord.com, t.co, l.instagram.com)
            ref_rows = conn.execute(
                """
                SELECT referrer_host, COUNT(*) AS hits, COUNT(DISTINCT visitor_id) AS unique_visitors
                FROM analytics_events
                WHERE referrer_host IS NOT NULL AND referrer_host != ''
                GROUP BY referrer_host
                ORDER BY hits DESC
                LIMIT 10
                """
            ).fetchall()
            referrers = [dict(r) for r in ref_rows]

            # Recent activity feed (anonymized)
            recent_rows = conn.execute(
                """
                SELECT created_at, event_type, share_id, country, region, city, referrer_host, is_mobile
                FROM analytics_events
                ORDER BY id DESC
                LIMIT 25
                """
            ).fetchall()
            recent_events = [dict(r) for r in recent_rows]

            # Every created Wrapped link (newest first) with view/share counts
            all_rep_rows = conn.execute(
                """
                SELECT
                    w.share_id,
                    w.year,
                    w.is_demo,
                    w.created_at,
                    w.payload_json,
                    COALESCE(ev.views, 0) AS views,
                    COALESCE(ev.shares, 0) AS shares
                FROM wrapped_reports w
                LEFT JOIN (
                    SELECT
                        share_id,
                        SUM(CASE WHEN event_type = 'shared_view' THEN 1 ELSE 0 END) AS views,
                        SUM(CASE WHEN event_type IN ('share_link', 'share_png') THEN 1 ELSE 0 END) AS shares
                    FROM analytics_events
                    WHERE share_id IS NOT NULL AND share_id != ''
                    GROUP BY share_id
                ) ev ON ev.share_id = w.share_id
                ORDER BY w.created_at DESC
                LIMIT 200
                """
            ).fetchall()

            all_reports = []
            for r in all_rep_rows:
                try:
                    from app.analyzer import refresh_report_archetype

                    payload = refresh_report_archetype(json.loads(r["payload_json"]))
                except Exception:
                    payload = {}
                slides = payload.get("slides") or []
                intro = next((s for s in slides if isinstance(s, dict) and s.get("id") == "intro"), {})
                finale = next((s for s in slides if isinstance(s, dict) and s.get("id") == "finale"), {})
                raw_name = str(payload.get("athlete_name") or "Garmin Athlete").strip()
                first_name = "Garmin Athlete" if raw_name.lower() == "garmin athlete" else raw_name.split()[0]
                all_reports.append(
                    {
                        "share_id": r["share_id"],
                        "year": r["year"],
                        "is_demo": bool(r["is_demo"]),
                        "created_at": r["created_at"],
                        "athlete_name": first_name,
                        "archetype": (finale.get("archetype") or {}).get("title") or "",
                        "activities": intro.get("total_activities", 0),
                        "views": r["views"],
                        "shares": r["shares"],
                    }
                )

        return {
            "overview": {
                "unique_visitors": unique_visitors,
                "mobile_visitors": mobile_visitors,
                "unique_garmin_accounts": rep_row["unique_garmin_accounts"] or 0,
                "synced_visitors": synced_visitors,
                "live_reports": rep_row["live_reports"] or 0,
                "demo_reports": rep_row["demo_reports"] or 0,
                "total_shares": total_shares,
                "share_link_count": share_link_count,
                "share_png_count": share_png_count,
                "shared_viewers_total": shared_viewers_total,
                "shared_only_viewers": shared_only_viewers,
                "shared_to_creator_conversions": shared_to_synced,
            },
            "events_by_type": events_by_type,
            "locations": locations,
            "top_shared_links": top_shared_links,
            "all_reports": all_reports,
            "referrers": referrers,
            "recent_events": recent_events,
        }
