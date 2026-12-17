"""Phase 5 reliability, edge-case, and guardrail regression tests."""

from array import array
from pathlib import Path

from fastapi.testclient import TestClient

from app.agent.tools import SessionToolContext, dispatch_tool_call
from app.agent.voice import _pcm16_rms, build_session_instruction
from app.config import Settings, get_settings
from app.database import init_db
from app.main import app
from app.models import TaskStatus
from app.schemas import SessionCreate
from app.services import confirm_pending_action, create_session, list_tasks


def _make_settings(db_file: Path) -> Settings:
    return Settings(
        gemini_api_key="sk-secret-key-must-never-leak",
        database_url=f"sqlite:///{db_file.as_posix()}",
        app_timezone="Asia/Kolkata",
    )


def test_exact_asset_resolution_prevents_substring_collision(tmp_path: Path) -> None:
    """Verify 'System 1' resolves uniquely even when 'System 12' also exists."""
    db_file = tmp_path / "exact_asset.db"
    init_db(db_file)
    settings = _make_settings(db_file)
    session = create_session(db_file, SessionCreate(mode="outgoing"))
    ctx = SessionToolContext(session=session, settings=settings)

    prop, _ = dispatch_tool_call(
        "create_tasks",
        {
            "tasks": [
                {
                    "title": "System 1 monitor flicker",
                    "description": "Display flickers intermittently.",
                    "location": "Lab 2",
                    "asset_identifier": "System 1",
                },
                {
                    "title": "System 12 boot fault",
                    "description": "No POST on power-on.",
                    "location": "Lab 2",
                    "asset_identifier": "System 12",
                },
            ]
        },
        ctx,
    )
    confirm_pending_action(db_file, prop["output"]["proposal_id"])

    update_prop, _ = dispatch_tool_call(
        "update_task",
        {"location": "Lab 2", "asset_identifier": "System 1", "status": "Resolved"},
        ctx,
    )
    assert update_prop["output"]["status"] == "awaiting_confirmation"
    assert update_prop["output"]["task_id"] == 1


def test_update_task_rejects_missing_lookup_hints_and_already_resolved(
    tmp_path: Path,
) -> None:
    """Verify update_task rejects empty hints and guards already-resolved tasks."""
    db_file = tmp_path / "hints.db"
    init_db(db_file)
    settings = _make_settings(db_file)
    session = create_session(db_file, SessionCreate(mode="incoming"))
    ctx = SessionToolContext(session=session, settings=settings)

    prop, _ = dispatch_tool_call(
        "create_tasks",
        {
            "tasks": [
                {
                    "title": "Lab 1 projector lamp",
                    "description": "Bulb replacement needed.",
                    "location": "Lab 1",
                    "asset_identifier": "Projector 1",
                }
            ]
        },
        ctx,
    )
    confirm_pending_action(db_file, prop["output"]["proposal_id"])

    no_hint_resp, _ = dispatch_tool_call(
        "update_task",
        {"status": "Resolved"},
        ctx,
    )
    assert no_hint_resp["error"]["code"] == "validation_error"

    ctx.mark_user_activity("Resolve task 1")
    upd, _ = dispatch_tool_call(
        "update_task",
        {"task_id": 1, "status": "Resolved", "resolution_notes": "Replaced bulb"},
        ctx,
    )
    confirm_pending_action(db_file, upd["output"]["proposal_id"])

    repeat_resolve, _ = dispatch_tool_call(
        "update_task",
        {"task_id": 1, "status": "Resolved"},
        ctx,
    )
    assert repeat_resolve["error"]["code"] == "already_resolved"


def test_user_correction_supersedes_pending_proposal_without_duplicates(
    tmp_path: Path,
) -> None:
    """Verify correcting System 12 -> System 21 supersedes the stale pending proposal."""
    db_file = tmp_path / "correction.db"
    init_db(db_file)
    settings = _make_settings(db_file)
    session = create_session(db_file, SessionCreate(mode="outgoing"))
    ctx = SessionToolContext(session=session, settings=settings)

    first, _ = dispatch_tool_call(
        "create_tasks",
        {
            "tasks": [
                {
                    "title": "System 12 broken",
                    "description": "Not turning on",
                    "location": "Lab 2",
                    "asset_identifier": "System 12",
                }
            ]
        },
        ctx,
    )
    first_id = first["output"]["proposal_id"]

    # User corrects themselves in the next turn: "Sorry, I meant System 21"
    ctx.mark_user_activity("Sorry, I meant system 21")
    second, _ = dispatch_tool_call(
        "create_tasks",
        {
            "tasks": [
                {
                    "title": "System 21 broken",
                    "description": "Not turning on",
                    "location": "Lab 2",
                    "asset_identifier": "System 21",
                }
            ]
        },
        ctx,
    )
    second_id = second["output"]["proposal_id"]
    assert second_id != first_id

    ctx.mark_user_activity("Yes save it")
    confirm_pending_action(db_file, second_id)

    tasks = list_tasks(db_file)
    assert len(tasks) == 1
    assert tasks[0].asset_identifier == "System 21"


def test_explicit_spoken_rejection_blocks_accidental_confirm(tmp_path: Path) -> None:
    """Verify spoken 'nahi'/'no' cannot be accidentally committed as 'confirm'."""
    db_file = tmp_path / "reject.db"
    init_db(db_file)
    settings = _make_settings(db_file)
    session = create_session(db_file, SessionCreate(mode="outgoing"))
    ctx = SessionToolContext(session=session, settings=settings)

    prop, _ = dispatch_tool_call(
        "create_tasks",
        {
            "tasks": [
                {
                    "title": "Lab 3 AC drip",
                    "description": "Water condensation on vent.",
                    "location": "Lab 3",
                }
            ]
        },
        ctx,
    )
    proposal_id = prop["output"]["proposal_id"]

    ctx.mark_user_activity("Nahi")
    blocked, _ = dispatch_tool_call(
        "confirm_pending_action",
        {"proposal_id": proposal_id, "decision": "confirm"},
        ctx,
    )
    assert blocked["error"]["code"] == "user_cancellation_detected"
    assert list_tasks(db_file) == []

    cancelled, _ = dispatch_tool_call(
        "confirm_pending_action",
        {"proposal_id": proposal_id, "decision": "cancel"},
        ctx,
    )
    assert cancelled["output"]["confirmation_status"] == "cancelled"
    assert list_tasks(db_file) == []


def test_pcm16_rms_and_no_credential_exposure(tmp_path: Path, monkeypatch) -> None:
    """Verify speech RMS detection and ensure GEMINI_API_KEY never leaks in responses."""
    silent = array("h", [0] * 160).tobytes()
    loud = array("h", [2000] * 160).tobytes()
    assert _pcm16_rms(silent) == 0.0
    assert _pcm16_rms(loud) == 2000.0

    db_file = tmp_path / "sec.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("GEMINI_API_KEY", "sk-secret-key-must-never-leak")
    get_settings.cache_clear()

    try:
        init_db(db_file)
        settings = get_settings()
        session = create_session(db_file, SessionCreate(mode="outgoing", display_name="Maya"))
        instruction = build_session_instruction(session, settings, tools_enabled=True)
        assert "sk-secret-key-must-never-leak" not in instruction

        with TestClient(app) as client:
            health_txt = client.get("/health").text
            status_txt = client.get("/api/voice/status").text
            assert "sk-secret-key-must-never-leak" not in health_txt
            assert "sk-secret-key-must-never-leak" not in status_txt
    finally:
        get_settings.cache_clear()
