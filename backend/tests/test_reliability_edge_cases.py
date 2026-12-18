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
    detect_spoken_language_hint,
    dispatch_tool_call,
    get_gemini_tool_declarations,
    match_confirmation_intent,
    normalize_input_transcript_for_session,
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
        "जी हां",
        "जी हाँ",
        "हाँ, कर दो",
        "कन्फर्म कर दो",
        "हाँ कन्फर्म है",
        "ठीक है, कर दो",
    ):
        assert match_confirmation_intent(phrase) == "confirm", phrase

    for cancel_phrase in ("Nahi", "Cancel", "Mat karo", "Cancel kar do", "नहीं", "मत करो"):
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


def test_gemini_wire_tool_schema_and_latency_config(tmp_path: Path, monkeypatch) -> None:
    """Verify tool schemas serialize canonical 'parameters' and model-appropriate thinking settings."""
    from google import genai
    from google.genai import _live_converters, types

    monkeypatch.delenv("GEMINI_LIVE_MODEL", raising=False)
    settings_31 = Settings(
        gemini_api_key="test-key",
        gemini_live_model="gemini-3.1-flash-live-preview",
        database_url=f"sqlite:///{(tmp_path / 'wire.db').as_posix()}",
    )
    cfg = build_live_connect_config(
        settings_31,
        "Test instruction",
        tools=get_gemini_tool_declarations(),
    )
    assert cfg.thinking_config is None
    assert cfg.realtime_input_config is not None
    vad = cfg.realtime_input_config.automatic_activity_detection
    assert vad is not None
    assert vad.start_of_speech_sensitivity == types.StartSensitivity.START_SENSITIVITY_HIGH
    assert vad.silence_duration_ms == 700
    assert vad.end_of_speech_sensitivity is None

    settings_25 = Settings(
        gemini_api_key="test-key",
        gemini_live_model="gemini-2.5-flash-native-audio-preview-12-2025",
        database_url=f"sqlite:///{(tmp_path / 'wire25.db').as_posix()}",
    )
    cfg_25 = build_live_connect_config(
        settings_25,
        "Test instruction",
        tools=get_gemini_tool_declarations(),
    )
    assert cfg_25.thinking_config is None

    client = genai.Client(api_key="test-key")
    wire_payload = _live_converters._LiveConnectParameters_to_mldev(
        client._api_client,
        {"model": settings_31.gemini_live_model, "config": cfg},
    )
    wire_payload_25 = _live_converters._LiveConnectParameters_to_mldev(
        client._api_client,
        {"model": settings_25.gemini_live_model, "config": cfg_25},
    )
    assert "setup" in wire_payload_25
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
        self.realtime_texts: list[str] = []
        self.tool_responses: list[list] = []

    async def send_realtime_input(self, **kwargs) -> None:
        if kwargs.get("text") is not None:
            self.realtime_texts.append(str(kwargs["text"]))
            self._input_queue.put_nowait(None)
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


class _DroppingSession(_QueuedVoiceSession):
    """Simulates a transient 1011 drop mid-session after yielding initial steps."""

    async def receive(self):
        async for item in super().receive():
            yield item
        raise RuntimeError("received 1011 (internal error) Internal error occurred.")


