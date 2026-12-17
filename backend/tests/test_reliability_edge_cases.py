"""Phase 5 reliability, edge-case, and guardrail regression tests."""

import asyncio
from array import array
from contextlib import asynccontextmanager
import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.agent.tools import (
    SessionToolContext,
    dispatch_tool_call,
    get_gemini_tool_declarations,
    match_confirmation_intent,
)
from app.agent.voice import (
    _pcm16_rms,
    build_live_connect_config,
    build_session_instruction,
)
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


def test_hinglish_confirmation_intents_and_no_pending_guard(tmp_path: Path) -> None:
    """Verify English/Hindi/Hinglish confirmations, rejections, hedges, and missing-proposal guard."""
    for phrase in (
        "Yes",
        "Confirm",
        "Go ahead",
        "Create the tasks",
        "Haan",
        "Haan, confirm hai",
        "Ji haan",
        "Kar do",
        "Bana do",
        "Theek hai, kar do",
    ):
        assert match_confirmation_intent(phrase) == "confirm", phrase

    for cancel_phrase in ("Nahi", "Cancel", "Mat karo", "Cancel kar do"):
        assert match_confirmation_intent(cancel_phrase) == "cancel", cancel_phrase

    for non_confirm in (
        "Maybe, let me check",
        "Wait, hold on",
        "Yes, actually change it to system 21",
        "Should I save them?",
        "System 12 is broken",
        "Yes but change deadline to 10",
    ):
        assert match_confirmation_intent(non_confirm) == "none", non_confirm

    db_file = tmp_path / "no_pending.db"
    init_db(db_file)
    settings = _make_settings(db_file)
    session = create_session(db_file, SessionCreate(mode="outgoing"))
    ctx = SessionToolContext(session=session, settings=settings)

    # Hallucinated proposal ID when zero proposals exist must return no_pending_proposal
    ctx.mark_user_activity("Haan, confirm hai.")
    missing_resp, _ = dispatch_tool_call(
        "confirm_pending_action",
        {"proposal_id": "prop_ses_hallucinated", "decision": "confirm"},
        ctx,
    )
    assert missing_resp["error"]["code"] == "no_pending_proposal"
    assert list_tasks(db_file) == []


def test_gemini_wire_tool_schema_and_latency_config(tmp_path: Path) -> None:
    """Verify tool schemas serialize canonical 'parameters' and low-latency config for Gemini Live."""
    from google import genai
    from google.genai import _live_converters

    settings = Settings(
        gemini_api_key="test-key",
        database_url=f"sqlite:///{(tmp_path / 'wire.db').as_posix()}",
    )
    cfg = build_live_connect_config(
        settings,
        "Test instruction",
        tools=get_gemini_tool_declarations(),
    )
    assert cfg.thinking_config is not None
    assert cfg.thinking_config.thinking_budget == 0
    assert cfg.realtime_input_config is not None
    assert cfg.realtime_input_config.automatic_activity_detection is not None

    client = genai.Client(api_key="test-key")
    wire_payload = _live_converters._LiveConnectParameters_to_mldev(
        client._api_client,
        {"model": settings.gemini_live_model, "config": cfg},
    )
    fn_decls = wire_payload["setup"]["tools"][0]["functionDeclarations"]
    decl_by_name = {
        item.name: item.model_dump(by_alias=True, exclude_none=True)
        for item in fn_decls
    }
    assert "tasks" in decl_by_name["create_tasks"]["parameters"]["properties"]
    assert "parametersJsonSchema" not in decl_by_name["create_tasks"]
    assert "parameters_json_schema" not in decl_by_name["create_tasks"]
    assert "decision" in decl_by_name["confirm_pending_action"]["parameters"]["properties"]


class _QueuedVoiceSession:
    """Minimal scripted Live session supporting queued client messages and speech events."""

    def __init__(self, steps: list[dict]) -> None:
        self._steps = list(steps)
        self._idx = 0
        self._input_queue: asyncio.Queue[None] = asyncio.Queue()
        self.client_contents: list[dict] = []
        self.tool_responses: list[list] = []

    async def send_realtime_input(self, **kwargs) -> None:
        return None

    async def send_client_content(self, **kwargs) -> None:
        self.client_contents.append(kwargs)
        self._input_queue.put_nowait(None)

    async def send_tool_response(self, *, function_responses) -> None:
        self.tool_responses.append(list(function_responses))

    async def receive(self):
        if self._idx >= len(self._steps):
            await asyncio.sleep(0.05)
            return
        step = self._steps[self._idx]
        self._idx += 1
        if step.get("wait_for_input"):
            await asyncio.wait_for(self._input_queue.get(), timeout=2.0)
        for msg in step["messages"]:
            await asyncio.sleep(0.01)
            yield msg


