"""Phase 3 tests for agent tools, confirmation idempotency, persistence, and cross-session workflow."""

import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.agent.tools import SessionToolContext, dispatch_tool_call
from app.config import Settings, get_settings
from app.database import init_db
from app.main import app
from app.models import TaskPriority, TaskStatus
from app.schemas import SessionCreate
from app.services import (
    confirm_pending_action,
    create_session,
    get_handover,
    get_task,
    list_tasks,
)


class ScriptedToolLiveSession:
    """Mock Gemini Live session emitting scripted tool calls across turns."""

    def __init__(self, script_steps: list[dict]) -> None:
        self.script_steps = list(script_steps)
        self.tool_responses: list[list] = []
        self._idx = 0
        self._step_event = asyncio.Event()

    async def send_realtime_input(self, **kwargs) -> None:
        return None

    async def send_client_content(self, **kwargs) -> None:
        self._step_event.set()

    async def send_tool_response(self, *, function_responses) -> None:
        self.tool_responses.append(list(function_responses))
        self._step_event.set()

    async def receive(self):
        if self._idx >= len(self.script_steps):
            await asyncio.sleep(0.05)
            return

        step = self.script_steps[self._idx]
        self._idx += 1

        if step.get("wait_for_input"):
            self._step_event.clear()
            await asyncio.wait_for(self._step_event.wait(), timeout=2.0)

        for msg in step["messages"]:
            await asyncio.sleep(0.01)
            yield msg


def _make_settings(db_file: Path) -> Settings:
    return Settings(
        gemini_api_key="test-key",
        database_url=f"sqlite:///{db_file.as_posix()}",
        app_timezone="Asia/Kolkata",
    )


def test_create_tasks_requires_confirmation_and_prevents_self_auth(tmp_path: Path) -> None:
    """Verify create_tasks creates a pending proposal only and blocks same-turn self-confirm."""
    db_file = tmp_path / "confirm_gate.db"
    init_db(db_file)
    settings = _make_settings(db_file)
    session = create_session(db_file, SessionCreate(mode="outgoing", display_name="Asha"))
    ctx = SessionToolContext(session=session, settings=settings)

    resp, events = dispatch_tool_call(
        "create_tasks",
        {
            "tasks": [
                {
                    "title": "System 12 not booting",
                    "description": "Power button gives no POST response.",
                    "location": "Lab 2",
                    "asset_identifier": "System 12",
                    "priority": "High",
                    "priority_reason": "9 AM practical tomorrow",
                    "due_at": "2026-12-18T09:00:00+05:30",
                }
            ]
        },
        ctx,
    )

    assert resp["output"]["status"] == "awaiting_confirmation"
    proposal_id = resp["output"]["proposal_id"]
    assert any(evt["type"] == "proposal_created" for evt in events)
    assert list_tasks(db_file) == []  # Nothing committed before confirmation

    # Model attempts to confirm in the SAME turn without user input -> blocked!
    blocked, _ = dispatch_tool_call(
        "confirm_pending_action",
        {"proposal_id": proposal_id, "decision": "confirm"},
        ctx,
    )
    assert blocked["error"]["code"] == "user_confirmation_required"
    assert list_tasks(db_file) == []

    # Simulate subsequent user verbal confirmation turn
    ctx.mark_user_activity()
    confirmed, confirm_events = dispatch_tool_call(
        "confirm_pending_action",
        {"proposal_id": proposal_id, "decision": "confirm"},
        ctx,
    )
    assert confirmed["output"]["confirmation_status"] == "confirmed"
    created_ids = confirmed["output"]["result"]["task_ids"]
    assert len(created_ids) == 1
    assert any(evt["type"] == "proposal_resolved" for evt in confirm_events)

    tasks = list_tasks(db_file)
    assert len(tasks) == 1
    assert tasks[0].id == created_ids[0]
    assert tasks[0].location == "Lab 2"
    assert tasks[0].asset_identifier == "System 12"
    assert tasks[0].priority == TaskPriority.HIGH


