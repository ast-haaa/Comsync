"""SQLite schema definitions and domain constants for ShiftRelay."""

from enum import StrEnum


class TaskStatus(StrEnum):
    """Allowed operational task statuses."""

    OPEN = "Open"
    IN_PROGRESS = "In Progress"
    RESOLVED = "Resolved"


class TaskPriority(StrEnum):
    """Allowed operational task priorities."""

    LOW = "Low"
    MEDIUM = "Medium"
    HIGH = "High"


class SessionMode(StrEnum):
    """Shift handover session mode."""

    OUTGOING = "outgoing"
    INCOMING = "incoming"


class ProposalActionType(StrEnum):
    """Backend actions that require explicit user confirmation."""

    CREATE_TASKS = "create_tasks"
    UPDATE_TASK = "update_task"
    GENERATE_HANDOVER = "generate_handover"


class ProposalStatus(StrEnum):
    """Lifecycle states for pending confirmation proposals."""

    PENDING = "pending"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    FAILED = "failed"


REQUIRED_TABLES: tuple[str, ...] = (
    "tasks",
    "handovers",
    "sessions",
    "pending_actions",
)


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    location TEXT NOT NULL,
    asset_identifier TEXT,
    status TEXT NOT NULL DEFAULT 'Open'
        CHECK (status IN ('Open', 'In Progress', 'Resolved')),
    priority TEXT NOT NULL DEFAULT 'Medium'
        CHECK (priority IN ('Low', 'Medium', 'High')),
    priority_reason TEXT,
    due_at TEXT,
    reported_by TEXT,
    assigned_to TEXT,
    resolution_notes TEXT,
    is_demo INTEGER NOT NULL DEFAULT 0
        CHECK (is_demo IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks (status);
CREATE INDEX IF NOT EXISTS idx_tasks_location ON tasks (location);
CREATE INDEX IF NOT EXISTS idx_tasks_priority ON tasks (priority);

CREATE TABLE IF NOT EXISTS handovers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_by TEXT,
    summary TEXT NOT NULL,
    task_references TEXT NOT NULL DEFAULT '[]',
    pending_tasks TEXT NOT NULL DEFAULT '[]',
    completed_tasks TEXT NOT NULL DEFAULT '[]',
    urgent_tasks TEXT NOT NULL DEFAULT '[]',
    unresolved_questions TEXT NOT NULL DEFAULT '[]',
    is_demo INTEGER NOT NULL DEFAULT 0
        CHECK (is_demo IN (0, 1)),
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_handovers_created_at ON handovers (created_at DESC);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    display_name TEXT,
    mode TEXT NOT NULL
        CHECK (mode IN ('outgoing', 'incoming')),
    started_at TEXT NOT NULL,
    ended_at TEXT
);

CREATE TABLE IF NOT EXISTS pending_actions (
    proposal_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL
        REFERENCES sessions (id) ON DELETE CASCADE,
    action_type TEXT NOT NULL
        CHECK (action_type IN ('create_tasks', 'update_task', 'generate_handover')),
    validated_payload TEXT NOT NULL,
    confirmation_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (confirmation_status IN ('pending', 'confirmed', 'cancelled', 'failed')),
    result_payload TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pending_actions_session
    ON pending_actions (session_id, confirmation_status);
"""