def test_spoken_hinglish_confirm_twice_executes_exactly_once(
    tmp_path: Path, monkeypatch
) -> None:
    """Workflows A/B/D: spoken 'Haan, kar do' + repeated confirm commits tasks exactly once."""
    db_file = tmp_path / "spoken_confirm_once.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    get_settings.cache_clear()

    steps = [
        {
            "wait_for_input": False,
            "messages": [
                SimpleNamespace(
                    tool_call=SimpleNamespace(
                        function_calls=[
                            SimpleNamespace(
                                id="fc_create",
                                name="create_tasks",
                                args={
                                    "tasks": [
                                        {
                                            "title": "System 12 not booting",
                                            "description": "No display output",
                                            "location": "Lab 2",
                                            "asset_identifier": "System 12",
                                            "priority": "High",
                                        },
                                        {
                                            "title": "System 15 network issue",
                                            "description": "No internet",
                                            "location": "Lab 2",
                                            "asset_identifier": "System 15",
                                            "priority": "High",
                                        },
                                    ]
                                },
                            )
                        ]
                    ),
                    tool_call_cancellation=None,
                    server_content=SimpleNamespace(
                        interim_input_transcription=None,
                        input_transcription=None,
                        output_transcription=SimpleNamespace(
                            text="Save both Lab 2 tasks?", finished=True
                        ),
                        interrupted=False,
                        model_turn=None,
                        turn_complete=True,
                    ),
                    go_away=None,
                )
            ],
        },
        {
            "wait_for_input": False,
            "messages": [
                SimpleNamespace(
                    tool_call=None,
                    tool_call_cancellation=None,
                    server_content=SimpleNamespace(
                        interim_input_transcription=None,
                        input_transcription=SimpleNamespace(
                            text="Haan, kar do", finished=True
                        ),
                        output_transcription=None,
                        interrupted=False,
                        model_turn=None,
                        turn_complete=False,
                    ),
                    go_away=None,
                ),
                SimpleNamespace(
                    tool_call=SimpleNamespace(
                        function_calls=[
                            SimpleNamespace(
                                id="fc_dup_confirm",
                                name="confirm_pending_action",
                                args={"decision": "confirm"},
                            )
                        ]
                    ),
                    tool_call_cancellation=None,
                    server_content=None,
                    go_away=None,
                ),
            ],
        },
    ]

    try:
        with TestClient(app) as client:
            ses = client.post("/api/sessions", json={"mode": "outgoing"}).json()
            mock_session = _QueuedVoiceSession(steps)

            @asynccontextmanager
            async def fake_conn(_s, _c):
                yield mock_session

            app.state.live_connector = fake_conn
            with client.websocket_connect(f"/ws/voice/{ses['id']}") as ws:
                assert ws.receive_json()["state"] == "listening"
                events_seen: list[dict] = []
                while len(mock_session.tool_responses) < 2:
                    msg = ws.receive_text()
                    events_seen.append(json.loads(msg))
                # Repeat confirmation text after commit must not duplicate tasks
                ws.send_json({"type": "text_input", "text": "Haan, confirm hai"})
                ws.send_json({"type": "end_session"})

            assert any(e.get("type") == "proposal_created" for e in events_seen)
            assert any(e.get("type") == "proposal_executing" for e in events_seen)
            assert any(
                e.get("type") == "proposal_resolved"
                and e["decision"]["confirmation_status"] == "confirmed"
                for e in events_seen
            )
            # Model's duplicate confirm_pending_action received idempotent already_processed=True
            second_resp = mock_session.tool_responses[1][0].response["output"]
            assert second_resp["already_processed"] is True
            assert len(list_tasks(db_file)) == 2
    finally:
        app.state.live_connector = None
        get_settings.cache_clear()


