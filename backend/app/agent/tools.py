"""Agent tool declarations and deterministic backend execution dispatcher."""

from dataclasses import dataclass, field
import logging
from typing import Any

from google.genai import types

from app.config import Settings
from app.models import (
    ProposalActionType,
    ProposalStatus,
    TaskPriority,
    TaskStatus,
)
from app.schemas import SessionResponse, TaskCreate, TaskUpdate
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
    list_tasks,
    parse_deadline_iso,
    resolve_task_candidates,
)

logger = logging.getLogger("shiftrelay.tools")


@dataclass
class SessionToolContext:
    """Tracks per-session proposal confirmation state to prevent self-authorization."""

    session: SessionResponse
    settings: Settings
    user_turn_seq: int = 0
    proposal_turn_seq: dict[str, int] = field(default_factory=dict)
    last_user_text: str = ""

    def mark_user_activity(self, text: str | None = None) -> None:
        """Record that a real user speech or text turn occurred."""
        self.user_turn_seq += 1
        if text is not None:
            self.last_user_text = text.strip().lower()

    def record_proposal(self, proposal_id: str) -> None:
        """Bind a newly created proposal to the turn in which it was proposed."""
        self.proposal_turn_seq[proposal_id] = self.user_turn_seq
        self.last_user_text = ""

    def can_spoken_confirm(self, proposal_id: str) -> bool:
        """Verify that user input occurred strictly after the proposal was created."""
        created_seq = self.proposal_turn_seq.get(proposal_id)
        if created_seq is None:
            return False
        return self.user_turn_seq > created_seq

    def is_explicit_rejection(self) -> bool:
        """Detect clear negative confirmation utterances in the latest user text."""
        text = self.last_user_text.strip(" .,!?")
        if not text:
            return False
        rejection_phrases = {
            "no",
            "nahi",
            "nahin",
            "nope",
            "cancel",
            "mat karo",
            "mat",
            "don't",
            "dont",
            "stop",
            "ruko",
        }
        if text in rejection_phrases:
            return True
        positive_tokens = ("yes", "haan", "han", "confirm", "save", "kar do", "theek")
        if (text.startswith("no ") or text.startswith("nahi ")) and not any(
            pos in text for pos in positive_tokens
        ):
            return True
        return False


