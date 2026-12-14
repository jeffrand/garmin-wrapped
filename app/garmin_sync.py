"""Background Garmin Connect sync orchestrator with encrypted credentials, MFA, and SSE notifications."""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import requests
from garminconnect import (
    Garmin,
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)

from app.analyzer import analyze_garmin_data, build_demo_wrapped
from app.garmin_oauth import (
    OAuthWebhookBuffer,
    fetch_garmin_user_id,
    pull_recent_oauth_activities,
    trigger_garmin_backfill,
)
from app.security import (
    EphemeralVault,
    compute_account_hash,
    create_password_verifier,
    verify_password,
)
from app.storage import WrappedStore

logger = logging.getLogger("garmin_wrapped.sync")


def _nominatim_reverse_geocode(lat: float, lon: float) -> dict[str, str] | None:
    """Resolve coarse lat/lon (~1km rounded) to city, state, and country via OpenStreetMap Nominatim."""
    try:
        resp = requests.get(
            "https://nominatim.openstreetmap.org/reverse",
            params={"format": "jsonv2", "lat": f"{lat:.2f}", "lon": f"{lon:.2f}", "zoom": "10"},
            headers={"User-Agent": "GarminWrapped/1.0"},
            timeout=2.5,
        )
        if resp.status_code != 200:
            return None
        addr = (resp.json() or {}).get("address") or {}
        return {
            "city": addr.get("city") or addr.get("town") or addr.get("village") or addr.get("county") or "",
            "state": addr.get("state") or "",
            "country": addr.get("country") or "",
            "country_code": addr.get("country_code") or "",
        }
    except Exception:
        return None


@dataclass
class SyncJob:
    job_id: str
    status: str = "queued"
    progress: int = 0
    message: str = "Queued for background sync…"
    wrapped_id: str | None = None
    share_url: str | None = None
    error: str | None = None
    created_at: float = field(default_factory=time.monotonic)
    subscribers: list[asyncio.Queue[dict[str, Any]]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "status": self.status,
            "progress": self.progress,
            "message": self.message,
            "wrapped_id": self.wrapped_id,
            "share_url": self.share_url,
            "error": self.error,
        }