def test_duplicate_prevention_ambiguous_reference_and_validation_errors(
    tmp_path: Path,
) -> None:
    """Verify duplicate prevention, ambiguous reference clarification, and invalid args."""
    db_file = tmp_path / "validation.db"
    init_db(db_file)
    settings = _make_settings(db_file)
    session = create_session(db_file, SessionCreate(mode="outgoing", display_name="Ravi"))
    ctx = SessionToolContext(session=session, settings=settings)

    # Create two tasks in Lab 2
    p1, _ = dispatch_tool_call(
        "create_tasks",
        {
            "tasks": [
                {
                    "title": "System 12 not booting",
                    "description": "No display on startup.",
                    "location": "Lab 2",
                    "asset_identifier": "System 12",
                    "priority": "High",
                },
                {
                    "title": "System 15 network issue",
                    "description": "Ethernet link down.",
                    "location": "Lab 2",
                    "asset_identifier": "System 15",
                    "priority": "Medium",
                },
            ]
        },
        ctx,
    )
    confirm_pending_action(db_file, p1["output"]["proposal_id"])

    # Duplicate active asset at same location should be rejected
    dup_resp, _ = dispatch_tool_call(
        "create_tasks",
        {
            "tasks": [
                {
                    "title": "System 12 issue",
                    "description": "Still dead",
                    "location": "Lab 2",
                    "asset_identifier": "system 12",
                }
            ]
        },
        ctx,
    )
    assert dup_resp["error"]["code"] == "duplicate_detected"
    assert dup_resp["error"]["existing_tasks"][0]["existing_task_id"] == 1

    # Ambiguous update reference (location matches both tasks)
    ambig_resp, _ = dispatch_tool_call(
        "update_task",
        {"location": "Lab 2", "status": "Resolved"},
        ctx,
    )
    assert ambig_resp["error"]["code"] == "ambiguous_reference"
    assert len(ambig_resp["error"]["candidates"]) == 2

    # Missing task ID
    missing_resp, _ = dispatch_tool_call(
        "update_task",
        {"task_id": 9999, "status": "Resolved"},
        ctx,
    )
    assert missing_resp["error"]["code"] == "task_not_found"

    # Ambiguous date-only deadline without time
    bad_due_resp, _ = dispatch_tool_call(
        "create_tasks",
        {
            "tasks": [
                {
                    "title": "Projector check",
                    "description": "Lamp flickering",
                    "location": "Lab 1",
                    "due_at": "2026-12-18",
                }
            ]
        },
        ctx,
    )
    assert bad_due_resp["error"]["code"] == "validation_error"
    assert "date and time" in bad_due_resp["error"]["message"]


def test_repeated_confirmation_idempotency_and_rest_endpoints(
    tmp_path: Path, monkeypatch
) -> None:
    """Verify REST confirm is idempotent and PATCH /api/tasks/{id} persists properly."""
    db_file = tmp_path / "idempotency.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    get_settings.cache_clear()

    try:
        init_db(db_file)
        settings = get_settings()
        session = create_session(db_file, SessionCreate(mode="outgoing"))
        ctx = SessionToolContext(session=session, settings=settings)

        prop, _ = dispatch_tool_call(
            "create_tasks",
            {
                "tasks": [
                    {
                        "title": "Router power adapter fault",
                        "description": "Intermittent disconnects in Network Room.",
                        "location": "Network Room",
                        "asset_identifier": "Core Switch",
                        "priority": "High",
                    }
                ]
            },
            ctx,
        )
        proposal_id = prop["output"]["proposal_id"]

        with TestClient(app) as client:
            first = client.post(f"/api/proposals/{proposal_id}/confirm")
            assert first.status_code == 200
            assert first.json()["already_processed"] is False
            task_id = first.json()["result"]["task_ids"][0]

            # Repeat confirmation must NOT create a second task
            second = client.post(f"/api/proposals/{proposal_id}/confirm")
            assert second.status_code == 200
            assert second.json()["already_processed"] is True
            assert second.json()["result"]["task_ids"] == [task_id]

            tasks_resp = client.get("/api/tasks", params={"location": "Network"})
            assert tasks_resp.status_code == 200
            assert len(tasks_resp.json()) == 1

            patch_resp = client.patch(
                f"/api/tasks/{task_id}",
                json={"status": "Resolved", "resolution_notes": "Replaced adapter"},
            )
            assert patch_resp.status_code == 200
            assert patch_resp.json()["status"] == "Resolved"
            assert patch_resp.json()["resolved_at"] is not None
    finally:
        get_settings.cache_clear()


