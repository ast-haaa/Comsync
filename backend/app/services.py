"""Shared persistence and business logic services for ShiftRelay."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sqlite3
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.database import get_db_connection
from app.models import (
    ProposalActionType,
    ProposalStatus,
    SessionMode,
    TaskPriority,
    TaskStatus,
)
from app.schemas import (
    HandoverLatestResponse,
    HandoverResponse,
    PendingActionResponse,
    ProposalDecisionResponse,
    SessionCreate,
    SessionResponse,
    TaskCreate,
    TaskResponse,
    TaskUpdate,
)


class ShiftRelayServiceError(Exception):
    """Base domain error for ShiftRelay operations."""


class NotFoundError(ShiftRelayServiceError):
    """Raised when a requested entity does not exist."""


class ConflictError(ShiftRelayServiceError):
    """Raised when an operation conflicts with existing state."""


class ValidationDomainError(ShiftRelayServiceError):
    """Raised when deterministic validation fails."""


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


def _normalize_key(value: str | None) -> str:
    """Normalize identifiers/locations for deterministic comparison."""
    if not value:
        return ""
    return re.sub(r"\s+", " ", value.strip().lower())


def parse_deadline_iso(
    raw_value: str | datetime | None,
    app_timezone: str,
) -> datetime | None:
    """Parse and validate an explicit ISO-8601 deadline with date and time."""
    if raw_value is None:
        return None
    if isinstance(raw_value, datetime):
        if raw_value.tzinfo is None:
            return raw_value.replace(tzinfo=ZoneInfo(app_timezone)).astimezone(timezone.utc)
        return raw_value.astimezone(timezone.utc)

    cleaned = str(raw_value).strip()
    if not cleaned:
        return None

    # Require time component so ambiguous date-only or vague strings are clarified.
    if "T" not in cleaned and " " not in cleaned:
        raise ValidationDomainError(
            "Deadline must include both date and time in ISO-8601 format "
            "(e.g. 2026-12-18T09:00:00+05:30). Clarify the intended time with the user."
        )

    normalized = cleaned[:-1] + "+00:00" if cleaned.endswith("Z") else cleaned
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValidationDomainError(
            "Invalid deadline format. Use ISO-8601 date and time "
            "(e.g. 2026-12-18T09:00:00+05:30)."
        ) from exc

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo(app_timezone))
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


def _row_to_task(row: sqlite3.Row) -> TaskResponse:
    """Map a SQLite tasks row to TaskResponse."""
    return TaskResponse(
        id=int(row["id"]),
        title=row["title"],
        description=row["description"],
        location=row["location"],
        asset_identifier=row["asset_identifier"],
        status=TaskStatus(row["status"]),
        priority=TaskPriority(row["priority"]),
        priority_reason=row["priority_reason"],
        due_at=_parse_iso(row["due_at"]) if row["due_at"] else None,
        reported_by=row["reported_by"],
        assigned_to=row["assigned_to"] if "assigned_to" in row.keys() else None,
        resolution_notes=row["resolution_notes"],
        is_demo=bool(row["is_demo"]),
        created_at=_parse_iso(row["created_at"]),
        updated_at=_parse_iso(row["updated_at"]),
        resolved_at=_parse_iso(row["resolved_at"]) if row["resolved_at"] else None,
    )


def _row_to_handover(row: sqlite3.Row) -> HandoverResponse:
    """Map a SQLite handovers row to HandoverResponse."""
    return HandoverResponse(
        id=int(row["id"]),
        created_by=row["created_by"],
        summary=row["summary"],
        task_references=json.loads(row["task_references"] or "[]"),
        pending_tasks=json.loads(row["pending_tasks"] or "[]"),
        completed_tasks=json.loads(row["completed_tasks"] or "[]"),
        urgent_tasks=json.loads(row["urgent_tasks"] or "[]"),
        unresolved_questions=json.loads(row["unresolved_questions"] or "[]"),
        is_demo=bool(row["is_demo"]),
        created_at=_parse_iso(row["created_at"]),
    )


def _row_to_pending_action(row: sqlite3.Row) -> PendingActionResponse:
    """Map a SQLite pending_actions row to PendingActionResponse."""
    return PendingActionResponse(
        proposal_id=row["proposal_id"],
        session_id=row["session_id"],
        action_type=ProposalActionType(row["action_type"]),
        validated_payload=json.loads(row["validated_payload"]),
        confirmation_status=ProposalStatus(row["confirmation_status"]),
        result_payload=json.loads(row["result_payload"]) if row["result_payload"] else None,
        created_at=_parse_iso(row["created_at"]),
    )


# ---------------------------------------------------------------------------
# Session Operations
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Task Operations & Deterministic Validation
# ---------------------------------------------------------------------------


def list_tasks(
    db_path: Path,
    *,
    status: TaskStatus | None = None,
    location: str | None = None,
    priority: TaskPriority | None = None,
    asset_identifier: str | None = None,
    assigned_to: str | None = None,
    search_query: str | None = None,
) -> list[TaskResponse]:
    """List tasks from SQLite with optional deterministic filters."""
    clauses: list[str] = []
    params: list[Any] = []

    if status is not None:
        clauses.append("status = ?")
        params.append(status.value)
    if priority is not None:
        clauses.append("priority = ?")
        params.append(priority.value)
    if location and location.strip():
        clauses.append("LOWER(location) LIKE ?")
        params.append(f"%{location.strip().lower()}%")
    if asset_identifier and asset_identifier.strip():
        clauses.append("LOWER(COALESCE(asset_identifier, '')) LIKE ?")
        params.append(f"%{asset_identifier.strip().lower()}%")
    if assigned_to and assigned_to.strip():
        clauses.append("LOWER(COALESCE(assigned_to, '')) LIKE ?")
        params.append(f"%{assigned_to.strip().lower()}%")
    if search_query and search_query.strip():
        needle = f"%{search_query.strip().lower()}%"
        clauses.append(
            "("
            "LOWER(title) LIKE ? OR "
            "LOWER(description) LIKE ? OR "
            "LOWER(location) LIKE ? OR "
            "LOWER(COALESCE(asset_identifier, '')) LIKE ? OR "
            "LOWER(COALESCE(assigned_to, '')) LIKE ?"
            ")"
        )
        params.extend([needle, needle, needle, needle, needle])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
        SELECT *
        FROM tasks
        {where_sql}
        ORDER BY
            CASE status
                WHEN 'Open' THEN 0
                WHEN 'In Progress' THEN 1
                ELSE 2
            END ASC,
            CASE priority
                WHEN 'High' THEN 0
                WHEN 'Medium' THEN 1
                ELSE 2
            END ASC,
            CASE WHEN due_at IS NULL THEN 1 ELSE 0 END ASC,
            due_at ASC,
            created_at DESC
    """
    with get_db_connection(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_task(row) for row in rows]


