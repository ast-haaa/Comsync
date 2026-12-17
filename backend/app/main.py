"""FastAPI application entry point for ShiftRelay."""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
import logging

from fastapi import FastAPI, HTTPException, Query, WebSocket, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agent.voice import handle_voice_websocket, verify_live_models
from app.config import get_settings
from app.database import check_database_health, init_db
from app.schemas import HealthResponse, SessionCreate, SessionResponse
from app.services import create_session, end_session

settings = get_settings()

logging.basicConfig(
    level=getattr(logging, settings.log_level),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("shiftrelay")


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Initialize SQLite schema and verify runtime configuration on startup."""
    current_settings = get_settings()
    try:
        tables = init_db(current_settings.sqlite_path)
        logger.info(
            "ShiftRelay backend started (tables=%s, voice_configured=%s, timezone=%s)",
            tables,
            current_settings.voice_provider_configured,
            current_settings.app_timezone,
        )
    except Exception:
        logger.exception("Database initialization failed during startup.")
    yield


app = FastAPI(
    title="ShiftRelay API",
    description="Voice-first operational handover agent backend.",
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", response_model=HealthResponse, tags=["system"])
def health_check() -> JSONResponse:
    """Report backend, SQLite schema, and voice provider configuration status."""
    current_settings = get_settings()
    timestamp_utc = datetime.now(timezone.utc)

    try:
        connected, schema_ready, tables = check_database_health(current_settings.sqlite_path)
    except Exception as exc:
        logger.error("Health check database failure: %s", exc)
        payload = HealthResponse(
            status="error",
            service="shiftrelay-backend",
            phase="2-voice",
            database="error",
            schema_ready=False,
            tables=[],
            voice_provider_configured=current_settings.voice_provider_configured,
            voice_model=current_settings.gemini_live_model or None,
            timezone=current_settings.app_timezone,
            timestamp_utc=timestamp_utc,
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=payload.model_dump(mode="json"),
        )

    is_healthy = connected and schema_ready
    payload = HealthResponse(
        status="ok" if is_healthy else "degraded",
        service="shiftrelay-backend",
        phase="2-voice",
        database="connected" if connected else "unavailable",
        schema_ready=schema_ready,
        tables=tables,
        voice_provider_configured=current_settings.voice_provider_configured,
        voice_model=current_settings.gemini_live_model or None,
        timezone=current_settings.app_timezone,
        timestamp_utc=timestamp_utc,
    )
    return JSONResponse(
        status_code=status.HTTP_200_OK if is_healthy else status.HTTP_503_SERVICE_UNAVAILABLE,
        content=payload.model_dump(mode="json"),
    )


@app.get("/api/voice/status", tags=["voice"])
def voice_status(verify: bool = Query(default=False)) -> dict:
    """Inspect configured Gemini Live provider status and optionally verify live models."""
    current_settings = get_settings()
    if verify:
        return verify_live_models(current_settings)
    return {
        "configured": current_settings.voice_provider_configured,
        "verified": False,
        "configured_model": current_settings.gemini_live_model,
        "api_version": current_settings.gemini_api_version,
        "voice_name": current_settings.gemini_voice_name,
    }


@app.post(
    "/api/sessions",
    response_model=SessionResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["sessions"],
)
def start_session(payload: SessionCreate) -> SessionResponse:
    """Create a new outgoing or incoming shift handover session."""
    current_settings = get_settings()
    return create_session(current_settings.sqlite_path, payload)


@app.post("/api/sessions/{session_id}/end", response_model=SessionResponse, tags=["sessions"])
def finish_session(session_id: str) -> SessionResponse:
    """End an active shift handover session."""
    current_settings = get_settings()
    session = end_session(current_settings.sqlite_path, session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Session '{session_id}' not found.",
        )
    return session


@app.websocket("/ws/voice/{session_id}")
async def voice_websocket_endpoint(websocket: WebSocket, session_id: str) -> None:
    """Full-duplex WebSocket streaming PCM audio and transcripts for Relay."""
    current_settings = get_settings()
    live_connector = getattr(app.state, "live_connector", None)
    await handle_voice_websocket(
        websocket,
        session_id,
        current_settings,
        live_connector=live_connector,
    )
