"""Shared persistence and business logic services for ShiftRelay."""

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from uuid import uuid4

from app.database import get_db_connection
from app.models import SessionMode
from app.schemas import SessionCreate, SessionResponse


def _utc_now() -> datetime:
    """Return current UTC timestamp."""
    return datetime.now(timezone.utc)


def _to_iso(dt: datetime) -> str:
    """Serialize timezone-aware datetime to ISO-8601 UTC string."""
    return dt.astimezone(timezone.utc).isoformat()


def _parse_iso(value: str) -> datetime:
    """Parse stored ISO-8601 timestamp string into timezone-aware UTC datetime."""
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _row_to_session(row: sqlite3.Row) -> SessionResponse:
    """Map a SQLite sessions row to SessionResponse."""
    return SessionResponse(
        id=row["id"],
        display_name=row["display_name"],
        mode=SessionMode(row["mode"]),
        started_at=_parse_iso(row["started_at"]),
        ended_at=_parse_iso(row["ended_at"]) if row["ended_at"] else None,
    )


def create_session(db_path: Path, payload: SessionCreate) -> SessionResponse:
    """Create and persist a new handover demonstration session."""
    session_id = f"ses_{uuid4().hex[:12]}"
    started_at = _utc_now()

    with get_db_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO sessions (id, display_name, mode, started_at, ended_at)
            VALUES (?, ?, ?, ?, NULL)
            """,
            (session_id, payload.display_name, payload.mode.value, _to_iso(started_at)),
        )
        row = conn.execute(
            "SELECT id, display_name, mode, started_at, ended_at FROM sessions WHERE id = ?",
            (session_id,),
        ).fetchone()

    if row is None:
        raise RuntimeError("Failed to retrieve newly created session.")
    return _row_to_session(row)


def get_session(db_path: Path, session_id: str) -> SessionResponse | None:
    """Retrieve a session record by ID."""
    with get_db_connection(db_path) as conn:
        row = conn.execute(
            "SELECT id, display_name, mode, started_at, ended_at FROM sessions WHERE id = ?",
            (session_id,),
        ).fetchone()
    return _row_to_session(row) if row is not None else None


def end_session(db_path: Path, session_id: str) -> SessionResponse | None:
    """Mark an active session as ended (idempotent if already ended)."""
    with get_db_connection(db_path) as conn:
        row = conn.execute(
            "SELECT id, display_name, mode, started_at, ended_at FROM sessions WHERE id = ?",
            (session_id,),
        ).fetchone()
        if row is None:
            return None
        if row["ended_at"] is not None:
            return _row_to_session(row)

        ended_at_iso = _to_iso(_utc_now())
        conn.execute(
            "UPDATE sessions SET ended_at = ? WHERE id = ?",
            (ended_at_iso, session_id),
        )
        updated = conn.execute(
            "SELECT id, display_name, mode, started_at, ended_at FROM sessions WHERE id = ?",
            (session_id,),
        ).fetchone()

    if updated is None:
        raise RuntimeError("Failed to retrieve ended session.")
    return _row_to_session(updated)
