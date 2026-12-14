"""FastAPI entrypoint for Garmin Wrapped with Open Graph previews and lightweight metrics."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import html
import json
import os
import secrets
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.analyzer import analyze_garmin_data, first_name_only, refresh_report_archetype
from app.garmin_oauth import (
    OAuthWebhookBuffer,
    build_authorize_url,
    exchange_code_for_token,
    fetch_garmin_user_id,
    generate_pkce_pair,
    get_oauth_credentials,
    is_oauth_configured,
    pull_recent_oauth_activities,
    trigger_garmin_backfill,
)
from app.garmin_sync import SyncManager, _nominatim_reverse_geocode
from app.metrics_ui import render_metrics_html
from app.og_image import render_default_og_png, render_wrapped_og_png
from app.security import EphemeralVault, SlidingWindowRateLimiter
from app.storage import WrappedStore

ROOT_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT_DIR / "static"
DATA_DIR = Path(os.getenv("DATA_DIR", str(ROOT_DIR / "data")))

_BOT_UA_MARKERS = (
    "discordbot",
    "twitterbot",
    "slackbot",
    "facebookexternalhit",
    "linkedinbot",
    "whatsapp",
    "telegrambot",
    "embedly",
    "pinterest",
    "bot/",
    "crawler",
    "spider",
)
_ALLOWED_CLIENT_EVENTS = {"share_link", "share_png", "make_yours_click"}


class SyncRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=1, max_length=256)
    force_refresh: bool = False


class MfaRequest(BaseModel):
    code: str = Field(..., min_length=4, max_length=16)


class ClientEventRequest(BaseModel):
    event_type: str = Field(..., min_length=2, max_length=48)
    share_id: str | None = Field(default=None, max_length=32)


def _public_origin(request: Request) -> str:
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}".rstrip("/")


def _is_bot(request: Request) -> bool:
    ua = (request.headers.get("user-agent") or "").lower()
    return any(marker in ua for marker in _BOT_UA_MARKERS)


def _is_mobile(request: Request) -> bool:
    ua = (request.headers.get("user-agent") or "").lower()
    return any(tok in ua for tok in ("iphone", "ipad", "android", "mobile"))


def _extract_geo(request: Request) -> tuple[str | None, str | None, str | None]:
    country = (
        request.headers.get("cf-ipcountry")
        or request.headers.get("x-vercel-ip-country")
        or request.headers.get("x-country")
    )
    if country and country.upper() in ("XX", "T1"):
        country = None
    region = request.headers.get("cf-region") or request.headers.get("x-vercel-ip-country-region")
    city = request.headers.get("cf-ipcity") or request.headers.get("x-vercel-ip-city")
    return country, region, city


def _extract_referrer_host(request: Request) -> str | None:
    ref = request.headers.get("referer") or ""
    if not ref:
        return None
    try:
        ref_host = (urlparse(ref).hostname or "").lower()
        cur_host = (request.headers.get("host") or "").split(":")[0].lower()
        if not ref_host or ref_host == cur_host:
            return None
        return ref_host
    except Exception:
        return None


def _get_or_create_visitor_id(request: Request) -> tuple[str, bool]:
    existing = request.cookies.get("gw_vid")
    if existing and len(existing) >= 8:
        return existing[:64], False
    return secrets.token_urlsafe(12), True


def _build_og_tags(
    *,
    title: str,
    description: str,
    url: str,
    image_url: str,
    theme_color: str = "#007CC3",
) -> str:
    t = html.escape(title, quote=True)
    d = html.escape(description, quote=True)
    u = html.escape(url, quote=True)
    img = html.escape(image_url, quote=True)
    tc = html.escape(theme_color, quote=True)
    return (
        f'  <meta name="description" content="{d}">\n'
        f'  <meta property="og:type" content="website">\n'
        f'  <meta property="og:site_name" content="Garmin Wrapped">\n'
        f'  <meta property="og:title" content="{t}">\n'
        f'  <meta property="og:description" content="{d}">\n'
        f'  <meta property="og:url" content="{u}">\n'
        f'  <meta property="og:image" content="{img}">\n'
        f'  <meta property="og:image:type" content="image/png">\n'
        f'  <meta property="og:image:width" content="1200">\n'
        f'  <meta property="og:image:height" content="630">\n'
        f'  <meta name="twitter:card" content="summary_large_image">\n'
        f'  <meta name="twitter:title" content="{t}">\n'
        f'  <meta name="twitter:description" content="{d}">\n'
        f'  <meta name="twitter:image" content="{img}">\n'
        f'  <meta name="theme-color" id="theme-color-meta" content="{tc}">'
    )


def _compute_asset_version() -> str:
    """Short content hash across static assets to bust Cloudflare & browser caches on every deploy."""
    h = hashlib.sha256()
    for fname in ("styles.css", "app.js", "card-export.js"):
        p = STATIC_DIR / fname
        if p.exists():
            h.update(p.read_bytes())
    return h.hexdigest()[:10]


_ASSET_VERSION = _compute_asset_version()


def _render_index_with_meta(
    base_html: str,
    *,
    title: str,
    description: str,
    url: str,
    image_url: str,
    theme_color: str = "#007CC3",
) -> str:
    og_block = _build_og_tags(
        title=title,
        description=description,
        url=url,
        image_url=image_url,
        theme_color=theme_color,
    )
    out = base_html.replace(
        "<title>Garmin Wrapped — Your Year in Motion</title>",
        f"<title>{html.escape(title)}</title>\n{og_block}",
        1,
    )
    # Remove duplicate static theme-color tag if replaced
    out = out.replace('  <meta name="theme-color" id="theme-color-meta" content="#f5fbff">\n', "", 1)
    # Cache-bust static assets so Cloudflare / mobile browsers always load the latest JS & CSS
    out = out.replace('href="/static/styles.css"', f'href="/static/styles.css?v={_ASSET_VERSION}"')
    out = out.replace('src="/static/card-export.js"', f'src="/static/card-export.js?v={_ASSET_VERSION}"')
    out = out.replace('src="/static/app.js"', f'src="/static/app.js?v={_ASSET_VERSION}"')
    return out


def _sanitize_report_name(report: dict[str, Any] | None) -> dict[str, Any] | None:
    """Ensure saved reports never expose a last name and dynamically recompute archetype on read."""
    if not report:
        return report
    safe_name = first_name_only(report.get("athlete_name"))
    report["athlete_name"] = safe_name
    for slide in report.get("slides") or []:
        if isinstance(slide, dict) and "athlete_name" in slide:
            slide["athlete_name"] = first_name_only(slide.get("athlete_name"))
    return refresh_report_archetype(report)


def _check_admin_auth(request: Request) -> None:
    expected = (os.getenv("ADMIN_TOKEN") or "").strip()
    if not expected:
        client_host = request.client.host if request.client else ""
        if client_host in ("127.0.0.1", "::1", "testclient"):
            return
        raise HTTPException(
            status_code=503,
            detail="Set ADMIN_TOKEN environment variable to access /admin/metrics remotely.",
        )

    provided = (
        request.cookies.get("gw_admin")
        or request.headers.get("x-admin-token")
        or request.query_params.get("token")
        or ""
    )
    if not provided:
        auth = request.headers.get("authorization") or ""
        if auth.lower().startswith("bearer "):
            provided = auth[7:].strip()
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing admin token.")


_ADMIN_LOGIN_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Garmin Wrapped — Admin Login</title>
  <style>
    body{margin:0;min-height:100vh;display:grid;place-items:center;font-family:-apple-system,BlinkMacSystemFont,sans-serif;background:#f3f9ff;color:#0c1b2a;padding:20px}
    form{background:#fff;border:1px solid #d7e9f7;border-radius:18px;padding:24px;width:min(380px,100%);box-shadow:0 12px 30px rgba(0,76,122,.1)}
    h1{margin:0 0 12px;font-size:1.25rem}
    input{width:100%;box-sizing:border-box;padding:12px;border:1.5px solid #cfe3f4;border-radius:12px;font-size:1rem;margin-bottom:12px}
    button{width:100%;padding:12px;border:none;border-radius:12px;background:#007cc3;color:#fff;font-weight:700;font-size:1rem;cursor:pointer}
  </style>
</head>
<body>
  <form method="post" action="/admin/login">
    <h1>▲ Admin Metrics</h1>
    <input type="password" name="token" placeholder="Enter ADMIN_TOKEN" autocomplete="current-password" required>
    <button type="submit">Unlock Dashboard</button>
  </form>
</body>
</html>"""