def get_task(db_path: Path, task_id: int) -> TaskResponse | None:
    """Fetch a single task by numeric ID."""
    with get_db_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return _row_to_task(row) if row is not None else None


def find_duplicate_tasks(db_path: Path, candidate: TaskCreate) -> list[TaskResponse]:
    """Find active (non-resolved) tasks matching the candidate's location/asset or title."""
    active_tasks = [
        t
        for t in list_tasks(db_path)
        if t.status in (TaskStatus.OPEN, TaskStatus.IN_PROGRESS)
    ]
    cand_loc = _normalize_key(candidate.location)
    cand_asset = _normalize_key(candidate.asset_identifier)
    cand_title = _normalize_key(candidate.title)

    duplicates: list[TaskResponse] = []
    for existing in active_tasks:
        ex_loc = _normalize_key(existing.location)
        ex_asset = _normalize_key(existing.asset_identifier)
        ex_title = _normalize_key(existing.title)

        if cand_asset and ex_asset and cand_loc == ex_loc and cand_asset == ex_asset:
            duplicates.append(existing)
        elif cand_loc == ex_loc and cand_title == ex_title:
            duplicates.append(existing)

    return duplicates


def _insert_tasks_in_conn(
    conn: sqlite3.Connection,
    items: list[TaskCreate],
) -> list[TaskResponse]:
    """Insert one or more validated tasks inside an open transaction."""
    created: list[TaskResponse] = []
    now_iso = _to_iso(_utc_now())

    for item in items:
        due_iso = _to_iso(item.due_at) if item.due_at else None
        cursor = conn.execute(
            """
            INSERT INTO tasks (
                title, description, location, asset_identifier,
                status, priority, priority_reason, due_at,
                reported_by, assigned_to, resolution_notes, is_demo,
                created_at, updated_at, resolved_at
            )
            VALUES (?, ?, ?, ?, 'Open', ?, ?, ?, ?, ?, NULL, ?, ?, ?, NULL)
            """,
            (
                item.title,
                item.description,
                item.location,
                item.asset_identifier,
                item.priority.value,
                item.priority_reason,
                due_iso,
                item.reported_by,
                item.assigned_to,
                1 if item.is_demo else 0,
                now_iso,
                now_iso,
            ),
        )
        task_id = cursor.lastrowid
        row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            raise RuntimeError("Inserted task could not be retrieved.")
        created.append(_row_to_task(row))

    return created


