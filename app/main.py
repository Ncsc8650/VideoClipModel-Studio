"""VideoClipModel Studio (05) - FastAPI Entrypoint."""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from app import database as db_mod
from app.config import get_settings
from app.database import init_db
from app.routers import auth, ecosystem, flowforge, n8n, studio
from app.services.auth_service import seed_default_admin_if_configured
from app.services.job_manager import job_manager


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    settings.ensure_dirs()
    init_db()
    db = db_mod.SessionLocal()
    try:
        seed_default_admin_if_configured(db)
        if os.getenv("DISABLE_AUTO_JSON_SYNC", "").lower() not in ("1", "true", "yes"):
            from app.services.json_sync import sync_all_integration_jsons

            sync_all_integration_jsons(app=_app, db=db)
    finally:
        db.close()
    job_manager.bind_loop(asyncio.get_running_loop())
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    settings.ensure_dirs()

    app = FastAPI(
        title=f"{settings.app_name} (05)",
        version=settings.app_version,
        description=(
            "Hybrid AI Video & FFmpeg Assembly Studio — Connects 01 VoiceStudio, 02 PicModel, "
            "03 MusicForge, 04 FlowForge, and n8n."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Mount static UI, uploaded media, and rendered outputs
    if settings.static_path.exists():
        app.mount("/static", StaticFiles(directory=str(settings.static_path)), name="static")
    app.mount("/media", StaticFiles(directory=str(settings.media_path)), name="media")
    app.mount("/outputs", StaticFiles(directory=str(settings.outputs_path)), name="outputs")

    # Register Routers
    app.include_router(auth.router)
    app.include_router(flowforge.router)
    app.include_router(studio.router)
    app.include_router(ecosystem.router)
    app.include_router(n8n.router)

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def index():
        html_file = settings.static_path / "index.html"
        if html_file.exists():
            return HTMLResponse(
                content=html_file.read_text(encoding="utf-8"),
                headers={"Cache-Control": "no-store, max-age=0"},
            )
        return HTMLResponse("<h1>VideoClipModel Studio (05)</h1><p>Open <a href='/docs'>/docs</a></p>")

    return app


app = create_app()
