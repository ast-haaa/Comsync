"""Pydantic v2 validation schemas for ShiftRelay."""

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models import (
    ProposalActionType,
    ProposalStatus,
    SessionMode,
    TaskPriority,
    TaskStatus,
)


def _strip_optional(value: str | None) -> str | None:
    """Trim whitespace and normalize empty optional strings to None."""
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _strip_required(value: str, field_name: str) -> str:
    """Trim whitespace and reject blank required strings."""
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be blank.")
    return cleaned


def _normalize_utc_datetime(value: datetime | None) -> datetime | None:
    """Ensure datetimes are timezone-aware and normalized to UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        raise ValueError("Datetime values must include timezone information.")
    return value.astimezone(timezone.utc)


class TaskCreate(BaseModel):
    """Validated payload for creating an operational task."""

    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=2, max_length=200)
    description: str = Field(min_length=2, max_length=2000)
    location: str = Field(min_length=1, max_length=120)
    asset_identifier: str | None = Field(default=None, max_length=120)
    priority: TaskPriority = TaskPriority.MEDIUM
    priority_reason: str | None = Field(default=None, max_length=500)
    due_at: datetime | None = None
    reported_by: str | None = Field(default=None, max_length=120)
    assigned_to: str | None = Field(default=None, max_length=120)
    is_demo: bool = False

    @field_validator("title", "description", "location")
    @classmethod
    def check_non_blank(cls, value: str, info) -> str:
        return _strip_required(value, info.field_name)

    @field_validator("asset_identifier", "priority_reason", "reported_by", "assigned_to")
    @classmethod
    def clean_optional_fields(cls, value: str | None) -> str | None:
        return _strip_optional(value)

    @field_validator("due_at")
    @classmethod
    def ensure_utc_due_at(cls, value: datetime | None) -> datetime | None:
        return _normalize_utc_datetime(value)


class TaskUpdate(BaseModel):
    """Validated partial update payload for an existing task."""

    model_config = ConfigDict(str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=2, max_length=200)
    status: TaskStatus | None = None
    description: str | None = Field(default=None, min_length=2, max_length=2000)
    priority: TaskPriority | None = None
    priority_reason: str | None = Field(default=None, max_length=500)
    due_at: datetime | None = None
    assigned_to: str | None = Field(default=None, max_length=120)
    resolution_notes: str | None = Field(default=None, max_length=2000)

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _strip_required(value, "title")

    @field_validator("description")
    @classmethod
    def clean_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _strip_required(value, "description")

    @field_validator("priority_reason", "assigned_to", "resolution_notes")
    @classmethod
    def clean_optional_text(cls, value: str | None) -> str | None:
        return _strip_optional(value)

    @field_validator("due_at")
    @classmethod
    def ensure_utc_due_at(cls, value: datetime | None) -> datetime | None:
        return _normalize_utc_datetime(value)


class TaskResponse(BaseModel):
    """Serialized task record returned by the API."""

    id: int
    title: str
    description: str
    location: str
    asset_identifier: str | None = None
    status: TaskStatus
    priority: TaskPriority
    priority_reason: str | None = None
    due_at: datetime | None = None
    reported_by: str | None = None
    assigned_to: str | None = None
    resolution_notes: str | None = None
    is_demo: bool = False
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None = None


class SessionCreate(BaseModel):
    """Payload to start a demonstration handover session."""

    model_config = ConfigDict(str_strip_whitespace=True)

    display_name: str | None = Field(default=None, max_length=120)
    mode: SessionMode

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, value: str | None) -> str | None:
        return _strip_optional(value)


class SessionResponse(BaseModel):
    """Serialized voice session record."""

    id: str
    display_name: str | None = None
    mode: SessionMode
    started_at: datetime
    ended_at: datetime | None = None


class HandoverCreate(BaseModel):
    """Validated payload for creating a structured handover snapshot."""

    model_config = ConfigDict(str_strip_whitespace=True)

    created_by: str | None = Field(default=None, max_length=120)
    summary: str = Field(min_length=2, max_length=4000)
    task_references: list[int] = Field(default_factory=list)
    pending_tasks: list[dict[str, Any]] = Field(default_factory=list)
    completed_tasks: list[dict[str, Any]] = Field(default_factory=list)
    urgent_tasks: list[dict[str, Any]] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)
    is_demo: bool = False

    @field_validator("summary")
    @classmethod
    def check_summary(cls, value: str) -> str:
        return _strip_required(value, "summary")

    @field_validator("created_by")
    @classmethod
    def clean_created_by(cls, value: str | None) -> str | None:
        return _strip_optional(value)


class HandoverResponse(BaseModel):
    """Serialized handover snapshot record."""

    id: int
    created_by: str | None = None
    summary: str
    task_references: list[int]
    pending_tasks: list[dict[str, Any]]
    completed_tasks: list[dict[str, Any]]
    urgent_tasks: list[dict[str, Any]]
    unresolved_questions: list[str]
    is_demo: bool = False
    created_at: datetime


class PendingActionCreate(BaseModel):
    """Validated proposal awaiting explicit user confirmation."""

    session_id: str = Field(min_length=1, max_length=120)
    action_type: ProposalActionType
    validated_payload: dict[str, Any]


class PendingActionResponse(BaseModel):
    """Serialized pending confirmation proposal."""

    proposal_id: str
    session_id: str
    action_type: ProposalActionType
    validated_payload: dict[str, Any]
    confirmation_status: ProposalStatus
    result_payload: dict[str, Any] | None = None
    created_at: datetime


class ProposalDecisionResponse(BaseModel):
    """Result of confirming or cancelling a pending proposal."""

    proposal_id: str
    session_id: str
    action_type: ProposalActionType
    confirmation_status: ProposalStatus
    already_processed: bool = False
    result: dict[str, Any] | None = None
    message: str


class HandoverLatestResponse(BaseModel):
    """Most recent handover snapshot paired with live task status."""

    handover: HandoverResponse | None = None
    referenced_task_current_states: list[TaskResponse] = Field(default_factory=list)
    current_open_tasks: list[TaskResponse] = Field(default_factory=list)
    status_changes_since_handover: list[dict[str, Any]] = Field(default_factory=list)


class HealthResponse(BaseModel):
    """System health check payload."""

    status: str
    service: str
    phase: str
    database: str
    schema_ready: bool
    tables: list[str]
    voice_provider_configured: bool
    voice_model: str | None = None
    timezone: str
    timestamp_utc: datetime
