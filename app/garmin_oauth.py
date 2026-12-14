"""Official Garmin Connect Developer Program OAuth 2.0 (PKCE) & Wellness/Activity API client.

Implements:
- PKCE S256 challenge generation & authorization URL construction (connect.garmin.com/oauth2Confirm)
- Authorization code -> access/refresh token exchange (diauth.garmin.com/di-oauth2-service/oauth/token)
- Activity & daily wellness normalization into Garmin Wrapped's analyze_garmin_data() schema
- In-memory webhook buffer so Garmin backfill push callbacks feed directly into active sync jobs
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import secrets
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import requests

logger = logging.getLogger("garmin_wrapped.oauth")

GARMIN_AUTHORIZE_URL = "https://connect.garmin.com/oauth2Confirm"
GARMIN_TOKEN_URL = "https://diauth.garmin.com/di-oauth2-service/oauth/token"
GARMIN_API_BASE = "https://apis.garmin.com/wellness-api/rest"


def is_oauth_configured() -> bool:
    return bool((os.getenv("GARMIN_CLIENT_ID") or "").strip() and (os.getenv("GARMIN_CLIENT_SECRET") or "").strip())


def get_oauth_credentials() -> tuple[str, str]:
    cid = (os.getenv("GARMIN_CLIENT_ID") or "").strip()
    csec = (os.getenv("GARMIN_CLIENT_SECRET") or "").strip()
    return cid, csec


def generate_pkce_pair() -> tuple[str, str]:
    """Return (code_verifier, code_challenge) for OAuth2 PKCE S256."""
    verifier = secrets.token_urlsafe(64)[:96]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def build_authorize_url(*, client_id: str, redirect_uri: str, state: str, code_challenge: str) -> str:
    params = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    return f"{GARMIN_AUTHORIZE_URL}?{urlencode(params)}"


def exchange_code_for_token(
    *,
    client_id: str,
    client_secret: str,
    code: str,
    code_verifier: str,
    redirect_uri: str,
) -> dict[str, Any]:
    """Exchange OAuth2 authorization code + PKCE verifier for Garmin access/refresh tokens."""
    resp = requests.post(
        GARMIN_TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "code_verifier": code_verifier,
            "redirect_uri": redirect_uri,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        timeout=15.0,
    )
    resp.raise_for_status()
    return resp.json()


def fetch_garmin_user_id(access_token: str) -> str | None:
    """Fetch the opaque Garmin Connect API userId for the authenticated token."""
    try:
        resp = requests.get(
            f"{GARMIN_API_BASE}/user/id",
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
            timeout=10.0,
        )
        if resp.status_code == 200:
            data = resp.json() or {}
            return str(data.get("userId") or "").strip() or None
    except Exception as exc:
        logger.debug("Garmin user/id lookup failed: %s", exc)
    return None


def normalize_wellness_activity(raw: dict[str, Any]) -> dict[str, Any]:
    """Convert a Garmin Wellness/Activity API summary object into analyzer.py's activity format."""
    start_sec = raw.get("startTimeInSeconds")
    offset_sec = int(raw.get("startTimeOffsetInSeconds") or 0)
    start_local = None
    if isinstance(start_sec, (int, float)):
        dt = datetime.fromtimestamp(float(start_sec) + offset_sec, tz=timezone.utc)
        start_local = dt.strftime("%Y-%m-%d %H:%M:%S")

    act_type = str(raw.get("activityType") or "other").lower()
    out: dict[str, Any] = {
        "activityId": raw.get("activityId") or raw.get("summaryId"),
        "activityName": raw.get("activityName") or act_type.replace("_", " ").title(),
        "activityType": {"typeKey": act_type},
        "startTimeLocal": start_local,
        "distance": float(raw.get("distanceInMeters") or 0.0),
        "duration": float(raw.get("durationInSeconds") or 0.0),
        "elevationGain": float(raw.get("totalElevationGainInMeters") or 0.0),
        "calories": float(raw.get("activeKilocalories") or 0.0),
        "averageSpeed": float(raw.get("averageSpeedInMetersPerSecond") or 0.0),
        "averageHR": raw.get("averageHeartRateInBeatsPerMinute"),
        "maxHR": raw.get("maxHeartRateInBeatsPerMinute"),
    }
    if raw.get("startingLatitudeInDegree") is not None and raw.get("startingLongitudeInDegree") is not None:
        out["startLatitude"] = raw.get("startingLatitudeInDegree")
        out["startLongitude"] = raw.get("startingLongitudeInDegree")
    return out