def _update_task_in_conn(
    conn: sqlite3.Connection,
    task_id: int,
    updates: TaskUpdate,
) -> TaskResponse:
    """Apply validated updates to an existing task inside an open transaction."""
    existing_row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if existing_row is None:
        raise NotFoundError(f"Task #{task_id} does not exist.")

    existing = _row_to_task(existing_row)
    fields_set = updates.model_fields_set
    clearable_fields = {"priority_reason", "due_at", "assigned_to", "resolution_notes"}
    has_required_change = any(
        getattr(updates, field) is not None
        for field in ("title", "status", "description", "priority")
    )
    has_clearable_change = any(field in fields_set for field in clearable_fields)
    if not (has_required_change or has_clearable_change):
        raise ValidationDomainError("At least one valid update field must be provided.")

    next_title = updates.title if updates.title is not None else existing.title
    next_status = updates.status if updates.status is not None else existing.status
    next_description = (
        updates.description if updates.description is not None else existing.description
    )
    next_priority = updates.priority if updates.priority is not None else existing.priority
    next_priority_reason = (
        updates.priority_reason
        if "priority_reason" in fields_set
        else existing.priority_reason
    )
    next_due_at = updates.due_at if "due_at" in fields_set else existing.due_at
    next_assigned_to = (
        updates.assigned_to if "assigned_to" in fields_set else existing.assigned_to
    )
    next_resolution_notes = (
        updates.resolution_notes
        if "resolution_notes" in fields_set
        else existing.resolution_notes
    )

    now = _utc_now()
    if next_status == TaskStatus.RESOLVED:
        next_resolved_at = existing.resolved_at or now
    else:
        next_resolved_at = None

    conn.execute(
        """
        UPDATE tasks
        SET title = ?,
            status = ?,
            description = ?,
            priority = ?,
            priority_reason = ?,
            due_at = ?,
            assigned_to = ?,
            resolution_notes = ?,
            updated_at = ?,
            resolved_at = ?
        WHERE id = ?
        """,
        (
            next_title,
            next_status.value,
            next_description,
            next_priority.value,
            next_priority_reason,
            _to_iso(next_due_at) if next_due_at else None,
            next_assigned_to,
            next_resolution_notes,
            _to_iso(now),
            _to_iso(next_resolved_at) if next_resolved_at else None,
            task_id,
        ),
    )

    updated_row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if updated_row is None:
        raise RuntimeError(f"Updated task #{task_id} could not be retrieved.")
    return _row_to_task(updated_row)


def update_task_record(
    db_path: Path,
    task_id: int,
    updates: TaskUpdate,
) -> TaskResponse:
    """Update an existing task transactionally via shared validation logic."""
    with get_db_connection(db_path) as conn:
        return _update_task_in_conn(conn, task_id, updates)


