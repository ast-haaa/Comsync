"""Phase 2 tests for session endpoints, system prompt, and voice WebSocket bridge."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.agent.voice import (
    _append_transcription_chunk,
    build_live_connect_config,
    build_session_instruction,
    classify_provider_error,
    load_system_prompt,
)
from app.config import Settings, get_settings
from app.database import init_db
from app.main import app
from app.schemas import SessionCreate
from app.services import create_session, get_session


class FakeLiveSession:
    """Deterministic async mock of google.genai.live.AsyncSession."""

    def __init__(self, turns: list[list[SimpleNamespace]]) -> None:
        self.turns = list(turns)
        self.realtime_calls: list[dict] = []
        self.client_content_calls: list[dict] = []
        self._turn_index = 0
        self.got_audio_event = asyncio.Event()

    async def send_realtime_input(self, **kwargs) -> None:
        self.realtime_calls.append(kwargs)
        if kwargs.get("audio") is not None:
            self.got_audio_event.set()

    async def send_client_content(self, **kwargs) -> None:
        self.client_content_calls.append(kwargs)

    async def receive(self):
        if self._turn_index >= len(self.turns):
            await asyncio.sleep(0.05)
            return
        turn_messages = self.turns[self._turn_index]
        self._turn_index += 1
        for msg in turn_messages:
            await asyncio.sleep(0.01)
            yield msg


def test_session_lifecycle_endpoints(tmp_path: Path, monkeypatch) -> None:
    """Verify POST /api/sessions and /end persist and update SQLite records."""
    db_file = tmp_path / "sessions.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    get_settings.cache_clear()

    try:
        with TestClient(app) as client:
            created = client.post(
                "/api/sessions",
                json={"mode": "outgoing", "display_name": "  Asha  "},
            )
            assert created.status_code == 201
            session = created.json()
            assert session["id"].startswith("ses_")
            assert session["display_name"] == "Asha"
            assert session["mode"] == "outgoing"
            assert session["ended_at"] is None

            ended = client.post(f"/api/sessions/{session['id']}/end")
            assert ended.status_code == 200
            assert ended.json()["ended_at"] is not None

            missing = client.post("/api/sessions/ses_missing/end")
            assert missing.status_code == 404
    finally:
        get_settings.cache_clear()


def test_system_prompt_and_live_config(tmp_path: Path) -> None:
    """Verify system_prompt.txt loads and session context never leaks credentials."""
    db_file = tmp_path / "prompt.db"
    init_db(db_file)
    session = create_session(
        db_file,
        SessionCreate(mode="incoming", display_name="Ravi"),
    )
    settings = Settings(
        gemini_api_key="super-secret-do-not-expose",
        database_url=f"sqlite:///{db_file.as_posix()}",
    )

    base_prompt = load_system_prompt()
    assert "Relay" in base_prompt
    assert "English, Hindi, and natural Hinglish" in base_prompt

    instruction = build_session_instruction(session, settings, tools_enabled=False)
    assert "Shift Mode: incoming" in instruction
    assert "Employee Name: Ravi" in instruction
    assert "super-secret-do-not-expose" not in instruction

    config = build_live_connect_config(settings, instruction)
    assert config.input_audio_transcription is not None
    assert config.output_audio_transcription is not None


def test_live_config_preserves_language_hints_and_transcript_accumulation(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "language.db"
    init_db(db_file)
    session = create_session(
        db_file,
        SessionCreate(mode="outgoing", display_name="English Speaker"),
    )
    settings = Settings(
        gemini_api_key="test-key",
        database_url=f"sqlite:///{db_file.as_posix()}",
    )

    config = build_live_connect_config(
        settings,
        build_session_instruction(session, settings, tools_enabled=True),
    )

    language_codes = config.input_audio_transcription.language_codes
    assert "en-US" in language_codes
    assert "hi-IN" in language_codes
    assert _append_transcription_chunk("", "Hello") == "Hello"
    assert _append_transcription_chunk("Hello", "Hello there") == "Hello there"


def test_voice_status_and_error_classification(tmp_path: Path, monkeypatch) -> None:
    """Verify /api/voice/status and safe classification of provider failures."""
    db_file = tmp_path / "status.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    get_settings.cache_clear()

    try:
        with TestClient(app) as client:
            resp = client.get("/api/voice/status")
            assert resp.status_code == 200
            assert resp.json()["configured"] is False

            verified = client.get("/api/voice/status?verify=true")
            assert verified.status_code == 200
            assert verified.json()["verified"] is False
    finally:
        get_settings.cache_clear()

    code_key, _ = classify_provider_error(RuntimeError("401 API_KEY_INVALID"))
    assert code_key == "invalid_api_key"
    code_quota, _ = classify_provider_error(RuntimeError("429 RESOURCE_EXHAUSTED quota"))
    assert code_quota == "quota_exceeded"
    code_model, _ = classify_provider_error(RuntimeError("404 model not found"))
    assert code_model == "unsupported_model"


def test_voice_websocket_rejects_missing_session_and_missing_key(
    tmp_path: Path, monkeypatch
) -> None:
    """Verify WebSocket refuses unknown sessions and missing API keys cleanly."""
    db_file = tmp_path / "ws_guards.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    get_settings.cache_clear()

    try:
        with TestClient(app) as client:
            with client.websocket_connect("/ws/voice/ses_does_not_exist") as ws:
                msg = ws.receive_json()
                assert msg["type"] == "error"
                assert msg["code"] == "session_not_found"

            created = client.post("/api/sessions", json={"mode": "outgoing"}).json()
            with client.websocket_connect(f"/ws/voice/{created['id']}") as ws:
                msg = ws.receive_json()
                assert msg["type"] == "error"
                assert msg["code"] == "missing_api_key"
    finally:
        get_settings.cache_clear()


def test_voice_websocket_bidirectional_audio_and_barge_in(
    tmp_path: Path, monkeypatch
) -> None:
    """Verify PCM audio uplink, multi-turn audio/transcript downlink, and interruption handling."""
    db_file = tmp_path / "ws_live.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("GEMINI_API_KEY", "test-mock-key")
    get_settings.cache_clear()

    pcm_out = b"\x01\x00\x02\x00\x03\x00\x04\x00"
    fake_turns = [
        [
            SimpleNamespace(
                server_content=SimpleNamespace(
                    interim_input_transcription=None,
                    input_transcription=SimpleNamespace(
                        text="Lab 2 mein system 12 band hai.",
                        finished=True,
                    ),
                    output_transcription=SimpleNamespace(
                        text="System 12 mein kya problem aa rahi hai?",
                        finished=True,
                    ),
                    interrupted=False,
                    model_turn=SimpleNamespace(
                        parts=[
                            SimpleNamespace(
                                inline_data=SimpleNamespace(
                                    mime_type="audio/pcm;rate=24000",
                                    data=pcm_out,
                                )
                            )
                        ]
                    ),
                    turn_complete=True,
                ),
                go_away=None,
            )
        ],
        [
            SimpleNamespace(
                server_content=SimpleNamespace(
                    interim_input_transcription=None,
                    input_transcription=None,
                    output_transcription=None,
                    interrupted=True,
                    model_turn=None,
                    turn_complete=False,
                ),
                go_away=None,
            )
        ],
    ]
    fake_session = FakeLiveSession(fake_turns)

    @asynccontextmanager
    async def mock_connector(_settings, _config):
        yield fake_session

    app.state.live_connector = mock_connector
    try:
        with TestClient(app) as client:
            created = client.post(
                "/api/sessions",
                json={"mode": "outgoing", "display_name": "Karan"},
            ).json()
            session_id = created["id"]

            with client.websocket_connect(f"/ws/voice/{session_id}") as ws:
                status_msg = ws.receive_json()
                assert status_msg["type"] == "status"
                assert status_msg["state"] == "listening"

                # Send simulated 16kHz PCM audio and text fallback
                pcm_in = b"\x10\x00" * 160
                ws.send_bytes(pcm_in)
                ws.send_json({"type": "audio_stream_end"})
                ws.send_json({"type": "text_input", "text": "Cal 9 baje practical hai"})

                received_events: list[dict] = []
                received_audio: list[bytes] = []

                for _ in range(12):
                    packet = ws.receive()
                    if packet.get("bytes") is not None:
                        received_audio.append(packet["bytes"])
                    elif packet.get("text") is not None:
                        import json

                        evt = json.loads(packet["text"])
                        received_events.append(evt)
                        if evt.get("type") == "interrupted":
                            break

                ws.send_json({"type": "end_session"})

        assert pcm_out in received_audio
        assert any(
            e.get("type") == "transcript"
            and e.get("speaker") == "user"
            and "Lab 2" in e.get("text", "")
            for e in received_events
        )
        assert any(
            e.get("type") == "transcript"
            and e.get("speaker") == "assistant"
            and "System 12" in e.get("text", "")
            for e in received_events
        )
        assert any(e.get("type") == "interrupted" for e in received_events)

        assert any(
            call.get("audio") is not None and call["audio"].data == pcm_in
            for call in fake_session.realtime_calls
        )
        assert any(
            call.get("audio_stream_end") is True for call in fake_session.realtime_calls
        )
        assert len(fake_session.client_content_calls) == 1

        ended_record = get_session(db_file, session_id)
        assert ended_record is not None
        assert ended_record.ended_at is not None
    finally:
        app.state.live_connector = None
        get_settings.cache_clear()