def get_gemini_tool_declarations() -> list[types.Tool]:
    """Return Gemini Live function declarations for ShiftRelay's operational tools."""
    declarations = [
        types.FunctionDeclaration(
            name="create_tasks",
            description=(
                "Validate and propose one or more new operational handover tasks for user "
                "confirmation. Never invents missing details. Checks for duplicates first "
                "and requires explicit confirmation before saving to SQLite."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "tasks": {
                        "type": "array",
                        "minItems": 1,
                        "description": "One or more validated operational tasks to propose.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {
                                    "type": "string",
                                    "description": "Short clear title describing the issue or task.",
                                },
                                "description": {
                                    "type": "string",
                                    "description": "Detailed operational problem description and context.",
                                },
                                "location": {
                                    "type": "string",
                                    "description": "Affected lab, room, or area (e.g. Lab 2).",
                                },
                                "asset_identifier": {
                                    "type": "string",
                                    "description": "Specific machine, projector, or equipment identifier (e.g. System 12).",
                                },
                                "priority": {
                                    "type": "string",
                                    "enum": ["Low", "Medium", "High"],
                                    "description": "Suggested priority based on operational impact and deadline.",
                                },
                                "priority_reason": {
                                    "type": "string",
                                    "description": "Brief rationale explaining the suggested priority.",
                                },
                                "due_at": {
                                    "type": "string",
                                    "description": "Explicit ISO-8601 date and time deadline (e.g. 2026-12-18T09:00:00+05:30).",
                                },
                                "reported_by": {
                                    "type": "string",
                                    "description": "Name of reporting employee if explicitly stated.",
                                },
                            },
                            "required": ["title", "description", "location"],
                        },
                    }
                },
                "required": ["tasks"],
            },
        ),
        types.FunctionDeclaration(
            name="list_tasks",
            description=(
                "Retrieve actual operational tasks currently stored in SQLite. Always use this "
                "when asked about pending issues, completed work, or current operational status."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "enum": ["Open", "In Progress", "Resolved"],
                        "description": "Optional status filter.",
                    },
                    "location": {
                        "type": "string",
                        "description": "Optional location filter (partial match).",
                    },
                    "priority": {
                        "type": "string",
                        "enum": ["Low", "Medium", "High"],
                        "description": "Optional priority filter.",
                    },
                    "asset_identifier": {
                        "type": "string",
                        "description": "Optional asset identifier filter.",
                    },
                    "search_query": {
                        "type": "string",
                        "description": "Optional keyword search across title, description, location, or asset.",
                    },
                },
            },
        ),
        types.FunctionDeclaration(
            name="update_task",
            description=(
                "Validate and propose updating an existing operational task (status, description, "
                "priority, deadline, or resolution notes). Requires user confirmation before saving."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "task_id": {
                        "type": "integer",
                        "description": "Numeric ID of the existing task to update.",
                    },
                    "location": {
                        "type": "string",
                        "description": "Optional location hint if task_id is unknown.",
                    },
                    "asset_identifier": {
                        "type": "string",
                        "description": "Optional asset identifier hint if task_id is unknown.",
                    },
                    "title_query": {
                        "type": "string",
                        "description": "Optional keyword hint if task_id is unknown.",
                    },
                    "status": {
                        "type": "string",
                        "enum": ["Open", "In Progress", "Resolved"],
                        "description": "Updated status.",
                    },
                    "description": {
                        "type": "string",
                        "description": "Updated task description.",
                    },
                    "priority": {
                        "type": "string",
                        "enum": ["Low", "Medium", "High"],
                        "description": "Updated priority.",
                    },
                    "priority_reason": {
                        "type": "string",
                        "description": "Updated priority rationale.",
                    },
                    "due_at": {
                        "type": "string",
                        "description": "Updated explicit ISO-8601 date and time deadline.",
                    },
                    "resolution_notes": {
                        "type": "string",
                        "description": "Notes describing how the issue was fixed or checked.",
                    },
                },
            },
        ),
        types.FunctionDeclaration(
            name="generate_handover",
            description=(
                "Prepare a structured shift handover snapshot grounded in actual database tasks, "
                "awaiting explicit user confirmation before persisting."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "summary": {
                        "type": "string",
                        "description": "Concise factual summary of the shift handover.",
                    },
                    "created_by": {
                        "type": "string",
                        "description": "Employee name if provided.",
                    },
                    "unresolved_questions": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Open operational questions or follow-ups for the next shift.",
                    },
                },
                "required": ["summary"],
            },
        ),
        types.FunctionDeclaration(
            name="get_last_handover",
            description=(
                "Retrieve the most recent saved shift handover snapshot along with live current "
                "task states so resolved updates since the handover are reported accurately."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {},
            },
        ),
        types.FunctionDeclaration(
            name="confirm_pending_action",
            description=(
                "Commit or cancel the current session's pending proposal ONLY after the user "
                "has explicitly spoken or confirmed in a subsequent turn."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "proposal_id": {
                        "type": "string",
                        "description": "Proposal ID returned by create_tasks, update_task, or generate_handover.",
                    },
                    "decision": {
                        "type": "string",
                        "enum": ["confirm", "cancel"],
                        "description": "Whether the user explicitly confirmed or cancelled the proposal.",
                    },
                },
                "required": ["decision"],
            },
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