def resolve_task_candidates(
    db_path: Path,
    *,
    task_id: int | None = None,
    location: str | None = None,
    asset_identifier: str | None = None,
    title_query: str | None = None,
) -> tuple[TaskResponse | None, list[TaskResponse]]:
    """Resolve a target task or return candidate matches when ambiguous."""
    if task_id is not None:
        task = get_task(db_path, task_id)
        return (task, [task] if task else [])

    has_hint = any(
        bool(val and val.strip()) for val in (location, asset_identifier, title_query)
    )
    if not has_hint:
        raise ValidationDomainError(
            "Provide task_id or at least one identifier (location, asset_identifier, or title_query)."
        )

    matches = list_tasks(
        db_path,
        location=location,
        asset_identifier=asset_identifier,
        search_query=title_query,
    )
    if not matches and asset_identifier and asset_identifier.strip() and not title_query:
        matches = list_tasks(
            db_path,
            location=location,
            search_query=asset_identifier,
        )
    if not matches and location and location.strip():
        loc_tail = re.sub(
            r"^(?:computer\s+|it\s+|network\s+)",
            "",
            location.strip(),
            flags=re.IGNORECASE,
        ).strip()
        if loc_tail and loc_tail.lower() != location.strip().lower():
            matches = list_tasks(
                db_path,
                location=loc_tail,
                asset_identifier=asset_identifier,
                search_query=title_query,
            )
            if not matches and asset_identifier and asset_identifier.strip() and not title_query:
                matches = list_tasks(
                    db_path,
                    location=loc_tail,
                    search_query=asset_identifier,
                )
    active_matches = [m for m in matches if m.status != TaskStatus.RESOLVED]
    candidates = active_matches if active_matches else matches

    if asset_identifier and asset_identifier.strip():
        target_asset = _normalize_key(asset_identifier)
        exact_asset_matches = [
            c for c in candidates if _normalize_key(c.asset_identifier) == target_asset
        ]
        if len(exact_asset_matches) == 1:
            return (exact_asset_matches[0], exact_asset_matches)
        if len(exact_asset_matches) > 1:
            return (None, exact_asset_matches)

    if len(candidates) == 1:
        return (candidates[0], candidates)
    return (None, candidates)


# ---------------------------------------------------------------------------
# Handover Snapshot Operations
# ---------------------------------------------------------------------------


def _serialize_task_snapshot(task: TaskResponse) -> dict[str, Any]:
    """Serialize a task into a concise JSON-compatible snapshot entry."""
    return {
        "id": task.id,
        "title": task.title,
        "description": task.description,
        "location": task.location,
        "asset_identifier": task.asset_identifier,
        "status": task.status.value,
        "priority": task.priority.value,
        "priority_reason": task.priority_reason,
        "due_at": _to_iso(task.due_at) if task.due_at else None,
        "reported_by": task.reported_by,
        "assigned_to": task.assigned_to,
        "resolution_notes": task.resolution_notes,
    }


