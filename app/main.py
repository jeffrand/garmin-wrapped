"""FastAPI entrypoint for Garmin Wrapped."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.garmin_sync import SyncManager
from app.security import EphemeralVault
from app.storage import WrappedStore

ROOT_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT_DIR / "static"
DATA_DIR = Path(os.getenv("DATA_DIR", str(ROOT_DIR / "data")))


class SyncRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=1, max_length=256)
    force_refresh: bool = False


class MfaRequest(BaseModel):
    code: str = Field(..., min_length=4, max_length=16)


def create_app(db_path: Path | str | None = None) -> FastAPI:
    app = FastAPI(title="Garmin Wrapped", version="1.0.0")
    vault = EphemeralVault(default_ttl_seconds=300)
    store = WrappedStore(db_path or (DATA_DIR / "wrapped.db"))
    sync_manager = SyncManager(vault=vault, store=store)

    app.state.vault = vault
    app.state.store = store
    app.state.sync_manager = sync_manager

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/w/{share_id}", include_in_schema=False)
    async def shared_page(share_id: str) -> FileResponse:
        # Serve the SPA shell; frontend reads /w/{share_id} and hydrates from /api/wrapped/{share_id}
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/sync")
    async def start_sync(body: SyncRequest) -> dict[str, Any]:
        job = await sync_manager.start_live_sync(
            body.email.strip(), body.password, force_refresh=body.force_refresh
        )
        return {
            "job_id": job.job_id,
            "status": job.status,
            "wrapped_id": job.wrapped_id,
            "share_url": job.share_url,
            "cached": job.status == "ready" and job.wrapped_id is not None,
        }

    @app.post("/api/sync/{job_id}/mfa")
    async def submit_mfa(job_id: str, body: MfaRequest) -> dict[str, Any]:
        try:
            job = await sync_manager.submit_mfa(job_id, body.code)
        except KeyError:
            raise HTTPException(status_code=404, detail="Sync job not found")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        return {"job_id": job.job_id, "status": job.status}

    @app.post("/api/demo")
    async def start_demo() -> dict[str, Any]:
        job = await sync_manager.start_demo_sync()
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
        report = store.get(share_id)
        if not report:
            raise HTTPException(status_code=404, detail="Wrapped report not found")
        return report

    return app


app = create_app()
