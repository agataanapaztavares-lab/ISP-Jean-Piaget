"""Aplicação FastAPI — ISP Jean Piaget de Benguela · Plataforma RH."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from .config import settings
from .database import Base, SessionLocal, engine
from .models import User
from .routers import (
    aggregate_reports, auth, audit_router, documents, entities, licenses,
    personnel, sync, timekeeping, users,
)
from .security import bootstrap_token_path, get_or_create_bootstrap_token

log = logging.getLogger("isp_rh")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Em produção usar `alembic upgrade head`; create_all garante arranque limpo da demonstração local.
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        count = db.execute(select(func.count(User.id))).scalar_one()
        if count == 0:
            token = get_or_create_bootstrap_token()
            log.warning("PRIMEIRO ACESSO: sem utilizadores. Token de bootstrap em %s", bootstrap_token_path())
            log.warning("Token de bootstrap: %s", token)
        else:
            path = bootstrap_token_path()
            if path.exists():
                path.unlink()
    yield


app = FastAPI(title=settings.app_name, version="0.2.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# personnel antes de entities: rotas específicas (/api/workers/search, /export) precedem /{entity_id}
for module in (auth, users, personnel, timekeeping, aggregate_reports, entities, documents, audit_router, licenses, sync):
    app.include_router(module.router)


@app.get("/api/health")
def health():
    from .deps import effective_license, utcnow
    with SessionLocal() as db:
        _, state = effective_license(db)
    return {"status": "ok", "timezone": settings.timezone, "server_time": utcnow().isoformat(), "license": state}


# Servir a PWA compilada (quando existir) no mesmo servidor de demonstração
FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if (FRONTEND_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