def create_app(db_path: Path | str | None = None) -> FastAPI:
    app = FastAPI(title="Garmin Wrapped", version="1.2.0")
    vault = EphemeralVault(default_ttl_seconds=300)
    store = WrappedStore(db_path or (DATA_DIR / "wrapped.db"))
    sync_manager = SyncManager(vault=vault, store=store)

    app.state.vault = vault
    app.state.store = store
    app.state.sync_manager = sync_manager
    rate_limiter = SlidingWindowRateLimiter()
    app.state.rate_limiter = rate_limiter
    webhook_buffer = OAuthWebhookBuffer(ttl_seconds=1800)
    app.state.webhook_buffer = webhook_buffer
    og_cache: dict[str, bytes] = {}

    def _client_ip(request: Request) -> str:
        cf_ip = (request.headers.get("cf-connecting-ip") or "").strip()
        if cf_ip:
            return cf_ip
        xff = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        if xff:
            return xff
        return request.client.host if request.client else "unknown"

    def _enforce_rate_limit(request: Request, bucket: str, max_requests: int, window_seconds: float) -> None:
        ip = _client_ip(request)
        if not rate_limiter.allow(f"{bucket}:{ip}", max_requests=max_requests, window_seconds=window_seconds):
            raise HTTPException(status_code=429, detail="Too many requests. Please try again in a few minutes.")

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "geolocation=(), camera=(), microphone=()")
        return response

    def _base_html() -> str:
        return (STATIC_DIR / "index.html").read_text(encoding="utf-8")

    def _track(request: Request, event_type: str, visitor_id: str, share_id: str | None = None) -> None:
        if _is_bot(request):
            return
        country, region, city = _extract_geo(request)
        store.record_event(
            event_type=event_type,
            visitor_id=visitor_id,
            share_id=share_id,
            country=country,
            region=region,
            city=city,
            referrer_host=_extract_referrer_host(request),
            is_mobile=_is_mobile(request),
        )

    @app.get("/", include_in_schema=False)
    async def index(request: Request) -> HTMLResponse:
        origin = _public_origin(request)
        visitor_id, is_new = _get_or_create_visitor_id(request)
        _track(request, "landing_view", visitor_id)

        rendered = _render_index_with_meta(
            _base_html(),
            title="Garmin Wrapped — Your Year in Motion",
            description="Turn your last 365 days of Garmin runs, rides, sleep, readiness, and heatmaps into a bright, shareable story.",
            url=f"{origin}/",
            image_url=f"{origin}/og/default.png",
            theme_color="#007CC3",
        )
        resp = HTMLResponse(rendered)
        if is_new:
            resp.set_cookie("gw_vid", visitor_id, max_age=60 * 60 * 24 * 365, httponly=True, samesite="lax")
        return resp

    @app.get("/w/{share_id}", include_in_schema=False)
    async def shared_page(share_id: str, request: Request) -> HTMLResponse:
        origin = _public_origin(request)
        visitor_id, is_new = _get_or_create_visitor_id(request)
        units = "metric" if request.query_params.get("units", "").lower() == "metric" else "imperial"
        slide_param = (request.query_params.get("slide") or "").strip().lower()[:32] or None
        report = _sanitize_report_name(store.get(share_id))

        qs_parts = []
        valid_slide = None
        if report:
            _track(request, "shared_view", visitor_id, share_id=share_id)
            year = report.get("year", 2026)
            athlete = report.get("athlete_name") or "Garmin Athlete"
            slides = report.get("slides") or []
            intro = next((s for s in slides if s.get("id") == "intro"), {})
            finale = next((s for s in slides if s.get("id") == "finale"), {})
            if slide_param:
                valid_slide = next((s for s in slides if s.get("id") == slide_param), None)

            if valid_slide and valid_slide.get("id") != "finale":
                qs_parts.append(f"slide={valid_slide['id']}")
                kicker = valid_slide.get("kicker") or "Garmin Wrapped"
                s_title = valid_slide.get("title") or kicker
                title = f"{athlete}'s {year} Garmin Wrapped — {s_title}"
                desc = (
                    valid_slide.get("insight")
                    or valid_slide.get("comparison")
                    or valid_slide.get("fun_fact")
                    or (valid_slide.get("archetype") or {}).get("tagline")
                    or f"{kicker}: {s_title}. Tap to explore the full {year} Garmin Wrapped!"
                )
            else:
                arch = (finale.get("archetype") or {}).get("title") or "Year in Motion"
                title = f"{athlete}'s {year} Garmin Wrapped — {arch}"
                if units == "imperial":
                    miles = round(float(intro.get("total_miles") or float(intro.get("total_km", 0) or 0) * 0.621371), 1)
                    dist_txt = f"{miles:,} mi"
                else:
                    dist_txt = f"{intro.get('total_km', 0):,} km"
                desc = (
                    f"{intro.get('total_activities', 0)} activities • "
                    f"{intro.get('total_hours', 0)} hrs • "
                    f"{dist_txt} • "
                    f"{finale.get('longest_streak', 0)}-day streak. See the full story!"
                )
            if units == "metric":
                qs_parts.append("units=metric")
            qs = f"?{'&'.join(qs_parts)}" if qs_parts else ""
            image_url = f"{origin}/og/{share_id}.png{qs}"
        else:
            qs = "?units=metric" if units == "metric" else ""
            title = "Garmin Wrapped — Your Year in Motion"
            desc = "Turn your last 365 days of Garmin fitness data into a bright, shareable story."
            image_url = f"{origin}/og/default.png"

        rendered = _render_index_with_meta(
            _base_html(),
            title=title,
            description=desc,
            url=f"{origin}/w/{share_id}{qs}",
            image_url=image_url,
            theme_color="#007CC3",
        )
        resp = HTMLResponse(rendered)
        if is_new:
            resp.set_cookie("gw_vid", visitor_id, max_age=60 * 60 * 24 * 365, httponly=True, samesite="lax")
        return resp

    @app.get("/og/default.png", include_in_schema=False)
    async def og_default_image() -> Response:
        if "default" not in og_cache:
            og_cache["default"] = await asyncio.to_thread(render_default_og_png)
        return Response(
            content=og_cache["default"],
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @app.get("/og/{share_id}.png", include_in_schema=False)
    async def og_wrapped_image(share_id: str, request: Request) -> Response:
        units = "metric" if request.query_params.get("units", "").lower() == "metric" else "imperial"
        slide_id = (request.query_params.get("slide") or "").strip().lower()[:32] or None
        cache_key = f"{share_id}:{units}:{slide_id or 'default'}"
        if cache_key not in og_cache:
            report = _sanitize_report_name(store.get(share_id))
            if not report:
                return await og_default_image()
            og_cache[cache_key] = await asyncio.to_thread(
                render_wrapped_og_png, report, units=units, slide_id=slide_id
            )
            if len(og_cache) > 400:
                og_cache.clear()
        return Response(
            content=og_cache[cache_key],
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/config")
    async def public_config() -> dict[str, Any]:
        return {"oauth_enabled": is_oauth_configured()}

    @app.get("/auth/garmin", include_in_schema=False)
    async def garmin_oauth_start(request: Request) -> RedirectResponse:
        if not is_oauth_configured():
            return RedirectResponse(url="/?oauth_error=not_configured", status_code=302)

        client_id, _ = get_oauth_credentials()
        origin = _public_origin(request)
        redirect_uri = (os.getenv("GARMIN_REDIRECT_URI") or "").strip() or f"{origin}/auth/garmin/callback"
        state = secrets.token_urlsafe(24)
        code_verifier, code_challenge = generate_pkce_pair()
        visitor_id, _ = _get_or_create_visitor_id(request)
        country, region, city = _extract_geo(request)

        vault.seal(
            f"oauth_state:{state}",
            {
                "code_verifier": code_verifier,
                "redirect_uri": redirect_uri,
                "analytics_meta": {
                    "visitor_id": visitor_id,
                    "country": country,
                    "region": region,
                    "city": city,
                    "referrer_host": _extract_referrer_host(request),
                    "is_mobile": _is_mobile(request),
                },
            },
            ttl_seconds=600,
        )
        auth_url = build_authorize_url(
            client_id=client_id,
            redirect_uri=redirect_uri,
            state=state,
            code_challenge=code_challenge,
        )
        return RedirectResponse(url=auth_url, status_code=302)

    @app.get("/auth/garmin/callback", include_in_schema=False)
    async def garmin_oauth_callback(request: Request) -> RedirectResponse:
        error = request.query_params.get("error")
        if error:
            return RedirectResponse(url="/?oauth_error=denied", status_code=302)

        code = (request.query_params.get("code") or "").strip()
        state = (request.query_params.get("state") or "").strip()
        if not code or not state:
            return RedirectResponse(url="/?oauth_error=missing_code", status_code=302)

        sealed_state = vault.pop(f"oauth_state:{state}")
        if not sealed_state:
            return RedirectResponse(url="/?oauth_error=invalid_state", status_code=302)

        client_id, client_secret = get_oauth_credentials()
        if not client_id or not client_secret:
            return RedirectResponse(url="/?oauth_error=not_configured", status_code=302)

        try:
            token_data = await asyncio.to_thread(
                exchange_code_for_token,
                client_id=client_id,
                client_secret=client_secret,
                code=code,
                code_verifier=sealed_state["code_verifier"],
                redirect_uri=sealed_state["redirect_uri"],
            )
            access_token = str(token_data.get("access_token") or "").strip()
            if not access_token:
                raise ValueError("Missing access_token in Garmin token response")
        except Exception:
            return RedirectResponse(url="/?oauth_error=token_exchange_failed", status_code=302)

        # Launch background OAuth sync job using volatile AES-256-GCM sealed access token
        job = await sync_manager.start_oauth_sync(
            access_token=access_token,
            webhook_buffer=webhook_buffer,
            analytics_meta=sealed_state.get("analytics_meta"),
        )
        return RedirectResponse(url=f"/?oauth_job={job.job_id}", status_code=302)

    @app.post("/api/garmin/webhook")
    async def garmin_webhook(request: Request) -> dict[str, Any]:
        """Receive Garmin Activity/Health push & backfill webhook payloads."""
        _enforce_rate_limit(request, "webhook", max_requests=120, window_seconds=60.0)
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        keys = list(payload.keys()) if isinstance(payload, dict) else []
        ingested = webhook_buffer.ingest_webhook(payload if isinstance(payload, dict) else {})
        print(f"[garmin-webhook] POST /api/garmin/webhook keys={keys} ingested={ingested}", flush=True)
        return {"status": "ok", "ingested": ingested}

    @app.post("/api/garmin/deregister")
    async def garmin_deregister(request: Request) -> dict[str, str]:
        """Honor Garmin user deregistration callback by clearing any transient webhook buffers."""
        try:
            payload = await request.json()
            if isinstance(payload, dict):
                for item in payload.get("deregistrations") or []:
                    uid = str(item.get("userId") or "").strip()
                    if uid:
                        webhook_buffer.clear_user(uid)
        except Exception:
            pass
        return {"status": "ok"}

    @app.post("/api/events")
    async def track_client_event(body: ClientEventRequest, request: Request) -> dict[str, str]:
        _enforce_rate_limit(request, "events", max_requests=60, window_seconds=60.0)
        if body.event_type not in _ALLOWED_CLIENT_EVENTS:
            raise HTTPException(status_code=400, detail="Unsupported event type")
        visitor_id, _ = _get_or_create_visitor_id(request)
        _track(request, body.event_type, visitor_id, share_id=body.share_id)
        return {"status": "recorded"}

    @app.post("/api/sync")
    async def start_sync(body: SyncRequest, request: Request) -> dict[str, Any]:
        _enforce_rate_limit(request, "sync", max_requests=15, window_seconds=300.0)
        visitor_id, _ = _get_or_create_visitor_id(request)
        country, region, city = _extract_geo(request)
        meta = {
            "visitor_id": visitor_id,
            "country": country,
            "region": region,
            "city": city,
            "referrer_host": _extract_referrer_host(request),
            "is_mobile": _is_mobile(request),
        }
        job = await sync_manager.start_live_sync(
            body.email.strip(), body.password, force_refresh=body.force_refresh, analytics_meta=meta
        )
        return {
            "job_id": job.job_id,
            "status": job.status,
            "wrapped_id": job.wrapped_id,
            "share_url": job.share_url,
            "cached": job.status == "ready" and job.wrapped_id is not None,
        }

    @app.post("/api/sync/{job_id}/mfa")
    async def submit_mfa(job_id: str, body: MfaRequest, request: Request) -> dict[str, Any]:
        _enforce_rate_limit(request, "mfa", max_requests=15, window_seconds=300.0)
        try:
            job = await sync_manager.submit_mfa(job_id, body.code)
        except KeyError:
            raise HTTPException(status_code=404, detail="Sync job not found")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        return {"job_id": job.job_id, "status": job.status}

    @app.post("/api/demo")
    async def start_demo(request: Request) -> dict[str, Any]:
        _enforce_rate_limit(request, "demo", max_requests=10, window_seconds=300.0)
        visitor_id, _ = _get_or_create_visitor_id(request)
        country, region, city = _extract_geo(request)
        meta = {
            "visitor_id": visitor_id,
            "country": country,
            "region": region,
            "city": city,
            "referrer_host": _extract_referrer_host(request),
            "is_mobile": _is_mobile(request),
        }
        job = await sync_manager.start_demo_sync(analytics_meta=meta)
        return {"job_id": job.job_id, "status": job.status}

    @app.get("/api/jobs/{job_id}")
    async def get_job_status(job_id: str) -> dict[str, Any]:
        job = sync_manager.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Sync job not found")
        return job.to_dict()

    @app.get("/api/jobs/{job_id}/events")
    async def job_events(job_id: str, request: Request) -> StreamingResponse:
        queue = sync_manager.subscribe(job_id)
        if queue is None:
            raise HTTPException(status_code=404, detail="Sync job not found")

        async def event_stream():
            try:
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        payload = await asyncio.wait_for(queue.get(), timeout=15.0)
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
                        continue
                    yield f"data: {json.dumps(payload)}\n\n"
                    if payload.get("status") in ("ready", "error"):
                        break
            finally:
                sync_manager.unsubscribe(job_id, queue)

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/wrapped/{share_id}")
    async def get_wrapped(share_id: str) -> dict[str, Any]:
        report = _sanitize_report_name(store.get(share_id))
        if not report:
            raise HTTPException(status_code=404, detail="Wrapped report not found")
        return report

    @app.get("/api/admin/metrics")
    async def admin_metrics_json(request: Request) -> dict[str, Any]:
        _check_admin_auth(request)
        return store.get_metrics_summary()

    @app.get("/admin/metrics", include_in_schema=False)
    async def admin_metrics_page(request: Request) -> HTMLResponse:
        try:
            _check_admin_auth(request)
        except HTTPException as exc:
            if exc.status_code == 401 and "token" not in request.query_params:
                return HTMLResponse(_ADMIN_LOGIN_HTML, status_code=401)
            raise
        return HTMLResponse(render_metrics_html(store.get_metrics_summary()))

    @app.post("/admin/login", include_in_schema=False)
    async def admin_login(request: Request) -> Response:
        _enforce_rate_limit(request, "admin_login", max_requests=10, window_seconds=300.0)
        expected = (os.getenv("ADMIN_TOKEN") or "").strip()
        if not expected:
            raise HTTPException(status_code=503, detail="ADMIN_TOKEN not configured.")
        body_bytes = await request.body()
        from urllib.parse import parse_qs

        form = parse_qs(body_bytes.decode("utf-8", errors="ignore"))
        token = (form.get("token") or [""])[0].strip()
        if not token or not hmac.compare_digest(token, expected):
            return HTMLResponse(_ADMIN_LOGIN_HTML, status_code=401)
        resp = RedirectResponse(url="/admin/metrics", status_code=303)
        resp.set_cookie(
            "gw_admin",
            token,
            max_age=60 * 60 * 24 * 7,
            httponly=True,
            secure=_public_origin(request).startswith("https://"),
            samesite="strict",
        )
        return resp

    return app


app = create_app()