def _create_handover_in_conn(
    conn: sqlite3.Connection,
    *,
    created_by: str | None,
    summary: str,
    unresolved_questions: list[str] | None = None,
    is_demo: bool = False,
) -> HandoverResponse:
    """Create a structured handover snapshot from actual SQLite tasks."""
    cleaned_summary = summary.strip()
    if len(cleaned_summary) < 2:
        raise ValidationDomainError("Handover summary cannot be blank.")

    rows = conn.execute(
        """
        SELECT *
        FROM tasks
        ORDER BY
            CASE status
                WHEN 'Open' THEN 0
                WHEN 'In Progress' THEN 1
                ELSE 2
            END ASC,
            CASE priority
                WHEN 'High' THEN 0
                WHEN 'Medium' THEN 1
                ELSE 2
            END ASC,
            created_at DESC
        """
    ).fetchall()
    all_tasks = [_row_to_task(row) for row in rows]

    now = _utc_now()
    urgent_cutoff = now + timedelta(hours=24)

    pending_tasks: list[dict[str, Any]] = []
    completed_tasks: list[dict[str, Any]] = []
    urgent_tasks: list[dict[str, Any]] = []
    task_references: list[int] = []

    for task in all_tasks:
        task_references.append(task.id)
        snap = _serialize_task_snapshot(task)
        if task.status == TaskStatus.RESOLVED:
            completed_tasks.append(snap)
        else:
            pending_tasks.append(snap)
            is_urgent = task.priority == TaskPriority.HIGH or (
                task.due_at is not None and task.due_at <= urgent_cutoff
            )
            if is_urgent:
                urgent_tasks.append(snap)

    cleaned_questions = [
        q.strip() for q in (unresolved_questions or []) if isinstance(q, str) and q.strip()
    ]
    created_at_iso = _to_iso(now)

    cursor = conn.execute(
        """
        INSERT INTO handovers (
            created_by, summary, task_references,
            pending_tasks, completed_tasks, urgent_tasks,
            unresolved_questions, is_demo, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            created_by.strip() if created_by and created_by.strip() else None,
            cleaned_summary,
            json.dumps(task_references),
            json.dumps(pending_tasks),
            json.dumps(completed_tasks),
            json.dumps(urgent_tasks),
            json.dumps(cleaned_questions),
            1 if is_demo else 0,
            created_at_iso,
        ),
    )
    handover_id = cursor.lastrowid
    inserted = conn.execute(
        "SELECT * FROM handovers WHERE id = ?", (handover_id,)
    ).fetchone()
    if inserted is None:
        raise RuntimeError("Inserted handover could not be retrieved.")
    return _row_to_handover(inserted)


def list_handovers(db_path: Path) -> list[HandoverResponse]:
    """List saved handover snapshots newest-first."""
    with get_db_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM handovers ORDER BY created_at DESC, id DESC"
        ).fetchall()
    return [_row_to_handover(row) for row in rows]


def get_handover(db_path: Path, handover_id: int) -> HandoverResponse | None:
    """Retrieve a handover snapshot by ID."""
    with get_db_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM handovers WHERE id = ?", (handover_id,)
        ).fetchone()
    return _row_to_handover(row) if row is not None else None


def get_latest_handover_with_live_tasks(db_path: Path) -> HandoverLatestResponse:
    """Return latest handover snapshot alongside live database task states."""
    handovers = list_handovers(db_path)
    latest = handovers[0] if handovers else None
    all_live_tasks = list_tasks(db_path)
    live_by_id = {task.id: task for task in all_live_tasks}
    current_open_tasks = [
        task for task in all_live_tasks if task.status != TaskStatus.RESOLVED
    ]

    if latest is None:
        return HandoverLatestResponse(
            handover=None,
            referenced_task_current_states=[],
            current_open_tasks=current_open_tasks,
            status_changes_since_handover=[],
        )

    referenced_states: list[TaskResponse] = []
    changes: list[dict[str, Any]] = []
    snapshot_status_by_id: dict[int, str] = {}

    for snap in latest.pending_tasks + latest.completed_tasks:
        snap_id = snap.get("id")
        if isinstance(snap_id, int) and snap.get("status"):
            snapshot_status_by_id[snap_id] = str(snap["status"])

    for task_id in latest.task_references:
        live = live_by_id.get(task_id)
        if live is None:
            continue
        referenced_states.append(live)
        prior_status = snapshot_status_by_id.get(task_id)
        if prior_status and prior_status != live.status.value:
            changes.append(
                {
                    "task_id": live.id,
                    "title": live.title,
                    "snapshot_status": prior_status,
                    "current_status": live.status.value,
                }
            )

    return HandoverLatestResponse(
        handover=latest,
        referenced_task_current_states=referenced_states,
        current_open_tasks=current_open_tasks,
        status_changes_since_handover=changes,
    )


# ---------------------------------------------------------------------------
# Pending-Action Confirmation Mechanism (Transactional + Idempotent)
# ---------------------------------------------------------------------------


def create_pending_action(
    db_path: Path,
    *,
    session_id: str,
    action_type: ProposalActionType,
    validated_payload: dict[str, Any],
) -> PendingActionResponse:
    """Persist a validated proposal awaiting explicit user confirmation."""
    session = get_session(db_path, session_id)
    if session is None:
        raise NotFoundError(f"Session '{session_id}' not found.")
    if session.ended_at is not None:
        raise ConflictError(f"Session '{session_id}' has already ended.")

    proposal_id = f"prop_{uuid4().hex[:12]}"
    created_at_iso = _to_iso(_utc_now())

    with get_db_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO pending_actions (
                proposal_id, session_id, action_type,
                validated_payload, confirmation_status, result_payload, created_at
            )
            VALUES (?, ?, ?, ?, 'pending', NULL, ?)
            """,
            (
                proposal_id,
                session_id,
                action_type.value,
                json.dumps(validated_payload),
                created_at_iso,
            ),
        )
        row = conn.execute(
            "SELECT * FROM pending_actions WHERE proposal_id = ?", (proposal_id,)
        ).fetchone()

    if row is None:
        raise RuntimeError("Failed to retrieve newly created proposal.")
    return _row_to_pending_action(row)


