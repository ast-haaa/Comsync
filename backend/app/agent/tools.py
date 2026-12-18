"""Agent tool declarations, intent matching, and deterministic execution."""

from dataclasses import dataclass, field
import logging
import re
from typing import Any, Literal
import unicodedata
from zoneinfo import ZoneInfo

from google.genai import types

from app.config import Settings
from app.models import (
    ProposalActionType,
    ProposalStatus,
    SessionMode,
    TaskPriority,
    TaskStatus,
)
from app.schemas import PendingActionResponse, SessionResponse, TaskCreate, TaskResponse, TaskUpdate
from app.services import (
    ConflictError,
    NotFoundError,
    ValidationDomainError,
    cancel_pending_action,
    confirm_pending_action,
    create_pending_action,
    find_duplicate_tasks,
    get_latest_handover_with_live_tasks,
    get_latest_pending_action_for_session,
    get_pending_action,
    get_task,
    list_tasks,
    parse_deadline_iso,
    resolve_task_candidates,
)

logger = logging.getLogger("shiftrelay.tools")

CONFIRM_PHRASES: frozenset[str] = frozenset(
    {
        "ok",
        "okay",
        "alright",
        "all right",
        "fine",
        "yes",
        "yes please",
        "yes do",
        "yes do it",
        "yes create",
        "yes create it",
        "yes save",
        "yes save it",
        "yes save them",
        "yes save the tasks",
        "yes save handover",
        "yes confirm handover",
        "save handover",
        "confirm handover",
        "yes confirm",
        "yes confirm and save",
        "yeah",
        "yep",
        "confirm",
        "confirmed",
        "confirm it",
        "confirm and save",
        "yes go ahead",
        "ok go ahead",
        "okay go ahead",
        "go ahead",
        "go ahead please",
        "go ahead and save",
        "please go ahead",
        "sure",
        "sure go ahead",
        "sure save it",
        "sounds good save it",
        "create the tasks",
        "create tasks",
        "create them",
        "create it",
        "save",
        "save it",
        "save it please",
        "save them",
        "do it",
        "ok confirm",
        "okay confirm",
        "ok save",
        "okay save",
        "ok ha",
        "ok haan",
        "okay haan",
        "ok yes",
        "okay yes",
        "haan",
        "haan please",
        "han",
        "ha",
        "haa",
        "haaa",
        "ji",
        "haanji",
        "hanji",
        "ji haan",
        "ji han",
        "haan ji",
        "ha ji",
        "haji",
        "haan confirm hai",
        "han confirm hai",
        "confirm hai",
        "haan kar do",
        "haan kardo",
        "han kar do",
        "ha kar do",
        "ha kardo",
        "kar do",
        "kardo",
        "karo",
        "kar do please",
        "kar dijiye",
        "haan kar dijiye",
        "bana do",
        "banado",
        "banao",
        "haan bana do",
        "ha bana do",
        "save kar do",
        "save kardo",
        "save karo",
        "haan save kar do",
        "theek hai kar do",
        "thik hai kar do",
        "theek hai bana do",
        "thik hai bana do",
        "haan theek hai",
        "haan thik hai",
        "theek hai",
        "thik hai",
        "bilkul",
        "bilkul kar do",
        "haan bilkul",
        "जी",
        "हां",
        "हा",
        "जी हां",
        "हां जी",
        "हा जी",
        "हांजी",
        "हाजी",
        "जी बिल्कुल",
        "जी हां बिल्कुल",
        "हां बिल्कुल",
        "बिल्कुल",
        "बिल्कुल कर दो",
        "हां कन्फर्म है",
        "कन्फर्म है",
        "कन्फर्म कर दो",
        "हां कन्फर्म कर दो",
        "कर दो",
        "करो",
        "जी कर दो",
        "जी हां कर दो",
        "हा कर दो",
        "कर दो प्लीज",
        "कर दीजिए",
        "हां कर दीजिए",
        "बना दो",
        "बनाओ",
        "हा बना दो",
        "बना दीजिए",
        "सेव कर दो",
        "जी सेव कर दो",
        "सेव कर दो प्लीज",
        "सेव करो",
        "हां सेव करो",
        "सेव कीजिए",
        "ठीक है",
        "ठीक है कर दो",
        "ठीक है बना दो",
        "हां कर दो",
        "हां बना दो",
        "हां प्लीज",
    }
)

CANCEL_PHRASES: frozenset[str] = frozenset(
    {
        "no",
        "nope",
        "cancel",
        "cancel it",
        "don't",
        "dont",
        "do not",
        "nahi",
        "nahin",
        "mat",
        "mat karo",
        "cancel kar do",
        "cancel kardo",
        "ruko",
        "नहीं",
        "मत करो",
        "कैंसल कर दो",
        "कैंसल कीजिए",
        "नहीं कैंसल कर दो",
        "रुकिए",
    }
)

CONTRADICTION_OR_CONTENT_TOKENS: frozenset[str] = frozenset(
    {
        "but",
        "actually",
        "sorry",
        "change",
        "edit",
        "update",
        "instead",
        "except",
        "maybe",
        "perhaps",
        "wait",
        "hold",
        "unsure",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "how",
        "else",
        "shayad",
        "system",
        "lab",
        "room",
        "projector",
        "baje",
        "deadline",
        "priority",
        "lekin",
        "par",
        "badal",
        "galat",
        "kya",
        "kab",
        "kaun",
        "kahan",
        "kaise",
        "later",
    }
)

AMBIGUOUS_HEDGE_PHRASES: frozenset[str] = frozenset(
    {
        "maybe",
        "perhaps",
        "not sure",
        "unsure",
        "wait",
        "hold on",
        "let me check",
        "shayad",
        "pata nahi",
        "sochne do",
    }
)