def _supersede_stale_pending_if_user_corrected(
    ctx: SessionToolContext,
) -> dict[str, Any] | None:
    """Allow a new proposal after a user turn supersedes an unconfirmed stale proposal."""
    db_path = ctx.settings.sqlite_path
    existing = get_latest_pending_action_for_session(db_path, ctx.session.id)
    if existing is None:
        return None
    if not ctx.can_spoken_confirm(existing.proposal_id):
        return {
            "error": "pending_proposal_awaiting_user",
            "proposal_id": existing.proposal_id,
            "message": (
                "A proposal is already awaiting user confirmation in this turn. "
                "Present it to the user and wait for confirmation or cancellation."
            ),
        }
    cancel_pending_action(db_path, existing.proposal_id, session_id=ctx.session.id)
    return None


def dispatch_tool_call(
    name: str,
    args: dict[str, Any],
    ctx: SessionToolContext,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Execute a tool call deterministically and return (tool_response, ws_events)."""
    db_path = ctx.settings.sqlite_path
    events: list[dict[str, Any]] = []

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
                search_query=args.get("search_query"),
            )
            return (
                {
                    "output": {
                        "status": "ok",
                        "count": len(tasks),
                        "tasks": [t.model_dump(mode="json") for t in tasks],
                    }
                },
                events,
            )

        if name == "get_last_handover":
            latest = get_latest_handover_with_live_tasks(db_path)
            return (
                {
                    "output": {
                        "status": "ok",
                        "has_handover": latest.handover is not None,
                        "data": latest.model_dump(mode="json"),
                    }
                },
                events,
            )

        if name == "create_tasks":
            blocked = _supersede_stale_pending_if_user_corrected(ctx)
            if blocked is not None:
                return ({"error": blocked}, events)

            raw_items = args.get("tasks")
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

            for idx, item in enumerate(raw_items):
                if not isinstance(item, dict):
                    raise ValidationDomainError(f"Task item #{idx + 1} must be an object.")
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
            proposal = create_pending_action(
                db_path,
                session_id=ctx.session.id,
                action_type=ProposalActionType.CREATE_TASKS,
                validated_payload=payload_dict,
            )
            ctx.record_proposal(proposal.proposal_id)

            events.append({"type": "proposal_created", "proposal": proposal.model_dump(mode="json")})
            events.append({"type": "status", "state": "awaiting_confirmation"})

            return (
                {
                    "output": {
                        "status": "awaiting_confirmation",
                        "proposal_id": proposal.proposal_id,
                        "proposed_tasks": payload_dict["tasks"],
                        "message": (
                            "Proposal created and shown to the user. Summarize the tasks and "
                            "ask for explicit confirmation before claiming they are saved."
                        ),
                    }
                },
                events,
            )

        if name == "update_task":
            blocked = _supersede_stale_pending_if_user_corrected(ctx)
            if blocked is not None:
                return ({"error": blocked}, events)

            raw_task_id = args.get("task_id")
            parsed_task_id: int | None = None
            if raw_task_id is not None:
                try:
                    parsed_task_id = int(raw_task_id)
                except (TypeError, ValueError) as exc:
                    raise ValidationDomainError("task_id must be a valid integer.") from exc

            target, candidates = resolve_task_candidates(
                db_path,
                task_id=parsed_task_id,
                location=args.get("location"),
                asset_identifier=args.get("asset_identifier"),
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

            status_val = _parse_optional_enum(args.get("status"), TaskStatus, "status")
            priority_val = _parse_optional_enum(args.get("priority"), TaskPriority, "priority")
            due_dt = (
                parse_deadline_iso(args.get("due_at"), ctx.settings.app_timezone)
                if "due_at" in args and args.get("due_at") is not None
                else None
            )

            update_kwargs: dict[str, Any] = {}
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
            if args.get("resolution_notes") is not None:
                update_kwargs["resolution_notes"] = str(args["resolution_notes"])

            if not update_kwargs:
                raise ValidationDomainError(
                    "Specify at least one field to update (status, description, priority, due_at, or resolution_notes)."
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
            proposal = create_pending_action(
                db_path,
                session_id=ctx.session.id,
                action_type=ProposalActionType.UPDATE_TASK,
                validated_payload=payload_dict,
            )
            ctx.record_proposal(proposal.proposal_id)

            events.append({"type": "proposal_created", "proposal": proposal.model_dump(mode="json")})
            events.append({"type": "status", "state": "awaiting_confirmation"})

            return (
                {
                    "output": {
                        "status": "awaiting_confirmation",
                        "proposal_id": proposal.proposal_id,
                        "task_id": target.id,
                        "current_task": target.model_dump(mode="json"),
                        "proposed_updates": payload_dict["updates"],
                        "message": (
                            f"Update proposal prepared for task #{target.id}. Summarize the "
                            "change and obtain user confirmation before claiming it is updated."
                        ),
                    }
                },
                events,
            )

        if name == "generate_handover":
            blocked = _supersede_stale_pending_if_user_corrected(ctx)
            if blocked is not None:
                return ({"error": blocked}, events)

            summary = str(args.get("summary") or "").strip()
            if len(summary) < 2:
                raise ValidationDomainError("Handover summary cannot be blank.")

            raw_questions = args.get("unresolved_questions") or []
            if not isinstance(raw_questions, list):
                raise ValidationDomainError("unresolved_questions must be a list of strings.")

            live_tasks = list_tasks(db_path)
            pending_count = sum(1 for t in live_tasks if t.status != TaskStatus.RESOLVED)
            completed_count = sum(1 for t in live_tasks if t.status == TaskStatus.RESOLVED)

            payload_dict = {
                "created_by": args.get("created_by") or ctx.session.display_name,
                "summary": summary,
                "unresolved_questions": [
                    str(q).strip() for q in raw_questions if str(q).strip()
                ],
                "task_counts": {
                    "pending": pending_count,
                    "completed": completed_count,
                },
            }
            proposal = create_pending_action(
                db_path,
                session_id=ctx.session.id,
                action_type=ProposalActionType.GENERATE_HANDOVER,
                validated_payload=payload_dict,
            )
            ctx.record_proposal(proposal.proposal_id)

            events.append({"type": "proposal_created", "proposal": proposal.model_dump(mode="json")})
            events.append({"type": "status", "state": "awaiting_confirmation"})

            return (
                {
                    "output": {
                        "status": "awaiting_confirmation",
                        "proposal_id": proposal.proposal_id,
                        "task_counts": payload_dict["task_counts"],
                        "message": (
                            "Handover snapshot prepared. Ask the user to confirm saving the "
                            "handover record."
                        ),
                    }
                },
                events,
            )

        if name == "confirm_pending_action":
            decision = str(args.get("decision") or "").strip().lower()
            if decision not in {"confirm", "cancel"}:
                raise ValidationDomainError("decision must be 'confirm' or 'cancel'.")

            proposal_id = str(args.get("proposal_id") or "").strip()
            if not proposal_id:
                latest_pending = get_latest_pending_action_for_session(
                    db_path, ctx.session.id
                )
                if latest_pending is None:
                    return (
                        {
                            "error": {
                                "code": "no_pending_proposal",
                                "message": "There is no pending proposal in this session.",
                            }
                        },
                        events,
                    )
                proposal_id = latest_pending.proposal_id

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
                outcome = confirm_pending_action(
                    db_path, proposal_id, session_id=ctx.session.id
                )

            events.append({"type": "proposal_resolved", "decision": outcome.model_dump(mode="json")})
            if outcome.confirmation_status == ProposalStatus.CONFIRMED:
                events.append({"type": "status", "state": "action_completed"})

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
    except Exception as exc:
        logger.exception("Tool execution failure in '%s'", name)
        return (
            {
                "error": {
                    "code": "database_failure",
                    "message": "Database operation failed. Do not claim the action succeeded; offer to retry.",
                }
            },
            events,
        )