class SyncManager:
    """Manages background Garmin data sync jobs and pushes SSE updates to clients."""

    def __init__(
        self,
        vault: EphemeralVault,
        store: WrappedStore,
        *,
        oauth_max_wait_seconds: float = 300.0,
        oauth_settle_seconds: float = 8.0,
        oauth_poll_interval: float = 2.0,
    ) -> None:
        self.vault = vault
        self.store = store
        self.oauth_max_wait_seconds = oauth_max_wait_seconds
        self.oauth_settle_seconds = oauth_settle_seconds
        self.oauth_poll_interval = oauth_poll_interval
        self._jobs: dict[str, SyncJob] = {}
        self._loop: asyncio.AbstractEventLoop | None = None

    def get_job(self, job_id: str) -> SyncJob | None:
        self._prune_old_jobs()
        return self._jobs.get(job_id)

    def _prune_old_jobs(self, max_age_seconds: float = 3600.0) -> None:
        now = time.monotonic()
        stale = [
            jid
            for jid, j in self._jobs.items()
            if (now - j.created_at) > max_age_seconds and not j.subscribers
        ]
        for jid in stale:
            self._jobs.pop(jid, None)

    def subscribe(self, job_id: str) -> asyncio.Queue[dict[str, Any]] | None:
        job = self._jobs.get(job_id)
        if not job:
            return None
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        job.subscribers.append(q)
        q.put_nowait(job.to_dict())
        return q

    def unsubscribe(self, job_id: str, q: asyncio.Queue[dict[str, Any]]) -> None:
        job = self._jobs.get(job_id)
        if job and q in job.subscribers:
            job.subscribers.remove(q)

    def _emit(
        self,
        job: SyncJob,
        *,
        status: str | None = None,
        progress: int | None = None,
        message: str | None = None,
        wrapped_id: str | None = None,
        share_url: str | None = None,
        error: str | None = None,
    ) -> None:
        if status is not None:
            job.status = status
        if progress is not None:
            job.progress = progress
        if message is not None:
            job.message = message
        if wrapped_id is not None:
            job.wrapped_id = wrapped_id
        if share_url is not None:
            job.share_url = share_url
        if error is not None:
            job.error = error
        snapshot = job.to_dict()
        for q in list(job.subscribers):
            if self._loop and self._loop.is_running():
                self._loop.call_soon_threadsafe(q.put_nowait, snapshot)
            else:
                q.put_nowait(snapshot)

    async def start_live_sync(
        self,
        email: str,
        password: str,
        *,
        force_refresh: bool = False,
        analytics_meta: dict[str, Any] | None = None,
    ) -> SyncJob:
        """Check salted scrypt cache first; otherwise encrypt credentials in memory and launch Garmin sync."""
        self._loop = asyncio.get_running_loop()
        job_id = secrets.token_urlsafe(10)
        year = date.today().year
        account_hash = compute_account_hash(email, year)

        if not force_refresh:
            candidates = self.store.find_cached_candidates(account_hash)
            for cached_share_id, verifier in candidates:
                matched = await asyncio.to_thread(verify_password, password, verifier)
                if matched:
                    if analytics_meta and analytics_meta.get("visitor_id"):
                        self.store.record_event(
                            event_type="sync_cache_hit",
                            share_id=cached_share_id,
                            **analytics_meta,
                        )
                    job = SyncJob(
                        job_id=job_id,
                        status="ready",
                        progress=100,
                        message="Found your cached Garmin Wrapped — loaded instantly!",
                        wrapped_id=cached_share_id,
                        share_url=f"/w/{cached_share_id}",
                    )
                    self._jobs[job_id] = job
                    return job

        job = SyncJob(job_id=job_id, status="queued", progress=5, message="Credentials encrypted in memory. Starting sync…")
        self._jobs[job_id] = job

        # Compute salted scrypt verifier (one-way hash) for caching after Garmin login succeeds
        auth_verifier = await asyncio.to_thread(create_password_verifier, password)

        # Seal plaintext credentials in AES-256-GCM volatile memory; never touch disk or logs.
        self.vault.seal(
            f"cred:{job_id}",
            {
                "email": email,
                "password": password,
                "account_hash": account_hash,
                "auth_verifier": auth_verifier,
                "analytics_meta": analytics_meta,
            },
            ttl_seconds=180,
        )
        asyncio.create_task(self._run_live_job(job_id))
        return job

    async def submit_mfa(self, job_id: str, mfa_code: str) -> SyncJob:
        """Resume an MFA-paused Garmin login using the encrypted client_state."""
        self._loop = asyncio.get_running_loop()
        job = self._jobs.get(job_id)
        if not job:
            raise KeyError("Job not found")
        if job.status != "mfa_required":
            raise ValueError("Job is not waiting for MFA")
        if not self.vault.has(f"mfa:{job_id}"):
            self._emit(job, status="error", error="MFA session expired. Please sign in again.")
            raise ValueError("MFA session expired")

        self._emit(job, status="authenticating", progress=25, message="Verifying MFA code with Garmin…")
        asyncio.create_task(self._resume_mfa_job(job_id, mfa_code.strip()))
        return job

    async def start_demo_sync(self, *, analytics_meta: dict[str, Any] | None = None) -> SyncJob:
        """Run a fast background demo job so the user experiences the full async flow."""
        self._loop = asyncio.get_running_loop()
        job_id = secrets.token_urlsafe(10)
        job = SyncJob(job_id=job_id, status="queued", progress=10, message="Booting Demo Athlete dataset…")
        self._jobs[job_id] = job
        asyncio.create_task(self._run_demo_job(job_id, analytics_meta=analytics_meta))
        return job

    async def start_oauth_sync(
        self,
        *,
        access_token: str,
        webhook_buffer: OAuthWebhookBuffer,
        analytics_meta: dict[str, Any] | None = None,
    ) -> SyncJob:
        """Seal OAuth access token in volatile memory and launch background Wellness/Activity API sync."""
        self._loop = asyncio.get_running_loop()
        job_id = secrets.token_urlsafe(10)
        job = SyncJob(
            job_id=job_id,
            status="queued",
            progress=12,
            message="Connected with Garmin OAuth! Requesting your last year of data…",
        )
        self._jobs[job_id] = job
        self.vault.seal(
            f"oauth_tok:{job_id}",
            {"access_token": access_token, "analytics_meta": analytics_meta},
            ttl_seconds=300,
        )
        asyncio.create_task(self._run_oauth_job(job_id, webhook_buffer))
        return job

    async def _run_oauth_job(self, job_id: str, webhook_buffer: OAuthWebhookBuffer) -> None:
        job = self._jobs[job_id]
        try:
            sealed = self.vault.pop(f"oauth_tok:{job_id}")
            if not sealed or not sealed.get("access_token"):
                self._emit(job, status="error", error="OAuth session expired. Please sign in with Garmin again.")
                return
            access_token = sealed["access_token"]
            analytics_meta = sealed.get("analytics_meta")
            sealed.clear()

            self._emit(job, status="fetching_activities", progress=28, message="Identifying your Garmin Connect profile…")
            user_id = await asyncio.to_thread(fetch_garmin_user_id, access_token)

            self._emit(job, status="fetching_activities", progress=45, message="Requesting 365-day activity & health backfill from Garmin…")
            await asyncio.to_thread(trigger_garmin_backfill, access_token, 365)
            direct_acts = await asyncio.to_thread(pull_recent_oauth_activities, access_token, 30)

            # Wait up to 5 minutes (300s) for Garmin's async backfill webhooks,
            # streaming live counts and finishing early once batches settle.
            webhook_acts: list[dict[str, Any]] = []
            webhook_dailies: list[dict[str, Any]] = []
            if user_id:
                max_wait = self.oauth_max_wait_seconds
                settle_wait = self.oauth_settle_seconds
                poll_interval = self.oauth_poll_interval
                elapsed = 0.0
                quiet = 0.0
                last_total = 0

                while elapsed < max_wait:
                    webhook_acts, webhook_dailies, _ = webhook_buffer.get_for_user(user_id)
                    cur_total = len(webhook_acts) + len(webhook_dailies)

                    if cur_total > last_total:
                        last_total = cur_total
                        quiet = 0.0
                        pct = min(86, 48 + int((len(webhook_acts) / 200.0) * 38))
                        self._emit(
                            job,
                            status="fetching_daily",
                            progress=pct,
                            message=(
                                f"Received {len(webhook_acts)} activities"
                                + (f" & {len(webhook_dailies)} daily summaries" if webhook_dailies else "")
                                + " from Garmin… waiting for remaining months…"
                            ),
                        )
                    elif len(webhook_acts) > 0:
                        quiet += poll_interval
                        if quiet >= settle_wait:
                            break
                    else:
                        # Still waiting for first webhook batch from Garmin
                        mins_el = int(elapsed // 60)
                        secs_el = int(elapsed % 60)
                        time_txt = f"{mins_el}m {secs_el:02d}s" if mins_el else f"{secs_el}s"
                        pct = min(72, 46 + int((elapsed / max(max_wait, 1.0)) * 26))
                        self._emit(
                            job,
                            status="fetching_daily",
                            progress=pct,
                            message=f"Waiting for Garmin backfill ({time_txt} elapsed, up to 5 min)…",
                        )

                    await asyncio.sleep(poll_interval)
                    elapsed += poll_interval

            # Deduplicate combined activities
            seen_ids: set[Any] = set()
            all_acts: list[dict[str, Any]] = []
            for a in [*webhook_acts, *direct_acts]:
                aid = a.get("activityId")
                if aid and aid in seen_ids:
                    continue
                if aid:
                    seen_ids.add(aid)
                all_acts.append(a)

            if not all_acts:
                self._emit(
                    job,
                    status="error",
                    error="Garmin OAuth connected, but Garmin's backfill hasn't delivered activities yet (Garmin sends historical data asynchronously via webhook). Try again in a minute or use the direct login below.",
                    message="Waiting on Garmin historical backfill.",
                )
                return

            daily_steps = [
                {"calendarDate": d.get("calendarDate"), "totalSteps": d.get("steps")}
                for d in webhook_dailies
                if isinstance(d, dict) and d.get("steps")
            ]

            self._emit(job, status="analyzing", progress=90, message="Building your Garmin Wrapped slides…")
            today = date.today()
            one_year_ago = today - timedelta(days=365)
            report = await asyncio.to_thread(
                analyze_garmin_data,
                all_acts,
                daily_steps=daily_steps if daily_steps else None,
                reverse_geocode_fn=_nominatim_reverse_geocode,
                athlete_name="Garmin Athlete",
                period_label=f"{one_year_ago.strftime('%b %Y')} – {today.strftime('%b %Y')}",
                year=today.year,
            )
            share_id = self.store.save(report, is_demo=False)
            if analytics_meta and analytics_meta.get("visitor_id"):
                self.store.record_event(event_type="sync_live_complete", share_id=share_id, **analytics_meta)
            self._emit(
                job,
                status="ready",
                progress=100,
                message="Your Garmin Wrapped is ready!",
                wrapped_id=share_id,
                share_url=f"/w/{share_id}",
            )
        except Exception as exc:
            logger.warning("OAuth sync failed: %s", type(exc).__name__)
            self._emit(job, status="error", error=f"Garmin OAuth sync failed: {exc}", message="OAuth sync failed.")

    async def _run_demo_job(self, job_id: str, *, analytics_meta: dict[str, Any] | None = None) -> None:
        job = self._jobs[job_id]
        try:
            await asyncio.sleep(0.35)
            self._emit(job, status="fetching_activities", progress=40, message="Pulling 365 days of demo runs, rides & climbs…")
            await asyncio.sleep(0.4)
            self._emit(job, status="fetching_daily", progress=72, message="Crunching steps, sleep & Body Battery trends…")
            await asyncio.sleep(0.35)
            self._emit(job, status="analyzing", progress=90, message="Minting your Garmin Wrapped slides…")
            report = await asyncio.to_thread(build_demo_wrapped)
            share_id = self.store.save(report, is_demo=True)
            if analytics_meta and analytics_meta.get("visitor_id"):
                self.store.record_event(event_type="demo_complete", share_id=share_id, **analytics_meta)
            self._emit(
                job,
                status="ready",
                progress=100,
                message="Your Garmin Wrapped is ready!",
                wrapped_id=share_id,
                share_url=f"/w/{share_id}",
            )
        except Exception as exc:
            logger.exception("Demo sync failed")
            self._emit(job, status="error", error=str(exc), message="Demo generation failed.")

    async def _run_live_job(self, job_id: str) -> None:
        job = self._jobs[job_id]
        try:
            self._emit(job, status="authenticating", progress=15, message="Signing in to Garmin Connect…")
            creds = self.vault.pop(f"cred:{job_id}")
            if not creds:
                self._emit(job, status="error", error="Encrypted credentials expired before sync started.")
                return

            client = Garmin(creds["email"], creds["password"], return_on_mfa=True)
            account_hash = creds.get("account_hash")
            auth_verifier = creds.get("auth_verifier")
            analytics_meta = creds.get("analytics_meta")
            # Clear local dict reference promptly
            creds.clear()

            mfa_status, client_state = await asyncio.to_thread(client.login)
            if mfa_status == "needs_mfa":
                # Encrypt MFA session cookies in volatile memory with 5-min TTL
                self.vault.seal(
                    f"mfa:{job_id}",
                    {
                        "client_state": client_state,
                        "account_hash": account_hash,
                        "auth_verifier": auth_verifier,
                        "analytics_meta": analytics_meta,
                    },
                    ttl_seconds=300,
                )
                self._emit(
                    job,
                    status="mfa_required",
                    progress=20,
                    message="Garmin requested your 2-step verification (MFA) code.",
                )
                return

            await self._fetch_and_finalize(
                job, client, account_hash=account_hash, auth_verifier=auth_verifier, analytics_meta=analytics_meta
            )

        except GarminConnectAuthenticationError:
            self._emit(
                job,
                status="error",
                error="Garmin Connect rejected the email or password. Double-check your credentials and try again.",
                message="Authentication failed.",
            )
        except GarminConnectTooManyRequestsError:
            self._emit(
                job,
                status="error",
                error="Garmin rate-limited sign-in attempts. Wait a few minutes or try Demo Mode.",
                message="Rate limited by Garmin.",
            )
        except GarminConnectConnectionError as exc:
            self._emit(
                job,
                status="error",
                error=f"Could not reach Garmin Connect: {exc}",
                message="Connection error.",
            )
        except Exception as exc:
            logger.warning("Unexpected sync failure: %s", type(exc).__name__)
            self._emit(
                job,
                status="error",
                error=f"Sync failed: {exc}",
                message="Sync failed.",
            )

    async def _resume_mfa_job(self, job_id: str, mfa_code: str) -> None:
        job = self._jobs[job_id]
        try:
            sealed = self.vault.pop(f"mfa:{job_id}")
            if not sealed or "client_state" not in sealed:
                self._emit(job, status="error", error="MFA session expired. Please sign in again.")
                return
            client = Garmin()
            account_hash = sealed.get("account_hash")
            auth_verifier = sealed.get("auth_verifier")
            analytics_meta = sealed.get("analytics_meta")
            await asyncio.to_thread(client.resume_login, sealed["client_state"], mfa_code)
            sealed.clear()
            await self._fetch_and_finalize(
                job, client, account_hash=account_hash, auth_verifier=auth_verifier, analytics_meta=analytics_meta
            )
        except GarminConnectAuthenticationError:
            self._emit(
                job,
                status="error",
                error="Invalid MFA code or expired session. Please sign in again.",
                message="MFA verification failed.",
            )
        except Exception as exc:
            logger.warning("MFA resume failed: %s", type(exc).__name__)
            self._emit(job, status="error", error=f"MFA verification failed: {exc}", message="MFA failed.")

    async def _fetch_and_finalize(
        self,
        job: SyncJob,
        client: Garmin,
        *,
        account_hash: str | None = None,
        auth_verifier: str | None = None,
        analytics_meta: dict[str, Any] | None = None,
    ) -> None:
        self._emit(job, status="fetching_activities", progress=40, message="Fetching the last year of activities…")
        today = date.today()
        one_year_ago = today - timedelta(days=365)
        two_years_ago = today - timedelta(days=730)

        curr_acts = await asyncio.to_thread(
            client.get_activities_by_date, one_year_ago.isoformat(), today.isoformat()
        )
        curr_acts = curr_acts or []

        self._emit(job, status="fetching_activities", progress=58, message=f"Found {len(curr_acts)} activities. Checking prior year for YoY…")
        prev_acts: list[dict[str, Any]] = []
        try:
            prev_acts = await asyncio.to_thread(
                client.get_activities_by_date,
                two_years_ago.isoformat(),
                (one_year_ago - timedelta(days=1)).isoformat(),
            ) or []
        except Exception:
            prev_acts = []

        self._emit(job, status="fetching_daily", progress=75, message="Pulling steps, sleep scores, Training Readiness & recovery…")
        daily_steps, wellness, readiness_records = await asyncio.to_thread(
            self._fetch_optional_wellness, client, one_year_ago, today
        )

        athlete_name = "Garmin Athlete"
        try:
            name = getattr(client, "full_name", None) or getattr(client, "display_name", None)
            if isinstance(name, str) and name.strip():
                athlete_name = name.strip()
        except Exception:
            pass

        self._emit(job, status="analyzing", progress=92, message="Building your Garmin Wrapped slides…")
        report = await asyncio.to_thread(
            analyze_garmin_data,
            curr_acts,
            prev_year_activities=prev_acts if prev_acts else None,
            daily_steps=daily_steps if daily_steps else None,
            wellness=wellness if wellness else None,
            readiness_records=readiness_records if readiness_records else None,
            reverse_geocode_fn=_nominatim_reverse_geocode,
            athlete_name=athlete_name,
            period_label=f"{one_year_ago.strftime('%b %Y')} – {today.strftime('%b %Y')}",
            year=today.year,
        )
        share_id = self.store.save(
            report,
            is_demo=False,
            account_hash=account_hash,
            auth_verifier=auth_verifier,
        )
        if analytics_meta and analytics_meta.get("visitor_id"):
            self.store.record_event(event_type="sync_live_complete", share_id=share_id, **analytics_meta)
        self._emit(
            job,
            status="ready",
            progress=100,
            message="Your Garmin Wrapped is ready!",
            wrapped_id=share_id,
            share_url=f"/w/{share_id}",
        )

    def _fetch_optional_wellness(
        self, client: Garmin, start_d: date, end_d: date
    ) -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]]]:
        """Best-effort fetch of daily steps, resting HR, sleep score series, Training Readiness, and Body Battery."""
        daily_steps: list[dict[str, Any]] = []
        wellness: dict[str, Any] = {}
        readiness_records: list[dict[str, Any]] = []

        # Daily steps (chunked in 28-day windows)
        try:
            cursor = start_d
            while cursor <= end_d:
                chunk_end = min(cursor + timedelta(days=27), end_d)
                chunk = client.get_daily_steps(cursor.isoformat(), chunk_end.isoformat())
                if isinstance(chunk, list):
                    daily_steps.extend(chunk)
                cursor = chunk_end + timedelta(days=1)
        except Exception:
            pass

        # Resting HR (52 weeks)
        try:
            hr_weeks = client.get_weekly_heart_rate_stats(end_d.isoformat(), 52)
            if isinstance(hr_weeks, list):
                rhrs = [
                    float(w["value"])
                    for w in hr_weeks
                    if isinstance(w, dict) and isinstance(w.get("value"), (int, float)) and w["value"] > 30
                ]
                if rhrs:
                    wellness["avg_resting_hr"] = int(round(sum(rhrs) / len(rhrs)))
        except Exception:
            pass

        # Sleep scores (52 weeks -> monthly series + average)
        try:
            sleep_weeks = client.get_sleep_scores_weekly(end_d.isoformat(), 52)
            if isinstance(sleep_weeks, list):
                month_names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
                month_buckets: list[list[float]] = [[] for _ in range(12)]
                all_scores: list[float] = []
                for w in sleep_weeks:
                    if not isinstance(w, dict):
                        continue
                    val = w.get("overallScore") or w.get("value")
                    if not isinstance(val, (int, float)) or val <= 0:
                        continue
                    all_scores.append(float(val))
                    cal = w.get("calendarDate") or w.get("startDate") or ""
                    if len(str(cal)) >= 7:
                        try:
                            m_idx = int(str(cal)[5:7]) - 1
                            if 0 <= m_idx < 12:
                                month_buckets[m_idx].append(float(val))
                        except ValueError:
                            pass
                if all_scores:
                    wellness["avg_sleep_score"] = int(round(sum(all_scores) / len(all_scores)))
                series = [
                    {
                        "month": month_names[i],
                        "score": int(round(sum(month_buckets[i]) / len(month_buckets[i]))) if month_buckets[i] else None,
                    }
                    for i in range(12)
                ]
                if any(p["score"] is not None for p in series):
                    wellness["sleep_score_series"] = series
        except Exception:
            pass

        # Training Readiness (90-day chunks across the year; gracefully empty on watches without it)
        try:
            cursor = start_d
            while cursor <= end_d:
                chunk_end = min(cursor + timedelta(days=89), end_d)
                chunk = client.get_training_readiness_range(cursor.isoformat(), chunk_end.isoformat())
                if isinstance(chunk, list):
                    readiness_records.extend(chunk)
                cursor = chunk_end + timedelta(days=1)
        except Exception:
            pass

        # Body Battery (last 28 days sample for highs/lows)
        try:
            bb_start = max(start_d, end_d - timedelta(days=28))
            bb_days = client.get_body_battery(bb_start.isoformat(), end_d.isoformat())
            if isinstance(bb_days, list) and bb_days:
                highs, lows = [], []
                for item in bb_days:
                    vals = item.get("bodyBatteryValuesArray") if isinstance(item, dict) else None
                    if isinstance(vals, list):
                        nums = [v[1] for v in vals if isinstance(v, list) and len(v) > 1 and isinstance(v[1], (int, float))]
                        if nums:
                            highs.append(max(nums))
                            lows.append(min(nums))
                if highs:
                    wellness["avg_body_battery_high"] = int(round(sum(highs) / len(highs)))
                if lows:
                    wellness["avg_body_battery_low"] = int(round(sum(lows) / len(lows)))
        except Exception:
            pass

        return daily_steps, wellness, readiness_records