def test_bounded_provider_reconnect_preserves_pending_state_without_replay(
    tmp_path: Path, monkeypatch
) -> None:
    """Verify 1 bounded reconnect preserves pending proposal and executes Hindi 'जी हां' once."""
    db_file = tmp_path / "reconnect_preserve.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    get_settings.cache_clear()

    first_steps = [
        {
            "wait_for_input": False,
            "messages": [
                SimpleNamespace(
                    tool_call=SimpleNamespace(
                        function_calls=[
                            SimpleNamespace(
                                id="fc_drop_1",
                                name="create_tasks",
                                args={
                                    "tasks": [
                                        {
                                            "title": "System 16 not working",
                                            "description": "No display in Lab 2",
                                            "location": "Lab 2",
                                            "asset_identifier": "System 16",
                                            "priority": "High",
                                        }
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
                            text="Shall I create System 16 task?", finished=True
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
    second_steps = [
        {
            "wait_for_input": False,
            "messages": [
                SimpleNamespace(
                    tool_call=None,
                    tool_call_cancellation=None,
                    server_content=SimpleNamespace(
                        interim_input_transcription=None,
                        input_transcription=SimpleNamespace(
                            text="जी हां", finished=True
                        ),
                        output_transcription=SimpleNamespace(
                            text="Done.", finished=True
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
            "wait_for_input": True,
            "messages": [],
        },
    ]

    configs_seen: list[str] = []
    attempt_num = 0

    @asynccontextmanager
    async def recovering_connector(_s, config):
        nonlocal attempt_num
        configs_seen.append(str(config.system_instruction))
        attempt_num += 1
        if attempt_num == 1:
            yield _DroppingSession(first_steps)
        else:
            yield _QueuedVoiceSession(second_steps)

    try:
        with TestClient(app) as client:
            ses = client.post("/api/sessions", json={"mode": "outgoing"}).json()
            app.state.live_connector = recovering_connector
            with client.websocket_connect(f"/ws/voice/{ses['id']}") as ws:
                assert ws.receive_json()["state"] == "listening"
                saw_proposal = False
                saw_warning = False
                saw_resolved = False
                while not (saw_proposal and saw_warning and saw_resolved):
                    evt = json.loads(ws.receive_text())
                    if evt.get("type") == "proposal_created":
                        saw_proposal = True
                    elif evt.get("type") == "warning":
                        saw_warning = True
                    elif (
                        evt.get("type") == "proposal_resolved"
                        and evt["decision"]["confirmation_status"] == "confirmed"
                    ):
                        saw_resolved = True
                ws.send_json({"type": "end_session"})

            assert len(configs_seen) == 2
            assert "Recovered Connection State" in configs_seen[1]
            saved = list_tasks(db_file)
            assert len(saved) == 1
            assert saved[0].asset_identifier == "System 16"
    finally:
        app.state.live_connector = None
        get_settings.cache_clear()


def test_short_ha_and_multilingual_confirmation_phrases() -> None:
    """Confirm brief speech/ASR variations in English, Hindi, and Hinglish without false positives."""
    for phrase in (
        "Ha",
        "ha.",
        "Haa",
        "हा",
        "हाँ।",
        "जी हाँ।",
        "हां।",
        "कर दो।",
        "Haan, kar do.",
        "Bana do.",
        "Yes.",
        "Confirm",
        "Go ahead",
    ):
        assert match_confirmation_intent(phrase) == "confirm", f"Expected confirm for {phrase!r}"

    for non_confirm in (
        "Ha, actually change it to System 21",
        "Haan lekin Lab 3 bhi hai",
        "Ok maybe later",
        "Hmm",
    ):
        assert match_confirmation_intent(non_confirm) == "none", (
            f"Expected none for {non_confirm!r}"
        )


def test_language_adaptation_instructions_present(tmp_path: Path) -> None:
    """Ensure session instructions enforce dynamic English/Hindi/Hinglish matching without Hindi lock-in."""
    db_file = tmp_path / "lang_prompt.db"
    init_db(db_file)
    ses = create_session(db_file, SessionCreate(mode="incoming", display_name="Priya"))
    settings = _make_settings(db_file)
    instruction = build_session_instruction(ses, settings)
    assert "Language Rules" in instruction
    assert "Please speak in English" in instruction
    assert "Kripya iski pushti karein" in instruction
    assert "Tomorrow =" in instruction
    assert "Shift Mode: incoming" in instruction
    assert "Haan, confirm hai" not in instruction


def test_single_chunk_unfinished_ha_transcription_confirms(
    tmp_path: Path, monkeypatch
) -> None:
    """A single loud PCM chunk + unfinished 'ha' transcription commits once on turn_complete."""
    db_file = tmp_path / "ha_unfinished.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    get_settings.cache_clear()

    turns = [
        {
            "wait_for_input": False,
            "messages": [
                SimpleNamespace(
                    tool_call=SimpleNamespace(
                        function_calls=[
                            SimpleNamespace(
                                id="fc_ha_1",
                                name="create_tasks",
                                args={
                                    "tasks": [
                                        {
                                            "title": "Lab 2 AC not cooling",
                                            "description": "AC blower running warm air.",
                                            "location": "Lab 2",
                                            "asset_identifier": "AC Unit 1",
                                            "priority": "Medium",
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
            "wait_for_input": False,
            "messages": [
                SimpleNamespace(
                    tool_call=None,
                    tool_call_cancellation=None,
                    server_content=SimpleNamespace(
                        interim_input_transcription=None,
                        input_transcription=None,
                        output_transcription=SimpleNamespace(
                            text="I staged the Lab 2 AC task. Should I save it?",
                            finished=True,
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
            "wait_for_input": True,
            "messages": [
                SimpleNamespace(
                    tool_call=None,
                    tool_call_cancellation=None,
                    server_content=SimpleNamespace(
                        interim_input_transcription=None,
                        input_transcription=SimpleNamespace(text="ha", finished=None),
                        output_transcription=SimpleNamespace(text="Done.", finished=False),
                        interrupted=False,
                        model_turn=None,
                        turn_complete=True,
                    ),
                    go_away=None,
                )
            ],
        },
        {"wait_for_input": True, "messages": []},
    ]

    class _AudioQueueSession(_QueuedVoiceSession):
        async def send_realtime_input(self, **kwargs) -> None:
            if kwargs.get("audio") is not None:
                self._input_queue.put_nowait(None)
            await super().send_realtime_input(**kwargs)

    fake_session = _AudioQueueSession(turns)

    @asynccontextmanager
    async def connector(_s, _cfg):
        yield fake_session

    try:
        with TestClient(app) as client:
            ses = client.post("/api/sessions", json={"mode": "outgoing"}).json()
            app.state.live_connector = connector
            with client.websocket_connect(f"/ws/voice/{ses['id']}") as ws:
                assert ws.receive_json()["state"] == "listening"
                saw_proposal = False
                while not saw_proposal:
                    evt = ws.receive_json()
                    if evt.get("type") == "proposal_created":
                        saw_proposal = True
                while True:
                    evt = ws.receive_json()
                    if evt.get("type") == "status" and evt.get("state") == "awaiting_confirmation":
                        break

                # Send exactly ONE 50ms loud PCM frame for brief "ha" syllable (>220 RMS)
                loud_chunk = (b"\x00\x05") * 800
                ws.send_bytes(loud_chunk)

                saw_finalize = False
                saw_confirmed = False
                while not (saw_finalize and saw_confirmed):
                    evt = ws.receive_json()
                    if evt.get("type") == "transcript_finalize" and evt.get("speaker") == "user":
                        saw_finalize = True
                    elif (
                        evt.get("type") == "proposal_resolved"
                        and evt["decision"]["confirmation_status"] == "confirmed"
                    ):
                        saw_confirmed = True
                ws.send_json({"type": "end_session"})

            saved = list_tasks(db_file)
            assert len(saved) == 1
            assert saved[0].location == "Lab 2"
    finally:
        app.state.live_connector = None
        get_settings.cache_clear()


def test_auto_extraction_normalization_and_asset_fallback_lookup(tmp_path: Path) -> None:
    """Verify omitted description/priority normalization and asset-in-title fallback lookup."""
    db_file = tmp_path / "extract_norm.db"
    init_db(db_file)
    settings = _make_settings(db_file)
    ses = create_session(db_file, SessionCreate(mode="outgoing"))
    ctx = SessionToolContext(session=ses, settings=settings)

    # Description omitted + priority alias 'urgent' -> staged cleanly without extra prompts
    resp, evts = dispatch_tool_call(
        "create_tasks",
        {
            "tasks": [
                {
                    "title": "Lab 3 projector not starting",
                    "location": "Lab 3",
                    "priority": "urgent",
                    "priority_reason": "10 AM seminar tomorrow",
                }
            ]
        },
        ctx,
    )
    assert "output" in resp
    assert resp["output"]["status"] == "awaiting_confirmation"
    prop_id = resp["output"]["proposal_id"]
    assert any(e["type"] == "proposal_created" for e in evts)
    assert list_tasks(db_file) == []  # Never auto-saved before explicit approval

    ctx.mark_user_activity("Okay")
    assert match_confirmation_intent("Okay") == "confirm"
    assert match_confirmation_intent("Ok what is pending") == "none"

    c_resp, _ = dispatch_tool_call(
        "confirm_pending_action",
        {"proposal_id": prop_id, "decision": "confirm"},
        ctx,
    )
    assert c_resp["output"]["confirmation_status"] == "confirmed"
    saved = list_tasks(db_file)
    assert len(saved) == 1
    assert saved[0].priority.value == "High"

    # Incoming session updates via asset_identifier='Projector' even though DB asset_identifier=None
    ses_in = create_session(db_file, SessionCreate(mode="incoming"))
    ctx_in = SessionToolContext(session=ses_in, settings=settings)
    upd_resp, _ = dispatch_tool_call(
        "update_task",
        {"location": "Computer Lab 3", "asset_identifier": "Projector", "status": "Resolved"},
        ctx_in,
    )
    assert "output" in upd_resp
    upd_prop = upd_resp["output"]["proposal_id"]
    ctx_in.mark_user_activity("Yes")
    upd_c, _ = dispatch_tool_call(
        "confirm_pending_action",
        {"proposal_id": upd_prop, "decision": "confirm"},
        ctx_in,
    )
    assert upd_c["output"]["confirmation_status"] == "confirmed"
    assert list_tasks(db_file)[0].status == TaskStatus.RESOLVED


def test_barge_in_interrupted_preserves_user_confirmation_buffer(
    tmp_path: Path, monkeypatch
) -> None:
    """Barge-in interrupted event must not discard user's partial/preceding spoken confirmation."""
    db_file = tmp_path / "bargein_preserve.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    get_settings.cache_clear()

    turns = [
        {
            "wait_for_input": False,
            "messages": [
                SimpleNamespace(
                    tool_call=SimpleNamespace(
                        function_calls=[
                            SimpleNamespace(
                                id="fc_bi_1",
                                name="create_tasks",
                                args={
                                    "tasks": [
                                        {
                                            "title": "Switch 2 power fault",
                                            "description": "No power on rack switch 2.",
                                            "location": "Network Room",
                                            "asset_identifier": "Switch 2",
                                            "priority": "High",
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
            "wait_for_input": False,
            "messages": [
                SimpleNamespace(
                    tool_call=None,
                    tool_call_cancellation=None,
                    server_content=SimpleNamespace(
                        interim_input_transcription=None,
                        input_transcription=None,
                        output_transcription=SimpleNamespace(
                            text="Shall I save Switch 2?",
                            finished=True,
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
            "wait_for_input": True,
            "messages": [
                SimpleNamespace(
                    tool_call=None,
                    tool_call_cancellation=None,
                    server_content=SimpleNamespace(
                        interim_input_transcription=None,
                        input_transcription=SimpleNamespace(text="हां", finished=None),
                        output_transcription=None,
                        interrupted=True,
                        model_turn=None,
                        turn_complete=False,
                    ),
                    go_away=None,
                ),
                SimpleNamespace(
                    tool_call=None,
                    tool_call_cancellation=None,
                    server_content=SimpleNamespace(
                        interim_input_transcription=None,
                        input_transcription=None,
                        output_transcription=SimpleNamespace(text="Saved.", finished=True),
                        interrupted=False,
                        model_turn=None,
                        turn_complete=True,
                    ),
                    go_away=None,
                ),
            ],
        },
        {"wait_for_input": True, "messages": []},
    ]

    class _AudioQueueSession(_QueuedVoiceSession):
        async def send_realtime_input(self, **kwargs) -> None:
            if kwargs.get("audio") is not None:
                self._input_queue.put_nowait(None)
            await super().send_realtime_input(**kwargs)

    try:
        with TestClient(app) as client:
            ses = client.post("/api/sessions", json={"mode": "outgoing"}).json()
            app.state.live_connector = None

            @asynccontextmanager
            async def conn(_s, _c):
                yield _AudioQueueSession(turns)

            app.state.live_connector = conn
            with client.websocket_connect(f"/ws/voice/{ses['id']}") as ws:
                assert ws.receive_json()["state"] == "listening"
                while True:
                    evt = ws.receive_json()
                    if evt.get("type") == "status" and evt.get("state") == "awaiting_confirmation":
                        break
                ws.send_bytes((b"\x00\x05") * 800)
                while True:
                    evt = ws.receive_json()
                    if (
                        evt.get("type") == "proposal_resolved"
                        and evt["decision"]["confirmation_status"] == "confirmed"
                    ):
                        break
                ws.send_json({"type": "end_session"})

            assert len(list_tasks(db_file)) == 1
    finally:
        app.state.live_connector = None
        get_settings.cache_clear()


def test_generate_handover_auto_synthesizes_summary_without_user_text(tmp_path: Path) -> None:
    """Calling generate_handover with {} or generic placeholder automatically summarizes tasks, priorities, and deadlines."""
    from datetime import datetime, timezone
    from app.services import get_handover

    db_file = tmp_path / "auto_handover.db"
    init_db(db_file)
    settings = _make_settings(db_file)
    ses_out = create_session(db_file, SessionCreate(mode="outgoing", display_name="Neha"))
    ctx = SessionToolContext(session=ses_out, settings=settings)

    due_iso = "2026-12-18T03:30:00+00:00"  # 09:00 AM IST
    prop_t, _ = dispatch_tool_call(
        "create_tasks",
        {
            "tasks": [
                {
                    "title": "System 12 not booting",
                    "description": "Power light blinks with no display.",
                    "location": "Lab 2",
                    "asset_identifier": "System 12",
                    "priority": "High",
                    "priority_reason": "9 AM practical",
                    "due_at": due_iso,
                },
                {
                    "title": "Keyboard replacement",
                    "description": "Replaced broken keyboard.",
                    "location": "Lab 1",
                    "asset_identifier": "System 4",
                    "priority": "Low",
                },
            ]
        },
        ctx,
    )
    ctx.mark_user_activity("Yes")
    dispatch_tool_call(
        "confirm_pending_action",
        {"proposal_id": prop_t["output"]["proposal_id"], "decision": "confirm"},
        ctx,
    )
    # Mark task #2 resolved so handover includes both pending and completed items
    prop_u, _ = dispatch_tool_call(
        "update_task",
        {"asset_identifier": "System 4", "location": "Lab 1", "status": "Resolved"},
        ctx,
    )
    ctx.mark_user_activity("Yes")
    dispatch_tool_call(
        "confirm_pending_action",
        {"proposal_id": prop_u["output"]["proposal_id"], "decision": "confirm"},
        ctx,
    )

    # User asks "Generate a handover summary" -> called with NO summary args
    ho_resp, ho_evts = dispatch_tool_call("generate_handover", {}, ctx)
    assert "output" in ho_resp
    out = ho_resp["output"]
    assert out["status"] == "awaiting_confirmation"
    assert "System 12 not booting" in out["summary"]
    assert "High priority" in out["summary"]
    assert "Lab 2" in out["summary"]
    assert "9:00 AM" in out["summary"]
    assert "Keyboard replacement" in out["summary"]
    assert any(e["type"] == "proposal_created" for e in ho_evts)
    assert get_handover(db_file, 1) is None  # Never saved before confirmation

    ctx.mark_user_activity("Yes")
    ho_conf, _ = dispatch_tool_call(
        "confirm_pending_action",
        {"proposal_id": out["proposal_id"], "decision": "confirm"},
        ctx,
    )
    assert ho_conf["output"]["confirmation_status"] == "confirmed"

    # Incoming shift session retrieves the saved handover snapshot via get_last_handover
    ses_in = create_session(db_file, SessionCreate(mode="incoming", display_name="Arjun"))
    ctx_in = SessionToolContext(session=ses_in, settings=settings)
    last_ho, _ = dispatch_tool_call("get_last_handover", {}, ctx_in)
    assert last_ho["output"]["has_handover"] is True
    saved_ho = last_ho["output"]["data"]["handover"]
    assert "System 12 not booting" in saved_ho["summary"]
    assert len(saved_ho["pending_tasks"]) == 1
    assert len(saved_ho["completed_tasks"]) == 1

    # Also verify generic placeholder summary gets replaced automatically
    ses_out2 = create_session(db_file, SessionCreate(mode="outgoing"))
    ctx2 = SessionToolContext(session=ses_out2, settings=settings)
    ho_gen, _ = dispatch_tool_call(
        "generate_handover",
        {"summary": "Shift handover summary based on current activity."},
        ctx2,
    )
    assert "System 12 not booting" in ho_gen["output"]["summary"]


def test_transcription_chunk_preserves_repeated_digits_and_subwords() -> None:
    """Delta fragments like '1'+'1' or 'jam'+'ming' must not be dropped by substring checks."""
    from app.agent.voice import _append_transcription_chunk

    buf = ""
    for delta in ["the ", "1", "1", ":00 ", "a.m. ", "jam", "ming ", "in ", "Lab ", "1"]:
        buf = _append_transcription_chunk(buf, delta)
    assert buf == "the 11:00 a.m. jamming in Lab 1"

    assert _append_transcription_chunk("Hello", "Hello there") == "Hello there"
    assert _append_transcription_chunk("Hello world", "Hello world") == "Hello world"


def test_pre_tool_confirmation_suppresses_duplicate_post_tool_audio_and_text(
    tmp_path: Path, monkeypatch
) -> None:
    """If Gemini emits confirmation audio+text before create_tasks, suppress post-tool repeat."""
    db_file = tmp_path / "suppress_post_tool.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    get_settings.cache_clear()

    pre_audio = b"\x01\x02" * 160
    post_audio_dup = b"\x03\x04" * 160
    post_confirm_audio = b"\x05\x06" * 160

    turns = [
        {
            "wait_for_input": False,
            "messages": [
                SimpleNamespace(
                    tool_call=None,
                    tool_call_cancellation=None,
                    server_content=SimpleNamespace(
                        interim_input_transcription=None,
                        input_transcription=SimpleNamespace(text="System 12 fault in Lab 2", finished=None),
                        output_transcription=SimpleNamespace(
                            text="I have proposed fixing System 12 in Lab 2. Shall I save it?",
                            finished=None,
                        ),
                        interrupted=False,
                        model_turn=SimpleNamespace(
                            parts=[
                                SimpleNamespace(
                                    inline_data=SimpleNamespace(mime_type="audio/pcm;rate=24000", data=pre_audio),
                                    text=None,
                                )
                            ]
                        ),
                        turn_complete=False,
                    ),
                    go_away=None,
                ),
                SimpleNamespace(
                    tool_call=SimpleNamespace(
                        function_calls=[
                            SimpleNamespace(
                                id="fc_dup_pre",
                                name="create_tasks",
                                args={
                                    "tasks": [
                                        {
                                            "title": "System 12 fault",
                                            "description": "Fault reported in Lab 2.",
                                            "location": "Lab 2",
                                            "asset_identifier": "System 12",
                                            "priority": "Medium",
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
                # Simulated native-audio post-tool echo of the exact same confirmation sentence
                SimpleNamespace(
                    tool_call=None,
                    tool_call_cancellation=None,
                    server_content=SimpleNamespace(
                        interim_input_transcription=None,
                        input_transcription=None,
                        output_transcription=SimpleNamespace(
                            text="I have proposed fixing System 12 in Lab 2. Shall I save it?",
                            finished=True,
                        ),
                        interrupted=False,
                        model_turn=SimpleNamespace(
                            parts=[
                                SimpleNamespace(
                                    inline_data=SimpleNamespace(mime_type="audio/pcm;rate=24000", data=post_audio_dup),
                                    text=None,
                                )
                            ]
                        ),
                        turn_complete=True,
                    ),
                    go_away=None,
                ),
            ],
        },
        # Next turn: user says "Yes." and confirm_pending_action confirms;
        # Turn #3 afterwards must NOT be muted even when _execute_confirmation_from_utterance checks "Yes."!
        {
            "wait_for_input": True,
            "messages": [
                SimpleNamespace(
                    tool_call=None,
                    tool_call_cancellation=None,
                    server_content=SimpleNamespace(
                        interim_input_transcription=None,
                        input_transcription=SimpleNamespace(text="Yes.", finished=None),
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
                                id="fc_conf_after",
                                name="confirm_pending_action",
                                args={"decision": "confirm"},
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
                        output_transcription=SimpleNamespace(text="Task saved.", finished=True),
                        interrupted=False,
                        model_turn=SimpleNamespace(
                            parts=[
                                SimpleNamespace(
                                    inline_data=SimpleNamespace(mime_type="audio/pcm;rate=24000", data=post_confirm_audio),
                                    text=None,
                                )
                            ]
                        ),
                        turn_complete=True,
                    ),
                    go_away=None,
                ),
            ],
        },
        # Turn 3 verifies subsequent speech after "Yes." is never muted by stale suppress flag
        {
            "wait_for_input": True,
            "messages": [
                SimpleNamespace(
                    tool_call=None,
                    tool_call_cancellation=None,
                    server_content=SimpleNamespace(
                        interim_input_transcription=None,
                        input_transcription=SimpleNamespace(text="Anything else?", finished=None),
                        output_transcription=SimpleNamespace(text="You are all set.", finished=True),
                        interrupted=False,
                        model_turn=SimpleNamespace(
                            parts=[
                                SimpleNamespace(
                                    inline_data=SimpleNamespace(mime_type="audio/pcm;rate=24000", data=post_confirm_audio),
                                    text=None,
                                )
                            ]
                        ),
                        turn_complete=True,
                    ),
                    go_away=None,
                )
            ],
        },
        {"wait_for_input": True, "messages": []},
    ]

    class _AudioAwareSession(_QueuedVoiceSession):
        async def send_realtime_input(self, **kwargs) -> None:
            if kwargs.get("audio") is not None:
                self._input_queue.put_nowait(None)
            await super().send_realtime_input(**kwargs)

    try:
        with TestClient(app) as client:
            ses = client.post("/api/sessions", json={"mode": "outgoing"}).json()
            fake_session = _AudioAwareSession(turns)

            @asynccontextmanager
            async def conn(_s, _c):
                yield fake_session

            app.state.live_connector = conn
            audio_packets: list[bytes] = []
            assistant_transcripts: list[str] = []

            with client.websocket_connect(f"/ws/voice/{ses['id']}") as ws:
                assert ws.receive_json()["state"] == "listening"
                # Wait for Turn 1 completion
                while True:
                    msg = ws.receive()
                    if msg.get("bytes"):
                        audio_packets.append(msg["bytes"])
                    elif msg.get("text"):
                        evt = json.loads(msg["text"])
                        if evt.get("type") == "transcript" and evt.get("speaker") == "assistant":
                            assistant_transcripts.append(evt["text"])
                        if evt.get("type") == "turn_complete":
                            break

                assert audio_packets == [pre_audio]
                assert assistant_transcripts == [
                    "I have proposed fixing System 12 in Lab 2. Shall I save it?"
                ]
                # Tool response told Gemini NOT to repeat itself
                assert "Do NOT speak again" in fake_session.tool_responses[0][0].response["output"]["message"]

                # Send Turn 2 speech ("Yes.")
                ws.send_bytes((b"\x00\x05") * 800)
                while True:
                    msg = ws.receive()
                    if msg.get("bytes"):
                        audio_packets.append(msg["bytes"])
                    elif msg.get("text"):
                        evt = json.loads(msg["text"])
                        if evt.get("type") == "transcript" and evt.get("speaker") == "assistant":
                            assistant_transcripts.append(evt["text"])
                        if evt.get("type") == "turn_complete":
                            break

                # Send Turn 3 speech ("Anything else?") - must NOT be suppressed!
                ws.send_bytes((b"\x00\x05") * 800)
                turn3_audio: list[bytes] = []
                turn3_text: list[str] = []
                while True:
                    msg = ws.receive()
                    if msg.get("bytes"):
                        turn3_audio.append(msg["bytes"])
                    elif msg.get("text"):
                        evt = json.loads(msg["text"])
                        if evt.get("type") == "transcript" and evt.get("speaker") == "assistant":
                            turn3_text.append(evt["text"])
                        if evt.get("type") == "turn_complete":
                            break

                assert turn3_audio == [post_confirm_audio]
                assert turn3_text == ["You are all set."]
                ws.send_json({"type": "end_session"})

            assert len(list_tasks(db_file)) == 1
    finally:
        app.state.live_connector = None
        get_settings.cache_clear()


def test_gemini_25_thinking_budget_and_no_double_backend_confirm_note(
    tmp_path: Path, monkeypatch
) -> None:
    """Verify 2.5 config disables thinking overhead and fallback confirm does not trigger Turn 2 if already spoken."""
    db_file = tmp_path / "no_dup_turn2.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    monkeypatch.setenv("GEMINI_LIVE_MODEL", "gemini-2.5-flash-native-audio-preview-12-2025")
    get_settings.cache_clear()

    cfg_25 = build_live_connect_config(get_settings(), "Instruction")
    assert cfg_25.thinking_config is None

    turns = [
        {
            "wait_for_input": False,
            "messages": [
                SimpleNamespace(
                    tool_call=SimpleNamespace(
                        function_calls=[
                            SimpleNamespace(
                                id="fc_c1",
                                name="create_tasks",
                                args={
                                    "tasks": [
                                        {
                                            "title": "Lab 1 Monitor dead",
                                            "description": "No display.",
                                            "location": "Lab 1",
                                            "asset_identifier": "System 3",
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
                        output_transcription=SimpleNamespace(text="Shall I save this task?", finished=True),
                        interrupted=False,
                        model_turn=None,
                        turn_complete=True,
                    ),
                    go_away=None,
                ),
            ],
        },
        # User says "Haan" and model speaks "Task saved." without calling confirm_pending_action;
        # fallback commits DB cleanly WITHOUT sending a duplicate "[Backend Confirmation Executed]" prompt.
        {
            "wait_for_input": True,
            "messages": [
                SimpleNamespace(
                    tool_call=None,
                    tool_call_cancellation=None,
                    server_content=SimpleNamespace(
                        interim_input_transcription=None,
                        input_transcription=SimpleNamespace(text="Haan", finished=None),
                        output_transcription=SimpleNamespace(text="Task saved.", finished=True),
                        interrupted=False,
                        model_turn=None,
                        turn_complete=True,
                    ),
                    go_away=None,
                )
            ],
        },
        {"wait_for_input": True, "messages": []},
    ]

    class _AudioAwareSession(_QueuedVoiceSession):
        async def send_realtime_input(self, **kwargs) -> None:
            if kwargs.get("audio") is not None:
                self._input_queue.put_nowait(None)
            await super().send_realtime_input(**kwargs)

    try:
        with TestClient(app) as client:
            ses = client.post("/api/sessions", json={"mode": "outgoing"}).json()
            fake_session = _AudioAwareSession(turns)

            @asynccontextmanager
            async def conn(_s, _c):
                yield fake_session

            app.state.live_connector = conn
            with client.websocket_connect(f"/ws/voice/{ses['id']}") as ws:
                assert ws.receive_json()["state"] == "listening"
                while True:
                    evt = ws.receive_json()
                    if evt.get("type") == "status" and evt.get("state") == "awaiting_confirmation":
                        break
                ws.send_bytes((b"\x00\x05") * 800)
                while True:
                    evt = ws.receive_json()
                    if evt.get("type") == "proposal_resolved":
                        break
                ws.send_json({"type": "end_session"})

            assert len(list_tasks(db_file)) == 1
            assert not any("Backend Confirmation Executed" in txt for txt in fake_session.realtime_texts)
    finally:
        app.state.live_connector = None
        get_settings.cache_clear()


def test_patch_task_edits_and_clears_optional_fields_cleanly(
    tmp_path: Path, monkeypatch
) -> None:
    """Verify PATCH /api/tasks/{id} updates title/description/assigned_to and clears optional fields."""
    import sqlite3

    db_file = tmp_path / "legacy_patch.db"
    # Simulate a pre-existing DB without the assigned_to column to verify init_db migration
    conn = sqlite3.connect(str(db_file))
    conn.executescript(
        """
        CREATE TABLE tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            location TEXT NOT NULL,
            asset_identifier TEXT,
            status TEXT NOT NULL DEFAULT 'Open',
            priority TEXT NOT NULL DEFAULT 'Medium',
            priority_reason TEXT,
            due_at TEXT,
            reported_by TEXT,
            resolution_notes TEXT,
            is_demo INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            resolved_at TEXT
        );
        INSERT INTO tasks (title, description, location, asset_identifier, status, priority, resolution_notes, created_at, updated_at)
        VALUES ('Projector dim', 'Initial description', 'Lab 1', 'Projector 1', 'Open', 'Medium', 'Old note', '2026-12-18T00:00:00+00:00', '2026-12-18T00:00:00+00:00');
        """
    )
    conn.close()

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    get_settings.cache_clear()
    try:
        with TestClient(app) as client:
            patch_resp = client.patch(
                "/api/tasks/1",
                json={
                    "title": "Projector bulb replacement",
                    "description": "Updated dimmer output description after inspection",
                    "priority": "High",
                    "status": "In Progress",
                    "assigned_to": "Ravi",
                    "resolution_notes": "",
                },
            )
            assert patch_resp.status_code == 200
            body = patch_resp.json()
            assert body["title"] == "Projector bulb replacement"
            assert body["description"] == "Updated dimmer output description after inspection"
            assert body["priority"] == "High"
            assert body["status"] == "In Progress"
            assert body["assigned_to"] == "Ravi"
            assert body["resolution_notes"] is None

            # Verify persistence across subsequent GET /api/tasks and clearing assigned_to alone
            clear_resp = client.patch("/api/tasks/1", json={"assigned_to": ""})
            assert clear_resp.status_code == 200
            assert clear_resp.json()["assigned_to"] is None

            all_tasks = client.get("/api/tasks").json()
            assert len(all_tasks) == 1
            assert all_tasks[0]["description"] == "Updated dimmer output description after inspection"
            assert all_tasks[0]["assigned_to"] is None
    finally:
        get_settings.cache_clear()


def test_incoming_shift_batch_task_allocation_without_duplicates(tmp_path: Path) -> None:
    """Verify incoming shift retrieves pending tasks and confirms batch assignment to existing rows."""
    db_file = tmp_path / "incoming_alloc.db"
    init_db(db_file)
    settings = _make_settings(db_file)

    ses_out = create_session(db_file, SessionCreate(mode="outgoing", display_name="Neha"))
    ctx_out = SessionToolContext(session=ses_out, settings=settings)
    prop, _ = dispatch_tool_call(
        "create_tasks",
        {
            "tasks": [
                {
                    "title": "System 12 not booting",
                    "description": "No display at boot.",
                    "location": "Lab 2",
                    "asset_identifier": "System 12",
                    "priority": "High",
                    "due_at": "2026-12-19T09:00:00+05:30",
                },
                {
                    "title": "Switch 3 port fault",
                    "description": "No link LED on port 3.",
                    "location": "Network Room",
                    "asset_identifier": "Switch 3",
                    "priority": "Medium",
                },
            ]
        },
        ctx_out,
    )
    ctx_out.mark_user_activity("Yes")
    dispatch_tool_call(
        "confirm_pending_action",
        {"proposal_id": prop["output"]["proposal_id"], "decision": "confirm"},
        ctx_out,
    )

    # Incoming session WITH display_name="Ravi"
    ses_in = create_session(db_file, SessionCreate(mode="incoming", display_name="Ravi"))
    ctx_in = SessionToolContext(session=ses_in, settings=settings)

    ho_res, _ = dispatch_tool_call("get_last_handover", {}, ctx_in)
    assert ho_res["output"]["pending_count"] == 2
    assert ho_res["output"]["incoming_employee_name"] == "Ravi"
    assert "allocation_guidance" in ho_res["output"]

    list_res, _ = dispatch_tool_call("list_tasks", {"status": "Open"}, ctx_in)
    assert list_res["output"]["count"] == 2
    assert list_res["output"]["incoming_employee_name"] == "Ravi"

    # Batch assign via "me" resolves cleanly to session display_name="Ravi" and awaits confirmation
    assign_prop, events = dispatch_tool_call(
        "update_task",
        {"task_ids": [1, 2], "assigned_to": "me"},
        ctx_in,
    )
    assert assign_prop["output"]["status"] == "awaiting_confirmation"
    assert assign_prop["output"]["task_ids"] == [1, 2]
    assert assign_prop["output"]["proposed_updates"]["assigned_to"] == "Ravi"
    assert any(e["type"] == "proposal_created" for e in events)
    # Not yet persisted before confirmation!
    assert all(t.assigned_to is None for t in list_tasks(db_file))

    ctx_in.mark_user_activity("Yes")
    conf_res, _ = dispatch_tool_call(
        "confirm_pending_action",
        {"proposal_id": assign_prop["output"]["proposal_id"], "decision": "confirm"},
        ctx_in,
    )
    assert conf_res["output"]["confirmation_status"] == "confirmed"

    persisted = list_tasks(db_file)
    assert len(persisted) == 2
    assert {t.id for t in persisted} == {1, 2}
    assert all(t.assigned_to == "Ravi" for t in persisted)

    # Incoming session WITHOUT display_name rejects ambiguous "me" until employee name is given
    ses_anon = create_session(db_file, SessionCreate(mode="incoming"))
    ctx_anon = SessionToolContext(session=ses_anon, settings=settings)
    anon_err, _ = dispatch_tool_call("update_task", {"task_id": 1, "assigned_to": "me"}, ctx_anon)
    assert anon_err["error"]["code"] == "validation_error"


def test_conversational_permission_flow_across_all_write_tools(tmp_path: Path) -> None:
    """All four write flows stage first, acknowledge issues, and ask permission without claiming saved."""
    db_file = tmp_path / "perm_flow.db"
    init_db(db_file)
    settings = _make_settings(db_file)

    ses_out = create_session(db_file, SessionCreate(mode="outgoing", display_name="Neha"))
    instruction = build_session_instruction(ses_out, settings)
    assert "Shall I create these tasks?" in instruction
    assert "Shall I save this handover?" in instruction
    assert "never claim anything is saved" in instruction.lower() or "never say a task" in instruction.lower()

    ctx_out = SessionToolContext(session=ses_out, settings=settings)
    create_res, _ = dispatch_tool_call(
        "create_tasks",
        {
            "tasks": [
                {
                    "title": "Projector lamp fault",
                    "description": "Projector fails to power on before class.",
                    "location": "Lab 1",
                    "asset_identifier": "Projector 1",
                    "priority": "High",
                }
            ]
        },
        ctx_out,
    )
    msg_create = create_res["output"]["message"].lower()
    assert "not saved yet" in msg_create
    assert "acknowledge" in msg_create
    assert "permission" in msg_create or "shall i" in msg_create
    assert "displayed to the user" not in msg_create

    ctx_out.mark_user_activity("Yes")
    confirm_pending_action(
        db_file, create_res["output"]["proposal_id"], session_id=ses_out.id
    )

    ho_res, _ = dispatch_tool_call("generate_handover", {}, ctx_out)
    msg_ho = ho_res["output"]["message"].lower()
    assert "not saved yet" in msg_ho
    assert "acknowledge" in msg_ho
    assert "shall i" in msg_ho
    assert "displayed to the user" not in msg_ho
    ctx_out.mark_user_activity("Yes")
    confirm_pending_action(
        db_file, ho_res["output"]["proposal_id"], session_id=ses_out.id
    )

    ses_in = create_session(db_file, SessionCreate(mode="incoming", display_name="Ravi"))
    ctx_in = SessionToolContext(session=ses_in, settings=settings)

    assign_res, _ = dispatch_tool_call(
        "update_task", {"task_ids": [1], "assigned_to": "me"}, ctx_in
    )
    msg_assign = assign_res["output"]["message"].lower()
    assert "not saved yet" in msg_assign
    assert "acknowledge" in msg_assign
    assert "shall i" in msg_assign
    ctx_in.mark_user_activity("Yes")
    confirm_pending_action(
        db_file, assign_res["output"]["proposal_id"], session_id=ses_in.id
    )

    resolve_res, _ = dispatch_tool_call(
        "update_task", {"task_id": 1, "status": "Resolved"}, ctx_in
    )
    msg_resolve = resolve_res["output"]["message"].lower()
    assert "not saved yet" in msg_resolve
    assert "acknowledge" in msg_resolve
    assert "shall i" in msg_resolve
    assert list_tasks(db_file)[0].status == TaskStatus.OPEN


def test_spoken_language_preservation_and_english_yes_transcript(tmp_path: Path) -> None:
    """English turns preserve English 'Yes.' transcript while genuine Hindi/Hinglish stays intact."""
    assert detect_spoken_language_hint("Lab 2 system 12 is not booting.") == "en"
    assert detect_spoken_language_hint("Lab 2 mein system 12 kaam nahi kar raha") == "hinglish"
    assert detect_spoken_language_hint("लैब 2 में सिस्टम 12 खराब है।") == "hi"

    # English context converts stray phonetic Devanagari "यस।" back to "Yes."
    assert normalize_input_transcript_for_session("यस।", "en") == "Yes."
    assert normalize_input_transcript_for_session("येस", "en") == "Yes"
    # Genuine Hindi words remain untouched in both English and Hindi contexts
    assert normalize_input_transcript_for_session("हाँ।", "en") == "हाँ।"
    assert normalize_input_transcript_for_session("जी हाँ।", "hi") == "जी हाँ।"
    assert normalize_input_transcript_for_session("यस।", "hi") == "यस।"

    # Mid-conversation switch updates active_language dynamically
    db_file = tmp_path / "lang_ctx.db"
    init_db(db_file)
    ses = create_session(db_file, SessionCreate(mode="outgoing"))
    ctx = SessionToolContext(session=ses, settings=_make_settings(db_file))
    ctx.mark_user_activity("Please speak in English.")
    assert ctx.active_language == "en"
    ctx.mark_user_activity("लैब 2 में प्रिंटर बंद है।")
    assert ctx.active_language == "hi"