def match_confirmation_intent(
    utterance: str,
) -> Literal["confirm", "cancel", "none"]:
    """Classify short spoken confirmation or cancellation strictly for an active proposal."""
    if not utterance or "?" in utterance:
        return "none"

    normalized_unicode = (
        unicodedata.normalize("NFC", utterance.strip().lower())
        .replace("\u0901", "\u0902")
        .replace("\u0900", "\u0902")
        .replace("\u200b", "")
        .replace("\u200c", "")
        .replace("\u200d", "")
        .replace("\ufeff", "")
    )
    cleaned = re.sub(r"[.,!?;:\"'`।]+", " ", normalized_unicode)
    normalized = re.sub(r"\s+", " ", cleaned).strip()
    if not normalized:
        return "none"

    words = normalized.split()
    if len(words) > 7:
        return "none"

    if any(token in words for token in CONTRADICTION_OR_CONTENT_TOKENS):
        return "none"

    if normalized in CANCEL_PHRASES:
        return "cancel"

    if normalized in CONFIRM_PHRASES:
        return "confirm"

    # Strip polite filler words and re-check exact match
    stripped_words = [
        w
        for w in words
        if w not in {"ok", "okay", "please", "pls", "bhai", "relay", "ji", "जी"}
    ]
    stripped = " ".join(stripped_words)
    if stripped in CANCEL_PHRASES:
        return "cancel"
    if stripped in CONFIRM_PHRASES:
        return "confirm"

    return "none"


_HINGLISH_MARKERS: frozenset[str] = frozenset(
    {
        "mein",
        "me",
        "kaam",
        "nahi",
        "nahin",
        "kar",
        "raha",
        "rahi",
        "rahe",
        "hai",
        "hain",
        "aur",
        "kal",
        "aaj",
        "subah",
        "shaam",
        "baje",
        "chal",
        "kya",
        "kab",
        "kaun",
        "kahan",
        "kaise",
        "haan",
        "han",
        "ji",
        "theek",
        "thik",
        "bana",
        "kardo",
        "hoga",
        "hogi",
        "chahiye",
        "bhi",
        "abhi",
        "kyunki",
        "wala",
        "wali",
    }
)

_DEVANAGARI_ENGLISH_ECHO: dict[str, str] = {
    "यस": "Yes",
    "येस": "Yes",
    "ओके": "Okay",
    "श्योर": "Sure",
    "कन्फर्म": "Confirm",
}


def detect_spoken_language_hint(text: str) -> Literal["en", "hi", "hinglish"] | None:
    """Infer user's spoken language from finalized or substantial utterance text."""
    stripped = (text or "").strip()
    if not stripped:
        return None
    has_devanagari = any("\u0900" <= ch <= "\u097f" for ch in stripped)
    if has_devanagari:
        return "hi"
    words = re.findall(r"[a-z]+", stripped.lower())
    if not words:
        return None
    if any(w in _HINGLISH_MARKERS for w in words):
        return "hinglish"
    if len(words) >= 2:
        return "en"
    return None


def normalize_input_transcript_for_session(
    text: str,
    active_language: Literal["en", "hi", "hinglish"] | None,
) -> str:
    """Fix stray Devanagari phonetic spellings of English confirmations when English is active."""
    if not text or active_language != "en":
        return text
    stripped = text.strip()
    if not stripped or not any("\u0900" <= ch <= "\u097f" for ch in stripped):
        return text
    trailing = ""
    core = stripped
    while core and core[-1] in ".?!।,":
        trailing = ("." if core[-1] == "।" else core[-1]) + trailing
        core = core[:-1]
    core_norm = re.sub(r"\s+", " ", core.strip())
    replacement = _DEVANAGARI_ENGLISH_ECHO.get(core_norm)
    if replacement:
        return f"{replacement}{trailing}"
    return text


@dataclass
class SessionToolContext:
    """Tracks per-session proposal confirmation state to prevent self-authorization."""

    session: SessionResponse
    settings: Settings
    user_turn_seq: int = 0
    proposal_turn_seq: dict[str, int] = field(default_factory=dict)
    last_user_text: str = ""
    active_language: Literal["en", "hi", "hinglish"] | None = None
    last_proposal_id: str | None = None
    last_confirmed_proposal_id: str | None = None
    last_confirmed_turn_seq: int | None = None
    assistant_speaking: bool = False
    realtime_audio_active: bool = False
    pending_speech_confirm_notes: dict[str, str] = field(default_factory=dict)
    confirmation_handled_ids: set[str] = field(default_factory=set)
    ui_notified_ids: set[str] = field(default_factory=set)
    suppress_confirmation_output: bool = False

    def mark_user_activity(self, text: str | None = None) -> None:
        """Record that a real user speech or text turn occurred."""
        self.user_turn_seq += 1
        if text is not None:
            self.last_user_text = text.strip().lower()
            detected = detect_spoken_language_hint(text)
            if detected is not None:
                self.active_language = detected

    def update_language_from_text(self, text: str) -> None:
        """Update session language hint once a clearer multi-word user transcript arrives."""
        detected = detect_spoken_language_hint(text)
        if detected is not None:
            self.active_language = detected

    def record_proposal(self, proposal_id: str, *, is_new: bool = True) -> None:
        """Bind a newly created proposal to the turn in which it was proposed."""
        if is_new or proposal_id not in self.proposal_turn_seq:
            self.proposal_turn_seq[proposal_id] = self.user_turn_seq
            self.last_proposal_id = proposal_id
        if is_new:
            self.last_user_text = ""

    def record_confirmed(self, proposal_id: str) -> None:
        """Track the latest confirmed proposal and turn for idempotent tool follow-ups."""
        self.last_confirmed_proposal_id = proposal_id
        self.last_confirmed_turn_seq = self.user_turn_seq
        self.confirmation_handled_ids.add(proposal_id)

    def can_spoken_confirm(self, proposal_id: str) -> bool:
        """Verify that user input occurred strictly after the proposal was created."""
        created_seq = self.proposal_turn_seq.get(proposal_id)
        if created_seq is None:
            return False
        return self.user_turn_seq > created_seq

    def is_explicit_rejection(self) -> bool:
        """Detect clear negative confirmation utterances in the latest user text."""
        if not self.last_user_text:
            return False
        if match_confirmation_intent(self.last_user_text) == "cancel":
            return True
        text = self.last_user_text.strip(" .,!?")
        positive_tokens = ("yes", "haan", "han", "confirm", "save", "kar do", "theek")
        if (text.startswith("no ") or text.startswith("nahi ")) and not any(
            pos in text for pos in positive_tokens
        ):
            return True
        return False

    def is_ambiguous_confirmation(self) -> bool:
        """Detect tentative or hedging replies that require a concise clarification."""
        if not self.last_user_text:
            return False
        cleaned = re.sub(r"[.,!?;:\"'`।]+", " ", self.last_user_text)
        normalized = re.sub(r"\s+", " ", cleaned).strip()
        if any(phrase in normalized for phrase in AMBIGUOUS_HEDGE_PHRASES):
            return match_confirmation_intent(self.last_user_text) == "none"
        return False


