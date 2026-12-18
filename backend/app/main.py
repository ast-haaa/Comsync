"""FastAPI application entry point for ShiftRelay."""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
import logging

from fastapi import FastAPI, HTTPException, Query, WebSocket, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agent.voice import (
    handle_voice_websocket,
    notify_ui_proposal_decision,
    verify_live_models,
)
from app.config import get_settings
from app.database import check_database_health, init_db
from app.models import TaskPriority, TaskStatus
from app.schemas import (
    HandoverLatestResponse,
    HandoverResponse,
    HealthResponse,
    ProposalDecisionResponse,
    SessionCreate,
    SessionResponse,
    TaskResponse,
    TaskUpdate,
)
from app.services import (
    ConflictError,
    NotFoundError,
    ValidationDomainError,
    cancel_pending_action,
    confirm_pending_action,
    create_session,
    end_session,
    get_handover,
    get_latest_handover_with_live_tasks,
    get_task,
    list_handovers,
    list_tasks,
    update_task_record,
)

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
    version="0.3.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", tags=["system"])
def root_info() -> dict[str, str]:
    """Provide basic service discovery links at the backend root."""
    return {
        "service": "shiftrelay-backend",
        "status": "ok",
        "health": "/health",
        "docs": "/docs",
    }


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
            phase="3-tools",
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
        phase="3-tools",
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


@app.get("/api/tasks", response_model=list[TaskResponse], tags=["tasks"])
def get_tasks_list(
    status_filter: TaskStatus | None = Query(default=None, alias="status"),
    location: str | None = Query(default=None),
    priority: TaskPriority | None = Query(default=None),
    asset_identifier: str | None = Query(default=None),
    assigned_to: str | None = Query(default=None),
    q: str | None = Query(default=None),
) -> list[TaskResponse]:
    """List operational tasks with optional filters."""
    current_settings = get_settings()
    return list_tasks(
        current_settings.sqlite_path,
        status=status_filter,
        location=location,
        priority=priority,
        asset_identifier=asset_identifier,
        assigned_to=assigned_to,
        search_query=q,
    )


@app.get("/api/tasks/{task_id}", response_model=TaskResponse, tags=["tasks"])
def get_task_detail(task_id: int) -> TaskResponse:
    """Retrieve a single operational task by ID."""
    current_settings = get_settings()
    task = get_task(current_settings.sqlite_path, task_id)
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task #{task_id} not found.",
        )
    return task


@app.patch("/api/tasks/{task_id}", response_model=TaskResponse, tags=["tasks"])
def patch_task(task_id: int, payload: TaskUpdate) -> TaskResponse:
    """Update an operational task manually using the shared validation logic."""
    current_settings = get_settings()
    try:
        return update_task_record(current_settings.sqlite_path, task_id, payload)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValidationDomainError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except Exception as exc:
        logger.exception("Failed to update task #%s", task_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database failure while updating task.",
        ) from exc


@app.get("/api/handovers", response_model=list[HandoverResponse], tags=["handovers"])
def get_handovers_list() -> list[HandoverResponse]:
    """List saved historical handover snapshots newest-first."""
    current_settings = get_settings()
    return list_handovers(current_settings.sqlite_path)


@app.get(
    "/api/handovers/latest",
    response_model=HandoverLatestResponse,
    tags=["handovers"],
)
def get_latest_handover() -> HandoverLatestResponse:
    """Retrieve the latest handover snapshot paired with live database task states."""
    current_settings = get_settings()
    return get_latest_handover_with_live_tasks(current_settings.sqlite_path)


@app.get("/api/handovers/{handover_id}", response_model=HandoverResponse, tags=["handovers"])
def get_handover_detail(handover_id: int) -> HandoverResponse:
    """Retrieve a specific handover snapshot by ID."""
    current_settings = get_settings()
    handover = get_handover(current_settings.sqlite_path, handover_id)
    if handover is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Handover #{handover_id} not found.",
        )
    return handover


@app.post(
    "/api/proposals/{proposal_id}/confirm",
    response_model=ProposalDecisionResponse,
    tags=["proposals"],
)
async def confirm_proposal_endpoint(proposal_id: str) -> ProposalDecisionResponse:
    """Confirm and commit a pending proposal transactionally with idempotency."""
    current_settings = get_settings()
    try:
        decision = confirm_pending_action(current_settings.sqlite_path, proposal_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValidationDomainError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except Exception as exc:
        logger.exception("Database write failed while confirming proposal %s", proposal_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database failure while committing proposal; no changes were saved.",
        ) from exc

    await notify_ui_proposal_decision(decision)
    return decision


@app.post(
    "/api/proposals/{proposal_id}/cancel",
    response_model=ProposalDecisionResponse,
    tags=["proposals"],
)
async def cancel_proposal_endpoint(proposal_id: str) -> ProposalDecisionResponse:
    """Cancel a pending proposal without modifying operational records."""
    current_settings = get_settings()
    try:
        decision = cancel_pending_action(current_settings.sqlite_path, proposal_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Failed while cancelling proposal %s", proposal_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database failure while cancelling proposal.",
        ) from exc

    await notify_ui_proposal_decision(decision)
    return decision


@app.websocket("/ws/voice/{session_id}")
async def voice_websocket_endpoint(websocket: WebSocket, session_id: str) -> None:
    """Full-duplex WebSocket streaming PCM audio, transcripts, and tool events."""
    current_settings = get_settings()
    live_connector = getattr(app.state, "live_connector", None)
    await handle_voice_websocket(
        websocket,
        session_id,
        current_settings,
        live_connector=live_connector,
    )