def get_pending_action(db_path: Path, proposal_id: str) -> PendingActionResponse | None:
    """Fetch a pending action proposal by ID."""
    with get_db_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM pending_actions WHERE proposal_id = ?", (proposal_id,)
        ).fetchone()
    return _row_to_pending_action(row) if row is not None else None


def get_latest_pending_action_for_session(
    db_path: Path,
    session_id: str,
) -> PendingActionResponse | None:
    """Fetch the most recent still-pending proposal for a session."""
    with get_db_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT *
            FROM pending_actions
            WHERE session_id = ? AND confirmation_status = 'pending'
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (session_id,),
        ).fetchone()
    return _row_to_pending_action(row) if row is not None else None


def confirm_pending_action(
    db_path: Path,
    proposal_id: str,
    *,
    session_id: str | None = None,
) -> ProposalDecisionResponse:
    """Atomically confirm and commit a pending proposal with idempotency."""
    conn = get_db_connection(db_path)
    with conn as active_conn:
        active_conn.execute("BEGIN IMMEDIATE;")
        row = active_conn.execute(
            "SELECT * FROM pending_actions WHERE proposal_id = ?", (proposal_id,)
        ).fetchone()
        if row is None:
            raise NotFoundError(f"Proposal '{proposal_id}' not found.")

        proposal = _row_to_pending_action(row)
        if session_id is not None and proposal.session_id != session_id:
            raise ConflictError("Proposal does not belong to the active session.")

        if proposal.confirmation_status == ProposalStatus.CONFIRMED:
            return ProposalDecisionResponse(
                proposal_id=proposal.proposal_id,
                session_id=proposal.session_id,
                action_type=proposal.action_type,
                confirmation_status=ProposalStatus.CONFIRMED,
                already_processed=True,
                result=proposal.result_payload,
                message="Proposal was already confirmed; no duplicate write performed.",
            )

        if proposal.confirmation_status == ProposalStatus.CANCELLED:
            raise ConflictError("Proposal was cancelled and cannot be confirmed.")
        if proposal.confirmation_status == ProposalStatus.FAILED:
            raise ConflictError("Proposal previously failed; create a new proposal.")

        cursor = active_conn.execute(
            """
            UPDATE pending_actions
            SET confirmation_status = 'confirmed'
            WHERE proposal_id = ? AND confirmation_status = 'pending'
            """,
            (proposal_id,),
        )
        if cursor.rowcount != 1:
            raise ConflictError("Proposal state changed concurrently; retry safely.")

        try:
            result_data: dict[str, Any]
            if proposal.action_type == ProposalActionType.CREATE_TASKS:
                task_models = [
                    TaskCreate.model_validate(item)
                    for item in proposal.validated_payload.get("tasks", [])
                ]
                created_tasks = _insert_tasks_in_conn(active_conn, task_models)
                result_data = {
                    "task_ids": [task.id for task in created_tasks],
                    "tasks": [task.model_dump(mode="json") for task in created_tasks],
                }
                summary_msg = (
                    f"Created {len(created_tasks)} task(s): "
                    + ", ".join(f"#{t.id}" for t in created_tasks)
                )
            elif proposal.action_type == ProposalActionType.UPDATE_TASK:
                updates = TaskUpdate.model_validate(proposal.validated_payload["updates"])
                raw_ids = proposal.validated_payload.get("task_ids")
                if isinstance(raw_ids, list) and len(raw_ids) > 0:
                    updated_tasks = [
                        _update_task_in_conn(active_conn, int(tid), updates)
                        for tid in raw_ids
                    ]
                    result_data = {
                        "task_ids": [t.id for t in updated_tasks],
                        "tasks": [t.model_dump(mode="json") for t in updated_tasks],
                    }
                    summary_msg = (
                        f"Updated {len(updated_tasks)} task(s): "
                        + ", ".join(f"#{t.id}" for t in updated_tasks)
                    )
                else:
                    target_id = int(proposal.validated_payload["task_id"])
                    updated_task = _update_task_in_conn(active_conn, target_id, updates)
                    result_data = {
                        "task": updated_task.model_dump(mode="json"),
                    }
                    summary_msg = (
                        f"Updated task #{updated_task.id} ({updated_task.status.value})."
                    )
            elif proposal.action_type == ProposalActionType.GENERATE_HANDOVER:
                handover = _create_handover_in_conn(
                    active_conn,
                    created_by=proposal.validated_payload.get("created_by"),
                    summary=proposal.validated_payload["summary"],
                    unresolved_questions=proposal.validated_payload.get(
                        "unresolved_questions", []
                    ),
                    is_demo=bool(proposal.validated_payload.get("is_demo", False)),
                )
                result_data = {
                    "handover_id": handover.id,
                    "handover": handover.model_dump(mode="json"),
                }
                summary_msg = f"Saved handover #{handover.id}."
            else:
                raise ValidationDomainError(
                    f"Unsupported proposal action type: {proposal.action_type}"
                )

            active_conn.execute(
                "UPDATE pending_actions SET result_payload = ? WHERE proposal_id = ?",
                (json.dumps(result_data), proposal_id),
            )
            return ProposalDecisionResponse(
                proposal_id=proposal.proposal_id,
                session_id=proposal.session_id,
                action_type=proposal.action_type,
                confirmation_status=ProposalStatus.CONFIRMED,
                already_processed=False,
                result=result_data,
                message=summary_msg,
            )
        except Exception:
            # Transaction rolls back automatically on context exit; best-effort failure mark
            raise