def test_database_failure_does_not_return_false_success(
    tmp_path: Path, monkeypatch
) -> None:
    """Verify SQLite write failure rolls back cleanly and returns HTTP 500."""
    db_file = tmp_path / "failure.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    get_settings.cache_clear()

    try:
        init_db(db_file)
        settings = get_settings()
        session = create_session(db_file, SessionCreate(mode="outgoing"))
        ctx = SessionToolContext(session=session, settings=settings)

        prop, _ = dispatch_tool_call(
            "create_tasks",
            {
                "tasks": [
                    {
                        "title": "AC leak in Lab 3",
                        "description": "Water dripping near rack.",
                        "location": "Lab 3",
                    }
                ]
            },
            ctx,
        )
        proposal_id = prop["output"]["proposal_id"]

        def explode_insert(*_args, **_kwargs):
            raise RuntimeError("Simulated disk failure")

        monkeypatch.setattr("app.services._insert_tasks_in_conn", explode_insert)

        with TestClient(app) as client:
            resp = client.post(f"/api/proposals/{proposal_id}/confirm")
            assert resp.status_code == 500
            assert "no changes were saved" in resp.json()["detail"].lower()

        assert list_tasks(db_file) == []
    finally:
        get_settings.cache_clear()


def test_cross_session_outgoing_to_incoming_workflow_e2e(
    tmp_path: Path, monkeypatch
) -> None:
    """Verify Employee A creates/hands over via voice tools and Employee B resolves in a separate session."""
    db_file = tmp_path / "cross_session.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    get_settings.cache_clear()

    try:
        with TestClient(app) as client:
            # --- SESSION 1: Employee A (Outgoing) ---
            ses_a = client.post(
                "/api/sessions",
                json={"mode": "outgoing", "display_name": "Employee A"},
            ).json()

            session_a_script = [
                {
                    "wait_for_input": False,
                    "messages": [
                        SimpleNamespace(
                            tool_call=SimpleNamespace(
                                function_calls=[
                                    SimpleNamespace(
                                        id="fc_create_1",
                                        name="create_tasks",
                                        args={
                                            "tasks": [
                                                {
                                                    "title": "System 12 not booting",
                                                    "description": "System 12 fails to power on.",
                                                    "location": "Lab 2",
                                                    "asset_identifier": "System 12",
                                                    "priority": "High",
                                                    "priority_reason": "Practical at 9 AM",
                                                    "due_at": "2026-12-18T09:00:00+05:30",
                                                },
                                                {
                                                    "title": "System 15 network issue",
                                                    "description": "No internet connectivity.",
                                                    "location": "Lab 2",
                                                    "asset_identifier": "System 15",
                                                    "priority": "High",
                                                    "priority_reason": "Practical at 9 AM",
                                                    "due_at": "2026-12-18T09:00:00+05:30",
                                                },
                                            ]
                                        },
                                    )
                                ]
                            ),
                            tool_call_cancellation=None,
                            server_content=None,
                            go_away=None,
                        )
                    ],
                },
                {
                    "wait_for_input": True,
                    "messages": [
                        SimpleNamespace(
                            tool_call=SimpleNamespace(
                                function_calls=[
                                    SimpleNamespace(
                                        id="fc_confirm_1",
                                        name="confirm_pending_action",
                                        args={"decision": "confirm"},
                                    )
                                ]
                            ),
                            tool_call_cancellation=None,
                            server_content=None,
                            go_away=None,
                        )
                    ],
                },
                {
                    "wait_for_input": True,
                    "messages": [
                        SimpleNamespace(
                            tool_call=SimpleNamespace(
                                function_calls=[
                                    SimpleNamespace(
                                        id="fc_handover_1",
                                        name="generate_handover",
                                        args={
                                            "summary": "Lab 2 Systems 12 and 15 need urgent fix before 9 AM practical.",
                                            "unresolved_questions": ["Has maintenance been notified?"],
                                        },
                                    )
                                ]
                            ),
                            tool_call_cancellation=None,
                            server_content=None,
                            go_away=None,
                        )
                    ],
                },
                {
                    "wait_for_input": True,
                    "messages": [
                        SimpleNamespace(
                            tool_call=SimpleNamespace(
                                function_calls=[
                                    SimpleNamespace(
                                        id="fc_confirm_h1",
                                        name="confirm_pending_action",
                                        args={"decision": "confirm"},
                                    )
                                ]
                            ),
                            tool_call_cancellation=None,
                            server_content=SimpleNamespace(
                                interim_input_transcription=None,
                                input_transcription=None,
                                output_transcription=SimpleNamespace(
                                    text="Handover saved.", finished=True
                                ),
                                interrupted=False,
                                model_turn=None,
                                turn_complete=True,
                            ),
                            go_away=None,
                        )
                    ],
                },
            ]
            mock_a = ScriptedToolLiveSession(session_a_script)

            @asynccontextmanager
            async def connect_a(_s, _c):
                yield mock_a

            app.state.live_connector = connect_a
            with client.websocket_connect(f"/ws/voice/{ses_a['id']}") as ws_a:
                assert ws_a.receive_json()["state"] == "listening"
                # Wait for proposal_created from create_tasks
                while True:
                    evt = json.loads(ws_a.receive_text())
                    if evt.get("type") == "proposal_created":
                        break
                # Employee A confirms verbally
                ws_a.send_json({"type": "text_input", "text": "Yes"})
                while True:
                    evt = json.loads(ws_a.receive_text())
                    if evt.get("type") == "proposal_resolved":
                        assert evt["decision"]["confirmation_status"] == "confirmed"
                        break
                # Employee A triggers handover
                ws_a.send_json({"type": "text_input", "text": "Generate handover"})
                while True:
                    evt = json.loads(ws_a.receive_text())
                    if evt.get("type") == "proposal_created":
                        break
                # Employee A confirms handover
                ws_a.send_json({"type": "text_input", "text": "Yes save handover"})
                while True:
                    evt = json.loads(ws_a.receive_text())
                    if evt.get("type") == "proposal_resolved":
                        assert evt["decision"]["confirmation_status"] == "confirmed"
                        break
                ws_a.send_json({"type": "end_session"})

            # Verify Session 1 persisted tasks and handover in SQLite
            persisted_tasks = list_tasks(db_file)
            assert len(persisted_tasks) == 2
            handover = get_handover(db_file, 1)
            assert handover is not None
            assert len(handover.pending_tasks) == 2

            # --- SESSION 2: Employee B (Incoming, completely independent) ---
            ses_b = client.post(
                "/api/sessions",
                json={"mode": "incoming", "display_name": "Employee B"},
            ).json()

            session_b_script = [
                {
                    "wait_for_input": True,
                    "messages": [
                        SimpleNamespace(
                            tool_call=SimpleNamespace(
                                function_calls=[
                                    SimpleNamespace(
                                        id="fc_list_b",
                                        name="list_tasks",
                                        args={"status": "Open"},
                                    )
                                ]
                            ),
                            tool_call_cancellation=None,
                            server_content=None,
                            go_away=None,
                        )
                    ],
                },
                {
                    "wait_for_input": True,
                    "messages": [
                        SimpleNamespace(
                            tool_call=SimpleNamespace(
                                function_calls=[
                                    SimpleNamespace(
                                        id="fc_update_b",
                                        name="update_task",
                                        args={
                                            "location": "Lab 2",
                                            "asset_identifier": "System 12",
                                            "status": "Resolved",
                                            "resolution_notes": "Replaced faulty power cable.",
                                        },
                                    )
                                ]
                            ),
                            tool_call_cancellation=None,
                            server_content=None,
                            go_away=None,
                        )
                    ],
                },
                {
                    "wait_for_input": True,
                    "messages": [
                        SimpleNamespace(
                            tool_call=SimpleNamespace(
                                function_calls=[
                                    SimpleNamespace(
                                        id="fc_confirm_b",
                                        name="confirm_pending_action",
                                        args={"decision": "confirm"},
                                    )
                                ]
                            ),
                            tool_call_cancellation=None,
                            server_content=None,
                            go_away=None,
                        )
                    ],
                },
                {
                    "wait_for_input": True,
                    "messages": [
                        SimpleNamespace(
                            tool_call=SimpleNamespace(
                                function_calls=[
                                    SimpleNamespace(
                                        id="fc_last_handover_b",
                                        name="get_last_handover",
                                        args={},
                                    )
                                ]
                            ),
                            tool_call_cancellation=None,
                            server_content=None,
                            go_away=None,
                        )
                    ],
                },
            ]
            mock_b = ScriptedToolLiveSession(session_b_script)

            @asynccontextmanager
            async def connect_b(_s, _c):
                yield mock_b

            app.state.live_connector = connect_b
            with client.websocket_connect(f"/ws/voice/{ses_b['id']}") as ws_b:
                assert ws_b.receive_json()["state"] == "listening"
                ws_b.send_json({"type": "text_input", "text": "What needs attention?"})
                # Wait briefly for list_tasks tool_response to be sent
                for _ in range(20):
                    if mock_b.tool_responses:
                        break
                    await_dummy = 0
                # Trigger update_task
                ws_b.send_json({"type": "text_input", "text": "System 12 is fixed now."})
                while True:
                    evt = json.loads(ws_b.receive_text())
                    if evt.get("type") == "proposal_created":
                        break
                ws_b.send_json({"type": "text_input", "text": "Yes"})
                while True:
                    evt = json.loads(ws_b.receive_text())
                    if evt.get("type") == "proposal_resolved":
                        break
                ws_b.send_json({"type": "text_input", "text": "Check last handover"})
                ws_b.send_json({"type": "end_session"})

            # Verify Session 2 tool response retrieved Session 1's actual tasks
            list_resp = mock_b.tool_responses[0][0].response["output"]
            assert list_resp["count"] == 2

            # Verify System 12 is now Resolved in SQLite, while System 15 stays Open
            sys12 = get_task(db_file, 1)
            sys15 = get_task(db_file, 2)
            assert sys12 is not None and sys12.status == TaskStatus.RESOLVED
            assert sys15 is not None and sys15.status == TaskStatus.OPEN

            # Verify latest handover API shows snapshot vs live status diff
            latest_api = client.get("/api/handovers/latest")
            assert latest_api.status_code == 200
            latest_data = latest_api.json()
            assert len(latest_data["current_open_tasks"]) == 1
            assert latest_data["current_open_tasks"][0]["asset_identifier"] == "System 15"
            assert len(latest_data["status_changes_since_handover"]) == 1
            assert latest_data["status_changes_since_handover"][0]["current_status"] == "Resolved"
    finally:
        app.state.live_connector = None
        get_settings.cache_clear()