class OAuthWebhookBuffer:
    """Short-lived in-memory buffer for Garmin Activity/Health push & backfill webhook payloads."""

    def __init__(self, ttl_seconds: int = 900) -> None:
        self._ttl = ttl_seconds
        self._lock = threading.Lock()
        self._activities: dict[str, list[dict[str, Any]]] = {}
        self._dailies: dict[str, list[dict[str, Any]]] = {}
        self._sleeps: dict[str, list[dict[str, Any]]] = {}
        self._timestamps: dict[str, float] = {}

    def ingest_webhook(self, payload: dict[str, Any]) -> int:
        """Ingest Garmin webhook JSON (activities, dailies, sleeps) keyed by userId."""
        count = 0
        now = time.monotonic()
        with self._lock:
            self._purge_locked(now)
            for item in payload.get("activities") or []:
                uid = str(item.get("userId") or "").strip()
                if uid:
                    self._activities.setdefault(uid, []).append(normalize_wellness_activity(item))
                    self._timestamps[uid] = now
                    count += 1
            for item in payload.get("dailies") or []:
                uid = str(item.get("userId") or "").strip()
                if uid:
                    self._dailies.setdefault(uid, []).append(item)
                    self._timestamps[uid] = now
                    count += 1
            for item in payload.get("sleeps") or []:
                uid = str(item.get("userId") or "").strip()
                if uid:
                    self._sleeps.setdefault(uid, []).append(item)
                    self._timestamps[uid] = now
                    count += 1
        return count

    def get_for_user(self, user_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        with self._lock:
            self._purge_locked(time.monotonic())
            return (
                list(self._activities.get(user_id, [])),
                list(self._dailies.get(user_id, [])),
                list(self._sleeps.get(user_id, [])),
            )

    def clear_user(self, user_id: str) -> None:
        with self._lock:
            self._activities.pop(user_id, None)
            self._dailies.pop(user_id, None)
            self._sleeps.pop(user_id, None)
            self._timestamps.pop(user_id, None)

    def _purge_locked(self, now: float) -> None:
        expired = [uid for uid, ts in self._timestamps.items() if now - ts > self._ttl]
        for uid in expired:
            self._activities.pop(uid, None)
            self._dailies.pop(uid, None)
            self._sleeps.pop(uid, None)
            self._timestamps.pop(uid, None)


def trigger_garmin_backfill(access_token: str, days: int = 365) -> None:
    """Request historical activity & daily backfill from Garmin Wellness API (90-day chunks)."""
    end_dt = datetime.now(timezone.utc)
    start_dt = end_dt - timedelta(days=days)
    headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
    cursor = start_dt
    while cursor < end_dt:
        chunk_end = min(cursor + timedelta(days=89), end_dt)
        params = {
            "summaryStartTimeInSeconds": int(cursor.timestamp()),
            "summaryEndTimeInSeconds": int(chunk_end.timestamp()),
        }
        for ep in ("backfill/activities", "backfill/dailies", "backfill/sleeps"):
            try:
                requests.get(f"{GARMIN_API_BASE}/{ep}", params=params, headers=headers, timeout=8.0)
            except Exception:
                pass
        cursor = chunk_end + timedelta(seconds=1)


def pull_recent_oauth_activities(access_token: str, days: int = 30) -> list[dict[str, Any]]:
    """Best-effort direct pull of recent activities (Garmin upload window APIs)."""
    end_dt = datetime.now(timezone.utc)
    start_dt = end_dt - timedelta(days=days)
    headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
    acts: list[dict[str, Any]] = []
    # Garmin upload window endpoints accept up to 24h per pull; also check backfill webhook buffer
    try:
        resp = requests.get(
            f"{GARMIN_API_BASE}/activities",
            params={
                "uploadStartTimeInSeconds": int((end_dt - timedelta(hours=24)).timestamp()),
                "uploadEndTimeInSeconds": int(end_dt.timestamp()),
            },
            headers=headers,
            timeout=10.0,
        )
        if resp.status_code == 200 and isinstance(resp.json(), list):
            for item in resp.json():
                acts.append(normalize_wellness_activity(item))
    except Exception:
        pass
    return acts