def cancel_pending_action(
    db_path: Path,
    proposal_id: str,
    *,
    session_id: str | None = None,
) -> ProposalDecisionResponse:
    """Cancel a pending confirmation proposal without performing database writes."""
    with get_db_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM pending_actions WHERE proposal_id = ?", (proposal_id,)
        ).fetchone()
        if row is None:
            raise NotFoundError(f"Proposal '{proposal_id}' not found.")

        proposal = _row_to_pending_action(row)
        if session_id is not None and proposal.session_id != session_id:
            raise ConflictError("Proposal does not belong to the active session.")

        if proposal.confirmation_status == ProposalStatus.CANCELLED:
            return ProposalDecisionResponse(
                proposal_id=proposal.proposal_id,
                session_id=proposal.session_id,
                action_type=proposal.action_type,
                confirmation_status=ProposalStatus.CANCELLED,
                already_processed=True,
                result=None,
                message="Proposal was already cancelled.",
            )

        if proposal.confirmation_status == ProposalStatus.CONFIRMED:
            raise ConflictError("Proposal was already confirmed and committed.")

        conn.execute(
            "UPDATE pending_actions SET confirmation_status = 'cancelled' WHERE proposal_id = ?",
            (proposal_id,),
        )

    return ProposalDecisionResponse(
        proposal_id=proposal.proposal_id,
        session_id=proposal.session_id,
        action_type=proposal.action_type,
        confirmation_status=ProposalStatus.CANCELLED,
        already_processed=False,
        result=None,
        message="Proposal cancelled; no changes were saved.",
    )