def test_ui_button_confirm_and_barge_in_sync_with_websocket(
    tmp_path: Path, monkeypatch
) -> None:
    """Workflows E/G: UI Confirm button commits + syncs WS; barge-in keeps awaiting_confirmation."""
    db_file = tmp_path / "ui_btn_sync.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    get_settings.cache_clear()

    steps = [
        {
            "wait_for_input": False,
            "messages": [
                SimpleNamespace(
                    tool_call=SimpleNamespace(
                        function_calls=[
                            SimpleNamespace(
                                id="fc_u1",
                                name="create_tasks",
                                args={
                                    "tasks": [
                                        {
                                            "title": "Projector cable loose",
                                            "description": "HDMI drops signal intermittently.",
                                            "location": "Lab 1",
                                            "asset_identifier": "Projector 1",
                                        }
                                    ]
                                },
                            )
                        ]
                    ),
                    tool_call_cancellation=None,
                    server_content=None,
                    go_away=None,
                ),
                SimpleNamespace(
                    tool_call=None,
                    tool_call_cancellation=None,
                    server_content=SimpleNamespace(
                        interim_input_transcription=None,
                        input_transcription=None,
                        output_transcription=None,
                        interrupted=True,
                        model_turn=None,
                        turn_complete=False,
                    ),
                    go_away=None,
                ),
            ],
        },
        {
            "wait_for_input": True,
            "messages": [],
        },
    ]

    try:
        with TestClient(app) as client:
            ses = client.post("/api/sessions", json={"mode": "outgoing"}).json()
            mock_session = _QueuedVoiceSession(steps)

            @asynccontextmanager
            async def fake_conn(_s, _c):
                yield mock_session

            app.state.live_connector = fake_conn
            with client.websocket_connect(f"/ws/voice/{ses['id']}") as ws:
                assert ws.receive_json()["state"] == "listening"
                proposal_id = ""
                saw_interrupted_awaiting = False
                while True:
                    evt = json.loads(ws.receive_text())
                    if evt.get("type") == "proposal_created":
                        proposal_id = evt["proposal"]["proposal_id"]
                    if evt.get("type") == "interrupted":
                        next_evt = json.loads(ws.receive_text())
                        assert next_evt == {"type": "status", "state": "awaiting_confirmation"}
                        saw_interrupted_awaiting = True
                        break
                assert saw_interrupted_awaiting and proposal_id

                btn_resp = client.post(f"/api/proposals/{proposal_id}/confirm")
                assert btn_resp.status_code == 200
                assert btn_resp.json()["confirmation_status"] == "confirmed"

                while True:
                    evt = json.loads(ws.receive_text())
                    if evt.get("type") == "proposal_resolved":
                        assert evt["decision"]["proposal_id"] == proposal_id
                        assert evt["decision"]["confirmation_status"] == "confirmed"
                        break
                ws.send_json({"type": "end_session"})

            saved = list_tasks(db_file)
            assert len(saved) == 1
            assert saved[0].asset_identifier == "Projector 1"
    finally:
        app.state.live_connector = None
        get_settings.cache_clear()


def test_spoken_db_failure_emits_proposal_failed_without_false_success(
    tmp_path: Path, monkeypatch
) -> None:
    """Workflow J: DB write error during voice confirm emits proposal_failed + error cleanly."""
    db_file = tmp_path / "spoken_db_fail.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    get_settings.cache_clear()

    steps = [
        {
            "wait_for_input": False,
            "messages": [
                SimpleNamespace(
                    tool_call=SimpleNamespace(
                        function_calls=[
                            SimpleNamespace(
                                id="fc_f1",
                                name="create_tasks",
                                args={
                                    "tasks": [
                                        {
                                            "title": "Switch port down",
                                            "description": "Port 4 has no link",
                                            "location": "Network Room",
                                            "asset_identifier": "Switch 2",
                                        }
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
            "messages": [],
        },
    ]

    try:
        with TestClient(app) as client:
            ses = client.post("/api/sessions", json={"mode": "outgoing"}).json()
            mock_session = _QueuedVoiceSession(steps)

            @asynccontextmanager
            async def fake_conn(_s, _c):
                yield mock_session

            app.state.live_connector = fake_conn
            with client.websocket_connect(f"/ws/voice/{ses['id']}") as ws:
                assert ws.receive_json()["state"] == "listening"
                while True:
                    evt = json.loads(ws.receive_text())
                    if evt.get("type") == "proposal_created":
                        break

                def broken_confirm(*_args, **_kwargs):
                    raise RuntimeError("Simulated disk I/O error")

                monkeypatch.setattr("app.agent.voice.confirm_pending_action", broken_confirm)
                ws.send_json({"type": "text_input", "text": "Theek hai, kar do"})

                saw_failed = False
                saw_error = False
                while not (saw_failed and saw_error):
                    evt = json.loads(ws.receive_text())
                    if evt.get("type") == "proposal_failed":
                        saw_failed = True
                    if evt.get("type") == "error" and evt.get("code") == "database_failure":
                        saw_error = True
                assert saw_failed and saw_error
                ws.send_json({"type": "end_session"})

            assert list_tasks(db_file) == []
    finally:
        app.state.live_connector = None
        get_settings.cache_clear()
