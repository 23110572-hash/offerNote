from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from database.models import User
from app.security import get_current_user
from app.routers import analysis, auth, config, documents, facts, notes, users, workspaces

settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Creates any missing tables on startup; existing tables and data are left unchanged.
    from database import models  # noqa: F401  (registers every table)
    from database.connection import Base, engine

    Base.metadata.create_all(engine)
    yield


app = FastAPI(
    lifespan=lifespan,
    title="offerNote API",
    version="0.1.0",
    # Interactive API docs only in development.
    docs_url="/api/docs" if settings.environment == "development" else None,
    redoc_url=None,
    openapi_url="/api/openapi.json" if settings.environment == "development" else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if request.url.path.startswith("/api/") and "Cache-Control" not in response.headers:
        response.headers["Cache-Control"] = "no-store"
    if settings.cookie_secure:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


app.include_router(auth.router)
app.include_router(users.router)
app.include_router(workspaces.router)
app.include_router(documents.router)
app.include_router(facts.router)
app.include_router(analysis.router)
app.include_router(notes.router)
app.include_router(config.router)


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/system")
def system_status(_: User = Depends(get_current_user)):
    """Which optional providers are configured (keys themselves are never returned)."""
    from app.llm import llm_enabled

    return {"llm_enabled": llm_enabled(), "ocr_enabled": settings.ocr_enabled,
            "external_processing_max_level": settings.external_processing_max_level}
