"""FastAPI application entrypoint for PharmaLead AI."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import PROJECT_ROOT, settings
from app.database import Base, SessionLocal, engine
from app.routers import (
    analytics,
    assignment,
    auth,
    compliance,
    copilot,
    duplicates,
    leads,
    settings as settings_router,
)
from app.services.seed_service import seed_if_empty


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    if settings.AUTO_IMPORT_ON_START:
        db = SessionLocal()
        try:
            seed_if_empty(db)
        finally:
            db.close()
    yield


app = FastAPI(
    title="PharmaLead AI API",
    description=(
        "AI-Powered Lead Qualification, Intelligent Assignment, Opportunity Acceleration, "
        "and DPDP/UCPMP Compliance Platform for the Life Sciences & Pharmaceutical Industry."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(leads.router)
app.include_router(assignment.router)
app.include_router(duplicates.router)
app.include_router(copilot.router)
app.include_router(compliance.router)
app.include_router(analytics.router)
app.include_router(settings_router.router)


@app.get("/api/health", tags=["System"])
def health_check():
    return {
        "status": "healthy",
        "service": "PharmaLead AI",
        "version": "1.0.0",
        "as_of_date": settings.as_of_date.isoformat(),
    }


# Serve built Vite dist if present, otherwise serve frontend/ static SPA directly
FRONTEND_DIR: Path = (
    settings.FRONTEND_DIST_DIR
    if settings.FRONTEND_DIST_DIR.exists()
    else PROJECT_ROOT / "frontend"
)

if (FRONTEND_DIR / "assets").exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIR / "assets"), name="assets")
if (FRONTEND_DIR / "js").exists():
    app.mount("/js", StaticFiles(directory=FRONTEND_DIR / "js"), name="js")
if (FRONTEND_DIR / "css").exists():
    app.mount("/css", StaticFiles(directory=FRONTEND_DIR / "css"), name="css")


@app.get("/", include_in_schema=False)
def serve_index():
    index_file = FRONTEND_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return JSONResponse({"message": "PharmaLead AI API running. Visit /docs for OpenAPI UI."})


@app.get("/{full_path:path}", include_in_schema=False)
def spa_fallback(full_path: str):
    if full_path.startswith("api/"):
        return JSONResponse({"detail": "API route not found."}, status_code=404)
    candidate = FRONTEND_DIR / full_path
    if candidate.is_file():
        return FileResponse(candidate)
    index_file = FRONTEND_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return JSONResponse({"detail": "Not found."}, status_code=404)