def get_gemini_tool_declarations() -> list[types.Tool]:
    """Return Gemini Live function declarations using canonical types.Schema."""
    task_item_schema = types.Schema(
        type=types.Type.OBJECT,
        properties={
            "title": types.Schema(
                type=types.Type.STRING,
                description="Short clear title describing the issue or task.",
            ),
            "description": types.Schema(
                type=types.Type.STRING,
                description="Concise problem description based directly on what the user reported.",
            ),
            "location": types.Schema(
                type=types.Type.STRING,
                description="Affected lab, room, or area (e.g. Lab 2).",
            ),
            "asset_identifier": types.Schema(
                type=types.Type.STRING,
                description="Specific machine, projector, or equipment identifier (e.g. System 12).",
            ),
            "priority": types.Schema(
                type=types.Type.STRING,
                enum=["Low", "Medium", "High"],
                description="Suggested priority inferred from reported impact and deadline.",
            ),
            "priority_reason": types.Schema(
                type=types.Type.STRING,
                description="Brief urgency rationale (e.g. 9 AM practical tomorrow).",
            ),
            "due_at": types.Schema(
                type=types.Type.STRING,
                description="Explicit ISO-8601 date and time deadline (e.g. 2026-12-18T09:00:00+05:30).",
            ),
            "reported_by": types.Schema(
                type=types.Type.STRING,
                description="Name of reporting employee if explicitly stated.",
            ),
        },
        required=["title", "description", "location"],
    )

    declarations = [
        types.FunctionDeclaration(
            name="create_tasks",
            description=(
                "Validate and immediately stage one or more proposed operational handover tasks "
                "as a pending proposal (does NOT save to SQLite yet). Always call this FIRST "
                "without asking permission to propose, so confirmation controls appear immediately."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "tasks": types.Schema(
                        type=types.Type.ARRAY,
                        items=task_item_schema,
                        description="One or more validated operational tasks to propose.",
                    )
                },
                required=["tasks"],
            ),
        ),
        types.FunctionDeclaration(
            name="list_tasks",
            description=(
                "Retrieve actual operational tasks currently stored in SQLite. Always call this "
                "when asked about pending issues, completed work, or current operational status."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "status": types.Schema(
                        type=types.Type.STRING,
                        enum=["Open", "In Progress", "Resolved"],
                        description="Optional status filter.",
                    ),
                    "location": types.Schema(
                        type=types.Type.STRING,
                        description="Optional location filter (partial match).",
                    ),
                    "priority": types.Schema(
                        type=types.Type.STRING,
                        enum=["Low", "Medium", "High"],
                        description="Optional priority filter.",
                    ),
                    "asset_identifier": types.Schema(
                        type=types.Type.STRING,
                        description="Optional asset identifier filter.",
                    ),
                    "assigned_to": types.Schema(
                        type=types.Type.STRING,
                        description="Optional assigned employee name filter.",
                    ),
                    "search_query": types.Schema(
                        type=types.Type.STRING,
                        description="Optional keyword search across title, description, location, asset, or assignee.",
                    ),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="update_task",
            description=(
                "Validate and propose updating or assigning one or more existing operational tasks "
                "(status, assigned_to, description, priority, deadline, title, or resolution notes). "
                "Always use this instead of create_tasks when assigning or updating existing tasks. "
                "Requires user confirmation before saving."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "task_id": types.Schema(
                        type=types.Type.INTEGER,
                        description="Numeric ID of a single existing task to update.",
                    ),
                    "task_ids": types.Schema(
                        type=types.Type.ARRAY,
                        items=types.Schema(type=types.Type.INTEGER),
                        description="List of numeric IDs when assigning or updating multiple existing tasks together.",
                    ),
                    "location": types.Schema(
                        type=types.Type.STRING,
                        description="Optional location hint if task_id is unknown.",
                    ),
                    "asset_identifier": types.Schema(
                        type=types.Type.STRING,
                        description="Optional asset identifier hint if task_id is unknown.",
                    ),
                    "title_query": types.Schema(
                        type=types.Type.STRING,
                        description="Optional keyword hint if task_id is unknown.",
                    ),
                    "title": types.Schema(
                        type=types.Type.STRING,
                        description="Updated task title.",
                    ),
                    "status": types.Schema(
                        type=types.Type.STRING,
                        enum=["Open", "In Progress", "Resolved"],
                        description="Updated status.",
                    ),
                    "description": types.Schema(
                        type=types.Type.STRING,
                        description="Updated task description.",
                    ),
                    "priority": types.Schema(
                        type=types.Type.STRING,
                        enum=["Low", "Medium", "High"],
                        description="Updated priority.",
                    ),
                    "priority_reason": types.Schema(
                        type=types.Type.STRING,
                        description="Updated priority rationale.",
                    ),
                    "due_at": types.Schema(
                        type=types.Type.STRING,
                        description="Updated explicit ISO-8601 date and time deadline.",
                    ),
                    "assigned_to": types.Schema(
                        type=types.Type.STRING,
                        description="Employee name to assign the existing task(s) to (for example, the incoming shift employee).",
                    ),
                    "resolution_notes": types.Schema(
                        type=types.Type.STRING,
                        description="Notes describing how the issue was fixed or checked.",
                    ),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="generate_handover",
            description=(
                "Automatically generate and stage a structured shift handover snapshot from live "
                "SQLite tasks and session context as a pending proposal (does NOT persist yet). "
                "Never ask the user to write or provide the summary. Call this immediately when "
                "asked to create or generate a handover summary, then present the returned summary "
                "for explicit user confirmation."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "summary": types.Schema(
                        type=types.Type.STRING,
                        description=(
                            "Optional summary override. Omit or leave blank to let the backend "
                            "automatically generate a concise summary of pending issues, completed "
                            "tasks, priorities, and deadlines from live records."
                        ),
                    ),
                    "created_by": types.Schema(
                        type=types.Type.STRING,
                        description="Employee name if provided.",
                    ),
                    "unresolved_questions": types.Schema(
                        type=types.Type.ARRAY,
                        items=types.Schema(type=types.Type.STRING),
                        description="Open operational questions or follow-ups for the next shift.",
                    ),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="get_last_handover",
            description=(
                "Retrieve the most recent saved shift handover snapshot along with live current "
                "task states so resolved updates since the handover are reported accurately."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={},
            ),
        ),
        types.FunctionDeclaration(
            name="confirm_pending_action",
            description=(
                "Commit or cancel an existing pending proposal AFTER create_tasks, update_task, "
                "or generate_handover has already been called AND the user explicitly "
                "confirmed or cancelled in a subsequent turn."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "proposal_id": types.Schema(
                        type=types.Type.STRING,
                        description="Proposal ID returned by create_tasks, update_task, or generate_handover.",
                    ),
                    "decision": types.Schema(
                        type=types.Type.STRING,
                        enum=["confirm", "cancel"],
                        description="Whether the user explicitly confirmed or cancelled the proposal.",
                    ),
                },
                required=["decision"],
            ),
        ),
    ]
    return [types.Tool(function_declarations=declarations)]


def _parse_optional_enum(raw: Any, enum_cls: Any, field_name: str) -> Any:
    """Validate optional enum arguments deterministically."""
    if raw is None or str(raw).strip() == "":
        return None
    val = str(raw).strip()
    try:
        return enum_cls(val)
    except ValueError as exc:
        allowed = ", ".join(item.value for item in enum_cls)
        raise ValidationDomainError(
            f"Invalid {field_name} '{val}'. Allowed values: {allowed}."
        ) from exc


def _normalize_create_task_item(raw_item: dict[str, Any]) -> dict[str, Any]:
    """Normalize minor alias keys and backfill title/description cleanly without inventing facts."""
    normalized = dict(raw_item)
    if "asset_identifier" not in normalized and "asset" in normalized:
        normalized["asset_identifier"] = normalized["asset"]
    if "due_at" not in normalized and "deadline" in normalized:
        normalized["due_at"] = normalized["deadline"]

    title_str = str(normalized.get("title") or "").strip()
    desc_str = str(normalized.get("description") or "").strip()
    asset = str(normalized.get("asset_identifier") or "").strip()
    loc = str(normalized.get("location") or "").strip()

    if not title_str and desc_str:
        normalized["title"] = f"{asset}: {desc_str}"[:120] if asset else desc_str[:120]
    if not desc_str and title_str:
        context_bits = [part for part in (loc, asset) if part]
        normalized["description"] = (
            f"{title_str} ({', '.join(context_bits)})" if context_bits else title_str
        )

    raw_prio = str(normalized.get("priority") or "").strip().lower()
    if raw_prio in {"urgent", "critical", "high", "p0", "p1"}:
        normalized["priority"] = TaskPriority.HIGH.value
    elif raw_prio in {"normal", "medium", "moderate", "p2"}:
        normalized["priority"] = TaskPriority.MEDIUM.value
    elif raw_prio in {"low", "minor", "p3"}:
        normalized["priority"] = TaskPriority.LOW.value

    return normalized


def _resolve_assignee_name(raw_assigned: Any, ctx: SessionToolContext) -> str:
    """Resolve an employee assignment target without guessing missing names."""
    cleaned = str(raw_assigned or "").strip()
    lowered = cleaned.lower()
    placeholders = {
        "me",
        "myself",
        "self",
        "incoming",
        "incoming employee",
        "the incoming employee",
        "user",
        "employee",
        "not provided",
        "unknown",
    }
    if not cleaned or lowered in placeholders:
        if ctx.session.display_name and ctx.session.display_name.strip():
            return ctx.session.display_name.strip()
        raise ValidationDomainError(
            "Ask the incoming employee for their name before assigning existing tasks."
        )
    return cleaned


def _format_local_due(task: TaskResponse, tz_name: str) -> str | None:
    """Format a task deadline concisely in the configured local timezone."""
    if task.due_at is None:
        return None
    local_dt = task.due_at.astimezone(ZoneInfo(tz_name))
    day_part = local_dt.strftime("%d %b").lstrip("0")
    time_part = local_dt.strftime("%I:%M %p").lstrip("0")
    return f"{day_part}, {time_part}"


def _is_generic_handover_summary(
    raw_summary: str,
    live_tasks: list[TaskResponse],
) -> bool:
    """Detect blank or placeholder handover summaries that lack real task specifics."""
    cleaned = raw_summary.strip()
    if len(cleaned) < 2:
        return True
    if not live_tasks:
        return False

    lowered = cleaned.lower()
    mentions_any_task = any(
        (t.title and t.title.lower() in lowered)
        or (t.location and t.location.lower() in lowered)
        or (t.asset_identifier and t.asset_identifier.lower() in lowered)
        for t in live_tasks
    )
    if mentions_any_task:
        return False

    generic_markers = (
        "shift handover summary",
        "handover summary",
        "summary based on",
        "shift activity",
        "current task status",
        "shift summary",
    )
    return len(cleaned) < 90 or any(marker in lowered for marker in generic_markers)


def _build_automatic_handover_summary(
    live_tasks: list[TaskResponse],
    tz_name: str,
    *,
    session_name: str | None = None,
) -> str:
    """Build a concise factual handover summary from live tasks, priorities, and deadlines."""
    pending = [t for t in live_tasks if t.status != TaskStatus.RESOLVED]
    completed = [t for t in live_tasks if t.status == TaskStatus.RESOLVED]

    if not live_tasks:
        by_clause = f" by {session_name}" if session_name else ""
        return f"No pending or completed operational tasks recorded in this shift{by_clause}."

    parts: list[str] = []
    if pending:
        pending_labels: list[str] = []
        for task in pending[:5]:
            details = [task.location]
            if task.asset_identifier:
                details.append(task.asset_identifier)
            details.append(f"{task.priority.value} priority")
            due_str = _format_local_due(task, tz_name)
            if due_str:
                details.append(f"due {due_str}")
            pending_labels.append(f"{task.title} ({', '.join(details)})")
        more_pending = f", plus {len(pending) - 5} more" if len(pending) > 5 else ""
        noun = "issue" if len(pending) == 1 else "issues"
        parts.append(f"{len(pending)} pending {noun}: {'; '.join(pending_labels)}{more_pending}.")
    else:
        parts.append("No pending issues.")

    if completed:
        completed_labels = [
            f"{t.title} ({t.location})" for t in completed[:3]
        ]
        more_done = f", plus {len(completed) - 3} more" if len(completed) > 3 else ""
        noun = "task" if len(completed) == 1 else "tasks"
        parts.append(f"{len(completed)} completed {noun}: {'; '.join(completed_labels)}{more_done}.")

    return " ".join(parts)


def _check_existing_pending(
    ctx: SessionToolContext,
    action_type: ProposalActionType,
    candidate_payload: dict[str, Any],
) -> tuple[PendingActionResponse | None, dict[str, Any] | None]:
    """Reuse identical unchanged proposal or supersede stale one after a user turn."""
    db_path = ctx.settings.sqlite_path
    existing = get_latest_pending_action_for_session(db_path, ctx.session.id)
    if existing is None:
        return (None, None)

    if (
        existing.action_type == action_type
        and existing.validated_payload == candidate_payload
    ):
        return (existing, None)

    if not ctx.can_spoken_confirm(existing.proposal_id):
        return (
            None,
            {
                "error": "pending_proposal_awaiting_user",
                "proposal_id": existing.proposal_id,
                "message": (
                    "A proposal is already awaiting user confirmation in this turn. "
                    "Present it to the user and wait for confirmation or cancellation."
                ),
            },
        )
    cancel_pending_action(db_path, existing.proposal_id, session_id=ctx.session.id)
    return (None, None)


def _find_recent_confirmed_proposal(
    ctx: SessionToolContext,
    proposal_id: str,
) -> PendingActionResponse | None:
    """Lookup an already-confirmed proposal so repeated spoken confirms stay idempotent."""
    if not proposal_id:
        return None
    record = get_pending_action(ctx.settings.sqlite_path, proposal_id)
    if (
        record is not None
        and record.session_id == ctx.session.id
        and record.confirmation_status == ProposalStatus.CONFIRMED
    ):
        return record
    return None


def dispatch_tool_call(
    name: str,
    args: dict[str, Any],
    ctx: SessionToolContext,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Execute a tool call deterministically and return (tool_response, ws_events)."""
    db_path = ctx.settings.sqlite_path
    events: list[dict[str, Any]] = []
    active_proposal_id: str | None = None

    try:
        if name == "list_tasks":
            status_val = _parse_optional_enum(args.get("status"), TaskStatus, "status")
            priority_val = _parse_optional_enum(args.get("priority"), TaskPriority, "priority")
            tasks = list_tasks(
                db_path,
                status=status_val,
                location=args.get("location"),
                priority=priority_val,
                asset_identifier=args.get("asset_identifier"),
                assigned_to=args.get("assigned_to"),
                search_query=args.get("search_query"),
            )
            payload: dict[str, Any] = {
                "status": "ok",
                "count": len(tasks),
                "tasks": [t.model_dump(mode="json") for t in tasks],
            }
            if ctx.session.mode == SessionMode.INCOMING:
                payload["incoming_employee_name"] = ctx.session.display_name
                pending_only = [t for t in tasks if t.status != TaskStatus.RESOLVED]
                if pending_only:
                    payload["allocation_guidance"] = (
                        "Match the user's spoken language cleanly (pure English if the user spoke English). "
                        "Explain pending tasks with their priorities and deadlines, and naturally offer to "
                        "assign them via update_task (with task_ids/task_id and assigned_to). Wait for agreement before staging."
                    )
            return ({"output": payload}, events)

        if name == "get_last_handover":
            latest = get_latest_handover_with_live_tasks(db_path)
            payload = {
                "status": "ok",
                "has_handover": latest.handover is not None,
                "pending_count": len(latest.current_open_tasks),
                "data": latest.model_dump(mode="json"),
            }
            if ctx.session.mode == SessionMode.INCOMING:
                payload["incoming_employee_name"] = ctx.session.display_name
                if latest.current_open_tasks:
                    payload["allocation_guidance"] = (
                        "Match the user's spoken language cleanly (pure English if the user spoke English). "
                        "Explain the live pending tasks' priorities and deadlines, and proactively "
                        "offer to assign them to the incoming employee using update_task (never create_tasks). "
                        "Wait for user agreement before staging."
                    )
            return ({"output": payload}, events)

        if name == "create_tasks":
            raw_items = args.get("tasks")
            if raw_items is None and isinstance(args.get("new_tasks"), list):
                raw_items = args.get("new_tasks")
            if not isinstance(raw_items, list) or len(raw_items) == 0:
                return (
                    {
                        "error": {
                            "code": "invalid_arguments",
                            "message": "Provide at least one task object inside 'tasks'.",
                        }
                    },
                    events,
                )

            validated_items: list[TaskCreate] = []
            seen_keys: set[tuple[str, str]] = set()
            duplicates_found: list[dict[str, Any]] = []

            for idx, raw_item in enumerate(raw_items):
                if not isinstance(raw_item, dict):
                    raise ValidationDomainError(f"Task item #{idx + 1} must be an object.")
                item = _normalize_create_task_item(raw_item)
                due_dt = parse_deadline_iso(item.get("due_at"), ctx.settings.app_timezone)
                priority_val = (
                    _parse_optional_enum(item.get("priority"), TaskPriority, "priority")
                    or TaskPriority.MEDIUM
                )
                reported_by = item.get("reported_by") or ctx.session.display_name
                task_model = TaskCreate(
                    title=str(item.get("title") or ""),
                    description=str(item.get("description") or ""),
                    location=str(item.get("location") or ""),
                    asset_identifier=item.get("asset_identifier"),
                    priority=priority_val,
                    priority_reason=item.get("priority_reason"),
                    due_at=due_dt,
                    reported_by=reported_by,
                )

                if task_model.asset_identifier:
                    batch_key = (
                        task_model.location.strip().lower(),
                        task_model.asset_identifier.strip().lower(),
                    )
                    if batch_key in seen_keys:
                        raise ValidationDomainError(
                            f"Duplicate asset '{task_model.asset_identifier}' at '{task_model.location}' in the same proposal."
                        )
                    seen_keys.add(batch_key)

                existing_dups = find_duplicate_tasks(db_path, task_model)
                for dup in existing_dups:
                    duplicates_found.append(
                        {
                            "existing_task_id": dup.id,
                            "title": dup.title,
                            "location": dup.location,
                            "asset_identifier": dup.asset_identifier,
                            "status": dup.status.value,
                        }
                    )

                validated_items.append(task_model)

            if duplicates_found:
                return (
                    {
                        "error": {
                            "code": "duplicate_detected",
                            "message": (
                                "An open or in-progress task already exists for one or more "
                                "of these assets/locations. Propose updating the existing task "
                                "via update_task instead of creating a duplicate."
                            ),
                            "existing_tasks": duplicates_found,
                        }
                    },
                    events,
                )

            payload_dict = {
                "tasks": [item.model_dump(mode="json") for item in validated_items]
            }
            reused, blocked = _check_existing_pending(
                ctx, ProposalActionType.CREATE_TASKS, payload_dict
            )
            if blocked is not None:
                return ({"error": blocked}, events)

            is_new = reused is None
            proposal = reused or create_pending_action(
                db_path,
                session_id=ctx.session.id,
                action_type=ProposalActionType.CREATE_TASKS,
                validated_payload=payload_dict,
            )
            ctx.record_proposal(proposal.proposal_id, is_new=is_new)

            if is_new:
                events.append(
                    {"type": "proposal_created", "proposal": proposal.model_dump(mode="json")}
                )
            events.append({"type": "status", "state": "awaiting_confirmation"})

            return (
                {
                    "output": {
                        "status": "awaiting_confirmation",
                        "proposal_id": proposal.proposal_id,
                        "proposed_tasks": payload_dict["tasks"],
                        "already_proposed": not is_new,
                        "message": (
                            "Tasks staged for approval (NOT saved yet). In the user's current spoken language, "
                            "first acknowledge the reported issues, briefly explain the proposed tasks (including "
                            "locations, priorities, and deadlines), and naturally ask for permission once (for "
                            "example, 'Shall I create these tasks?'). Never claim the tasks are saved yet."
                            if is_new
                            else "This exact task proposal is still pending approval; avoid repeating details unless asked."
                        ),
                    }
                },
                events,
            )

        if name == "update_task":
            raw_task_id = args.get("task_id")
            raw_task_ids = args.get("task_ids")
            parsed_task_ids: list[int] = []

            if raw_task_ids is not None:
                if not isinstance(raw_task_ids, list) or len(raw_task_ids) == 0:
                    raise ValidationDomainError("task_ids must be a non-empty list of integers.")
                seen_ids: set[int] = set()
                for item_id in raw_task_ids:
                    try:
                        pid = int(item_id)
                    except (TypeError, ValueError) as exc:
                        raise ValidationDomainError("task_ids must contain valid integers.") from exc
                    if pid not in seen_ids:
                        seen_ids.add(pid)
                        parsed_task_ids.append(pid)

            parsed_task_id: int | None = None
            if raw_task_id is not None:
                try:
                    parsed_task_id = int(raw_task_id)
                except (TypeError, ValueError) as exc:
                    raise ValidationDomainError("task_id must be a valid integer.") from exc
            elif len(parsed_task_ids) == 1:
                parsed_task_id = parsed_task_ids[0]
                parsed_task_ids = []

            status_val = _parse_optional_enum(args.get("status"), TaskStatus, "status")
            priority_val = _parse_optional_enum(args.get("priority"), TaskPriority, "priority")
            raw_due = args.get("due_at") if "due_at" in args else args.get("deadline")
            due_dt = (
                parse_deadline_iso(raw_due, ctx.settings.app_timezone)
                if raw_due is not None
                else None
            )

            update_kwargs: dict[str, Any] = {}
            if args.get("title") is not None:
                update_kwargs["title"] = str(args["title"])
            if status_val is not None:
                update_kwargs["status"] = status_val
            if args.get("description") is not None:
                update_kwargs["description"] = str(args["description"])
            if priority_val is not None:
                update_kwargs["priority"] = priority_val
            if args.get("priority_reason") is not None:
                update_kwargs["priority_reason"] = str(args["priority_reason"])
            if due_dt is not None:
                update_kwargs["due_at"] = due_dt
            if "assigned_to" in args and args.get("assigned_to") is not None:
                update_kwargs["assigned_to"] = _resolve_assignee_name(args.get("assigned_to"), ctx)
            if args.get("resolution_notes") is not None:
                update_kwargs["resolution_notes"] = str(args["resolution_notes"])

            if not update_kwargs:
                raise ValidationDomainError(
                    "Specify at least one field to update (status, assigned_to, description, priority, due_at, title, or resolution_notes)."
                )

            if len(parsed_task_ids) > 1:
                target_tasks: list[TaskResponse] = []
                missing_ids: list[int] = []
                for tid in parsed_task_ids:
                    found = get_task(db_path, tid)
                    if found is None:
                        missing_ids.append(tid)
                    else:
                        target_tasks.append(found)
                if missing_ids:
                    return (
                        {
                            "error": {
                                "code": "task_not_found",
                                "message": (
                                    f"Existing task(s) #{', #'.join(str(i) for i in missing_ids)} were not found. "
                                    "Call list_tasks to verify task IDs."
                                ),
                            }
                        },
                        events,
                    )

                validated_update = TaskUpdate(**update_kwargs)
                payload_dict = {
                    "task_ids": [t.id for t in target_tasks],
                    "task_title": f"{len(target_tasks)} existing tasks",
                    "tasks": [
                        {
                            "id": t.id,
                            "title": t.title,
                            "location": t.location,
                            "asset_identifier": t.asset_identifier,
                            "current_status": t.status.value,
                            "priority": t.priority.value,
                            "due_at": t.due_at.isoformat() if t.due_at else None,
                        }
                        for t in target_tasks
                    ],
                    "updates": validated_update.model_dump(mode="json", exclude_unset=True),
                }
                reused, blocked = _check_existing_pending(
                    ctx, ProposalActionType.UPDATE_TASK, payload_dict
                )
                if blocked is not None:
                    return ({"error": blocked}, events)

                is_new = reused is None
                proposal = reused or create_pending_action(
                    db_path,
                    session_id=ctx.session.id,
                    action_type=ProposalActionType.UPDATE_TASK,
                    validated_payload=payload_dict,
                )
                ctx.record_proposal(proposal.proposal_id, is_new=is_new)

                if is_new:
                    events.append(
                        {"type": "proposal_created", "proposal": proposal.model_dump(mode="json")}
                    )
                events.append({"type": "status", "state": "awaiting_confirmation"})

                return (
                    {
                        "output": {
                            "status": "awaiting_confirmation",
                            "proposal_id": proposal.proposal_id,
                            "task_ids": payload_dict["task_ids"],
                            "tasks": payload_dict["tasks"],
                            "proposed_updates": payload_dict["updates"],
                            "already_proposed": not is_new,
                            "message": (
                                f"Update/assignment proposal staged for {len(target_tasks)} existing task(s) (NOT saved yet). "
                                "In the user's current spoken language, first acknowledge the request, briefly explain "
                                "which tasks will be updated or assigned, and naturally ask for permission once (for example, "
                                "'Shall I assign these tasks?'). Never claim it is already saved."
                                if is_new
                                else f"Update proposal for {len(target_tasks)} tasks is already pending; do not re-ask repeatedly."
                            ),
                        }
                    },
                    events,
                )

            target, candidates = resolve_task_candidates(
                db_path,
                task_id=parsed_task_id,
                location=args.get("location"),
                asset_identifier=args.get("asset_identifier") or args.get("asset"),
                title_query=args.get("title_query"),
            )

            if target is None:
                if len(candidates) > 1:
                    return (
                        {
                            "error": {
                                "code": "ambiguous_reference",
                                "message": (
                                    "Multiple tasks match that reference. Ask the user which "
                                    "specific task they mean."
                                ),
                                "candidates": [
                                    {
                                        "id": c.id,
                                        "title": c.title,
                                        "location": c.location,
                                        "asset_identifier": c.asset_identifier,
                                        "status": c.status.value,
                                    }
                                    for c in candidates
                                ],
                            }
                        },
                        events,
                    )
                return (
                    {
                        "error": {
                            "code": "task_not_found",
                            "message": (
                                "No matching task was found. Call list_tasks to inspect "
                                "available tasks before asking the user."
                            ),
                        }
                    },
                    events,
                )

            if (
                target.status == TaskStatus.RESOLVED
                and status_val == TaskStatus.RESOLVED
                and len(update_kwargs) == 1
            ):
                return (
                    {
                        "error": {
                            "code": "already_resolved",
                            "message": f"Task #{target.id} ({target.title}) is already Resolved.",
                            "task": target.model_dump(mode="json"),
                        }
                    },
                    events,
                )

            validated_update = TaskUpdate(**update_kwargs)
            payload_dict = {
                "task_id": target.id,
                "task_title": target.title,
                "location": target.location,
                "asset_identifier": target.asset_identifier,
                "current_status": target.status.value,
                "updates": validated_update.model_dump(mode="json", exclude_unset=True),
            }
            reused, blocked = _check_existing_pending(
                ctx, ProposalActionType.UPDATE_TASK, payload_dict
            )
            if blocked is not None:
                return ({"error": blocked}, events)

            is_new = reused is None
            proposal = reused or create_pending_action(
                db_path,
                session_id=ctx.session.id,
                action_type=ProposalActionType.UPDATE_TASK,
                validated_payload=payload_dict,
            )
            ctx.record_proposal(proposal.proposal_id, is_new=is_new)

            if is_new:
                events.append(
                    {"type": "proposal_created", "proposal": proposal.model_dump(mode="json")}
                )
            events.append({"type": "status", "state": "awaiting_confirmation"})

            return (
                {
                    "output": {
                        "status": "awaiting_confirmation",
                        "proposal_id": proposal.proposal_id,
                        "task_id": target.id,
                        "current_task": target.model_dump(mode="json"),
                        "proposed_updates": payload_dict["updates"],
                        "already_proposed": not is_new,
                        "message": (
                            f"Update proposal staged for task #{target.id} (NOT saved yet). In the user's current "
                            "spoken language, first acknowledge what the user reported, briefly explain the proposed change "
                            "(such as marking resolved, assigning, or updating details), and naturally ask for permission once "
                            "(for example, 'Shall I mark this resolved?'). Never claim it is updated yet."
                            if is_new
                            else f"Update proposal for task #{target.id} is already pending; do not re-ask repeatedly."
                        ),
                    }
                },
                events,
            )

        if name == "generate_handover":
            raw_questions = args.get("unresolved_questions") or []
            if not isinstance(raw_questions, list):
                raise ValidationDomainError("unresolved_questions must be a list of strings.")

            live_tasks = list_tasks(db_path)
            pending_tasks = [t for t in live_tasks if t.status != TaskStatus.RESOLVED]
            completed_tasks = [t for t in live_tasks if t.status == TaskStatus.RESOLVED]

            raw_summary = str(args.get("summary") or "").strip()
            created_by = args.get("created_by") or ctx.session.display_name
            if _is_generic_handover_summary(raw_summary, live_tasks):
                summary = _build_automatic_handover_summary(
                    live_tasks,
                    ctx.settings.app_timezone,
                    session_name=created_by,
                )
            else:
                summary = raw_summary

            def _preview(task: TaskResponse) -> dict[str, Any]:
                return {
                    "id": task.id,
                    "title": task.title,
                    "location": task.location,
                    "asset_identifier": task.asset_identifier,
                    "priority": task.priority.value,
                    "status": task.status.value,
                    "due_at_local": _format_local_due(task, ctx.settings.app_timezone),
                }

            payload_dict = {
                "created_by": created_by,
                "summary": summary,
                "unresolved_questions": [
                    str(q).strip() for q in raw_questions if str(q).strip()
                ],
                "task_counts": {
                    "pending": len(pending_tasks),
                    "completed": len(completed_tasks),
                },
            }
            reused, blocked = _check_existing_pending(
                ctx, ProposalActionType.GENERATE_HANDOVER, payload_dict
            )
            if blocked is not None:
                return ({"error": blocked}, events)

            is_new = reused is None
            proposal = reused or create_pending_action(
                db_path,
                session_id=ctx.session.id,
                action_type=ProposalActionType.GENERATE_HANDOVER,
                validated_payload=payload_dict,
            )
            ctx.record_proposal(proposal.proposal_id, is_new=is_new)

            if is_new:
                events.append(
                    {"type": "proposal_created", "proposal": proposal.model_dump(mode="json")}
                )
            events.append({"type": "status", "state": "awaiting_confirmation"})

            return (
                {
                    "output": {
                        "status": "awaiting_confirmation",
                        "proposal_id": proposal.proposal_id,
                        "summary": summary,
                        "task_counts": payload_dict["task_counts"],
                        "pending_tasks": [_preview(t) for t in pending_tasks],
                        "completed_tasks": [_preview(t) for t in completed_tasks],
                        "already_proposed": not is_new,
                        "message": (
                            "Handover summary staged for approval (NOT saved yet). In the user's current spoken language, "
                            "first acknowledge the handover request, present the compiled summary of pending issues, "
                            "completed work, priorities, and deadlines, and naturally ask for permission once "
                            "(for example, 'Shall I save this handover?'). Never claim it is saved yet."
                            if is_new
                            else "Handover proposal is already pending; do not re-ask repeatedly."
                        ),
                    }
                },
                events,
            )

        if name == "confirm_pending_action":
            decision = str(args.get("decision") or "").strip().lower()
            if decision not in {"confirm", "cancel"}:
                raise ValidationDomainError("decision must be 'confirm' or 'cancel'.")

            requested_id = str(args.get("proposal_id") or "").strip()
            if requested_id:
                already_done = _find_recent_confirmed_proposal(ctx, requested_id)
                if already_done is not None:
                    ctx.pending_speech_confirm_notes.pop(already_done.proposal_id, None)
                    if decision == "confirm":
                        return (
                            {
                                "output": {
                                    "proposal_id": already_done.proposal_id,
                                    "session_id": already_done.session_id,
                                    "action_type": already_done.action_type.value,
                                    "confirmation_status": ProposalStatus.CONFIRMED.value,
                                    "already_processed": True,
                                    "result": already_done.result_payload,
                                    "message": "Already confirmed and committed; communicate the created IDs without asking again.",
                                }
                            },
                            events,
                        )
                    return (
                        {
                            "error": {
                                "code": "already_confirmed",
                                "message": "This proposal was already confirmed and committed; it cannot be cancelled.",
                            }
                        },
                        events,
                    )

            target = get_pending_action(db_path, requested_id) if requested_id else None
            if target is not None and target.session_id != ctx.session.id:
                target = None

            if target is not None and target.confirmation_status == ProposalStatus.FAILED:
                return (
                    {
                        "error": {
                            "code": "proposal_failed",
                            "message": "This proposal previously failed. Prepare a fresh proposal to retry.",
                        }
                    },
                    events,
                )

            if target is None or target.confirmation_status == ProposalStatus.CANCELLED:
                latest_pending = get_latest_pending_action_for_session(db_path, ctx.session.id)
                if latest_pending is not None:
                    target = latest_pending
                else:
                    if (
                        decision == "confirm"
                        and ctx.last_confirmed_proposal_id
                        and ctx.last_confirmed_turn_seq == ctx.user_turn_seq
                    ):
                        recent = _find_recent_confirmed_proposal(
                            ctx, ctx.last_confirmed_proposal_id
                        )
                        if recent is not None:
                            ctx.pending_speech_confirm_notes.pop(recent.proposal_id, None)
                            return (
                                {
                                    "output": {
                                        "proposal_id": recent.proposal_id,
                                        "session_id": recent.session_id,
                                        "action_type": recent.action_type.value,
                                        "confirmation_status": ProposalStatus.CONFIRMED.value,
                                        "already_processed": True,
                                        "result": recent.result_payload,
                                        "message": "Already confirmed and committed; report the exact IDs without asking again.",
                                    }
                                },
                                events,
                            )
                    if target is not None and target.confirmation_status == ProposalStatus.CANCELLED:
                        return (
                            {
                                "error": {
                                    "code": "proposal_already_cancelled",
                                    "message": "This proposal was already cancelled.",
                                }
                            },
                            events,
                        )
                    return (
                        {
                            "error": {
                                "code": "no_pending_proposal",
                                "message": (
                                    "No pending proposal exists in this session yet. You must call "
                                    "create_tasks, update_task, or generate_handover first to stage "
                                    "a proposal before asking for or calling confirmation."
                                ),
                            }
                        },
                        events,
                    )

            proposal_id = target.proposal_id
            active_proposal_id = proposal_id
            ctx.pending_speech_confirm_notes.pop(proposal_id, None)

            if not ctx.can_spoken_confirm(proposal_id):
                return (
                    {
                        "error": {
                            "code": "user_confirmation_required",
                            "message": (
                                "Wait for the user to respond verbally or click Confirm/Cancel "
                                "before confirming this proposal."
                            ),
                        }
                    },
                    events,
                )

            if decision == "cancel":
                outcome = cancel_pending_action(
                    db_path, proposal_id, session_id=ctx.session.id
                )
            else:
                if ctx.is_explicit_rejection():
                    return (
                        {
                            "error": {
                                "code": "user_cancellation_detected",
                                "message": (
                                    "The user's latest response looks like a cancellation or "
                                    "rejection. Clarify or cancel instead of committing."
                                ),
                            }
                        },
                        events,
                    )
                if ctx.is_ambiguous_confirmation():
                    return (
                        {
                            "error": {
                                "code": "ambiguous_confirmation",
                                "message": (
                                    "The user's confirmation sounded uncertain or hesitant. "
                                    "Ask one concise clarification before committing."
                                ),
                            }
                        },
                        events,
                    )
                outcome = confirm_pending_action(
                    db_path, proposal_id, session_id=ctx.session.id
                )
                ctx.record_confirmed(proposal_id)

            events.append({"type": "proposal_resolved", "decision": outcome.model_dump(mode="json")})
            if outcome.confirmation_status == ProposalStatus.CONFIRMED:
                events.append({"type": "status", "state": "action_completed"})
            else:
                events.append({"type": "status", "state": "listening"})

            return ({"output": outcome.model_dump(mode="json")}, events)

        return (
            {
                "error": {
                    "code": "unknown_tool",
                    "message": f"Unknown tool '{name}'.",
                }
            },
            events,
        )

    except (ValidationDomainError, ValueError) as exc:
        return ({"error": {"code": "validation_error", "message": str(exc)}}, events)
    except NotFoundError as exc:
        return ({"error": {"code": "not_found", "message": str(exc)}}, events)
    except ConflictError as exc:
        return ({"error": {"code": "conflict", "message": str(exc)}}, events)
    except Exception:
        logger.exception("Tool execution failure in '%s'", name)
        if active_proposal_id:
            events.append(
                {
                    "type": "proposal_failed",
                    "proposal_id": active_proposal_id,
                    "message": "Database operation failed while committing proposal.",
                }
            )
        return (
            {
                "error": {
                    "code": "database_failure",
                    "message": "Database operation failed. Do not claim the action succeeded; offer to retry.",
                }
            },
            events,
        )
