"""Phase 1 tests for SQLite schema constraints and Pydantic validation."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3

import pytest
from pydantic import ValidationError

from app.database import get_db_connection, init_db
from app.models import (
    ProposalActionType,
    ProposalStatus,
    SessionMode,
    TaskPriority,
    TaskStatus,
)
from app.schemas import (
    HandoverCreate,
    PendingActionCreate,
    SessionCreate,
    TaskCreate,
    TaskUpdate,
)


def test_sqlite_schema_constraints_and_foreign_keys(tmp_path: Path) -> None:
    """Verify SQLite schema enforces domain CHECK constraints and FK relationships."""
    db_file = tmp_path / "schema_test.db"
    tables = init_db(db_file)
    assert set(["tasks", "handovers", "sessions", "pending_actions"]).issubset(set(tables))

    with get_db_connection(db_file) as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO tasks (title, description, location, status, priority, created_at, updated_at)
                VALUES ('Test', 'Desc', 'Lab 1', 'InvalidStatus', 'Medium', '2026-12-17T00:00:00Z', '2026-12-17T00:00:00Z')
                """
            )

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO pending_actions (proposal_id, session_id, action_type, validated_payload, created_at)
                VALUES ('prop_1', 'missing_session', 'create_tasks', '{}', '2026-12-17T00:00:00Z')
                """
            )


def test_task_create_normalizes_whitespace_and_utc_timezone() -> None:
    """Verify TaskCreate trims strings and converts timezone-aware due_at to UTC."""
    ist = timezone(timedelta(hours=5, minutes=30))
    local_due = datetime(2026, 12, 18, 9, 0, tzinfo=ist)

    task = TaskCreate(
        title="  System 12 not booting  ",
        description="  System fails POST before 9 AM practical  ",
        location="  Computer Lab 2  ",
        asset_identifier="  System 12 ",
        priority=TaskPriority.HIGH,
        due_at=local_due,
        reported_by="  ",
    )

    assert task.title == "System 12 not booting"
    assert task.location == "Computer Lab 2"
    assert task.asset_identifier == "System 12"
    assert task.reported_by is None
    assert task.due_at is not None
    assert task.due_at.tzinfo == timezone.utc
    assert task.due_at.hour == 3 and task.due_at.minute == 30


def test_pydantic_rejects_invalid_inputs() -> None:
    """Verify blank fields, naive datetimes, and invalid enums fail validation."""
    with pytest.raises(ValidationError):
        TaskCreate(title="   ", description="Valid desc", location="Lab 1")

    with pytest.raises(ValidationError):
        TaskCreate(
            title="Valid title",
            description="Valid desc",
            location="Lab 1",
            due_at=datetime(2026, 12, 18, 9, 0),
        )

    with pytest.raises(ValidationError):
        TaskUpdate(status="Done")  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        SessionCreate(mode="unknown")  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        HandoverCreate(summary="   ")

    pending = PendingActionCreate(
        session_id="ses_123",
        action_type=ProposalActionType.CREATE_TASKS,
        validated_payload={"tasks": []},
    )
    assert pending.action_type == ProposalActionType.CREATE_TASKS
    assert SessionCreate(mode=SessionMode.OUTGOING).mode == SessionMode.OUTGOING
    assert TaskStatus.OPEN == "Open"
    assert ProposalStatus.PENDING == "pending"
