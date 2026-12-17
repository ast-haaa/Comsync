"""Gemini Live API WebSocket bridge, tool dispatch, and active session registry."""

from array import array
import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
import json
import logging
import math
from pathlib import Path
import time
from typing import Any, AsyncIterator, Callable
from zoneinfo import ZoneInfo

from fastapi import WebSocket, WebSocketDisconnect
from google import genai
from google.genai import types

from app.agent.tools import (
    SessionToolContext,
    dispatch_tool_call,
    get_gemini_tool_declarations,
    match_confirmation_intent,
)
from app.config import Settings
from app.models import ProposalStatus, SessionMode
from app.schemas import ProposalDecisionResponse, SessionResponse
from app.services import (
    cancel_pending_action,
    confirm_pending_action,
    end_session,
    get_latest_pending_action_for_session,
    get_session,
)

logger = logging.getLogger("shiftrelay.voice")

SYSTEM_PROMPT_PATH = Path(__file__).resolve().with_name("system_prompt.txt")
INPUT_AUDIO_MIME = "audio/pcm;rate=16000"
SPEECH_RMS_THRESHOLD = 300.0
SPEECH_BARGE_IN_RMS_THRESHOLD = 1600.0
SPEECH_CHUNKS_FOR_TURN = 2


@dataclass
class ActiveVoiceConnection:
    """In-memory handle for synchronizing UI actions with an active voice session."""

    websocket: WebSocket
    live_session: Any
    tool_ctx: SessionToolContext
    tool_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


ACTIVE_VOICE_SESSIONS: dict[str, ActiveVoiceConnection] = {}


def load_system_prompt(path: Path = SYSTEM_PROMPT_PATH) -> str:
    """Read the version-controlled system prompt for Relay."""
    return path.read_text(encoding="utf-8").strip()


def build_session_instruction(
    session: SessionResponse,
    settings: Settings,
    *,
    tools_enabled: bool = True,
) -> str:
    """Combine Relay's core prompt with runtime shift context and tool rules."""
    base_prompt = load_system_prompt()
    tz = ZoneInfo(settings.app_timezone)
    local_now = datetime.now(tz)
    local_now_str = local_now.strftime("%Y-%m-%d %H:%M %Z")
    iso_offset = local_now.strftime("%z")
    iso_offset_formatted = (
        f"{iso_offset[:3]}:{iso_offset[3:]}" if len(iso_offset) == 5 else "+05:30"
    )
    employee_label = session.display_name or "Not provided"

    if session.mode == SessionMode.OUTGOING:
        mode_guidance = (
            "The employee is in an OUTGOING shift handover. Help them capture "
            "completed work, pending issues, affected locations/assets, actions taken, and deadlines."
        )
    else:
        mode_guidance = (
            "The employee is in an INCOMING shift handover. Immediately inspect stored tasks "
            "and the last handover via tools when asked what needs attention, and help update task status."
        )

    lines = [
        base_prompt,
        "",
        "Runtime Session Context:",
        f"- Session ID: {session.id}",
        f"- Shift Mode: {session.mode.value}",
        f"- Employee Name: {employee_label}",
        f"- Current Local Date/Time: {local_now_str} (ISO offset: {iso_offset_formatted}, TZ: {settings.app_timezone})",
        f"- Mode Focus: {mode_guidance}",
    ]

    if tools_enabled:
        lines.extend(
            [
                "Execution Rules:",
                "- Speak only in short plain conversational sentences matching the user's language (English, Hindi, or Hinglish), with no markdown or lists.",
                "- Fill title, description, priority, and priority_reason directly from what the user already stated; only ask for missing location, asset, problem, or ambiguous time.",
                f"- Resolve relative deadlines using {local_now.strftime('%Y-%m-%d')} and offset {iso_offset_formatted}; clarify ambiguous times before proposing.",
                "- Always query list_tasks or get_last_handover for task or handover questions.",
                "- Stage proposals via create_tasks, update_task, or generate_handover BEFORE asking for confirmation; ask once.",
                "- When confirmed ('Yes', 'Confirm', 'Haan', 'Haan, confirm hai', 'Kar do', 'Bana do'), call confirm_pending_action once or report the exact committed IDs.",
                "- When user corrects details before confirmation, call the proposal tool again with updated values.",
                "- Never invent task or handover IDs.",
            ]
        )
    else:
        lines.append(
            "- Important Runtime Boundary: Persistent database tools are disabled in this session."
        )

    return "\n".join(lines)


def build_live_connect_config(
    settings: Settings,
    instruction: str,
    *,
    tools: list[types.Tool] | None = None,
) -> types.LiveConnectConfig:
    """Construct verified LiveConnectConfig for low-latency Gemini Live audio and tools."""
    resolved_tools = get_gemini_tool_declarations() if tools is None else tools
    return types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        system_instruction=instruction,
        tools=resolved_tools,
        thinking_config=types.ThinkingConfig(thinking_budget=0),
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                    voice_name=settings.gemini_voice_name
                )
            )
        ),
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        realtime_input_config=types.RealtimeInputConfig(
            activity_handling=types.ActivityHandling.START_OF_ACTIVITY_INTERRUPTS,
            automatic_activity_detection=types.AutomaticActivityDetection(
                start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_HIGH,
                end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_HIGH,
                prefix_padding_ms=160,
                silence_duration_ms=450,
            ),
        ),
    )


def classify_provider_error(exc: Exception) -> tuple[str, str]:
    """Map provider/SDK exceptions into safe, actionable user-facing errors."""
    raw = str(exc)
    lowered = raw.lower()

    if any(
        token in lowered
        for token in (
            "api_key_invalid",
            "api key not valid",
            "401",
            "permission_denied",
            "403",
            "unauthorized",
        )
    ):
        return (
            "invalid_api_key",
            "Voice provider authentication failed. Check GEMINI_API_KEY in .env and restart the backend.",
        )
    if any(token in lowered for token in ("quota", "resource_exhausted", "429", "rate limit")):
        return (
            "quota_exceeded",
            "Gemini API quota or rate limit exceeded. Wait briefly or check your Google AI Studio quota.",
        )
    if any(token in lowered for token in ("not found", "unsupported", "404", "invalid model", "bidi")):
        return (
            "unsupported_model",
            "Configured GEMINI_LIVE_MODEL is unavailable or does not support Live bidirectional audio on this key.",
        )
    return (
        "provider_connection_error",
        "Unable to maintain connection with the Gemini Live voice service.",
    )


def verify_live_models(settings: Settings) -> dict[str, Any]:
    """Inspect models accessible by the configured GEMINI_API_KEY for Live support."""
    if not settings.voice_provider_configured:
        return {
            "configured": False,
            "verified": False,
            "configured_model": settings.gemini_live_model,
            "available_live_models": [],
            "error": "GEMINI_API_KEY is not set.",
        }

    try:
        client = genai.Client(
            api_key=settings.gemini_api_key,
            http_options={"api_version": settings.gemini_api_version},
        )
        live_models: list[str] = []
        configured_supported = False
        target = settings.gemini_live_model.removeprefix("models/")

        for model in client.models.list():
            name = (getattr(model, "name", "") or "").removeprefix("models/")
            actions = getattr(model, "supported_actions", None) or []
            supports_bidi = any("bidi" in str(action).lower() for action in actions)
            if supports_bidi or "native-audio" in name or "live" in name:
                live_models.append(name)
            if name == target:
                configured_supported = True

        return {
            "configured": True,
            "verified": True,
            "configured_model": settings.gemini_live_model,
            "configured_model_found": configured_supported,
            "available_live_models": sorted(set(live_models)),
            "error": None,
        }
    except Exception as exc:
        code, message = classify_provider_error(exc)
        logger.warning("Live model verification failed (%s): %s", code, exc)
        return {
            "configured": True,
            "verified": False,
            "configured_model": settings.gemini_live_model,
            "configured_model_found": False,
            "available_live_models": [],
            "error": f"{code}: {message}",
        }


def _pcm16_rms(pcm_bytes: bytes) -> float:
    """Compute RMS energy for 16-bit little-endian PCM bytes."""
    even_len = len(pcm_bytes) - (len(pcm_bytes) % 2)
    if even_len <= 0:
        return 0.0
    samples = array("h")
    samples.frombytes(pcm_bytes[:even_len])
    if not samples:
        return 0.0
    sum_sq = sum(sample * sample for sample in samples)
    return math.sqrt(sum_sq / len(samples))


@asynccontextmanager
async def default_live_connector(
    settings: Settings,
    config: types.LiveConnectConfig,
) -> AsyncIterator[Any]:
    """Open an authenticated Gemini Live bidirectional session."""
    client = genai.Client(
        api_key=settings.gemini_api_key,
        http_options={"api_version": settings.gemini_api_version},
    )
    async with client.aio.live.connect(
        model=settings.gemini_live_model,
        config=config,
    ) as session:
        yield session


async def _send_json(websocket: WebSocket, payload: dict[str, Any]) -> None:
    """Safely send a JSON event to the connected browser client."""
    await websocket.send_text(json.dumps(payload))


async def _execute_confirmation_from_utterance(
    websocket: WebSocket,
    live_session: Any,
    tool_ctx: SessionToolContext,
    tool_lock: asyncio.Lock,
    utterance: str,
    *,
    from_speech: bool,
) -> bool:
    """Deterministically execute or cancel a pending proposal on matching user confirmation."""
    intent = match_confirmation_intent(utterance)
    if intent == "none":
        return False

    async with tool_lock:
        db_path = tool_ctx.settings.sqlite_path
        pending = await asyncio.to_thread(
            get_latest_pending_action_for_session, db_path, tool_ctx.session.id
        )
        if pending is None or not tool_ctx.can_spoken_confirm(pending.proposal_id):
            return False

        await _send_json(
            websocket,
            {"type": "proposal_executing", "proposal_id": pending.proposal_id},
        )
        await _send_json(websocket, {"type": "status", "state": "processing"})

        try:
            if intent == "cancel":
                decision = await asyncio.to_thread(
                    cancel_pending_action,
                    db_path,
                    pending.proposal_id,
                    session_id=tool_ctx.session.id,
                )
            else:
                decision = await asyncio.to_thread(
                    confirm_pending_action,
                    db_path,
                    pending.proposal_id,
                    session_id=tool_ctx.session.id,
                )
        except Exception as exc:
            logger.exception("Voice confirmation execution failed for %s", pending.proposal_id)
            await _send_json(
                websocket,
                {
                    "type": "proposal_failed",
                    "proposal_id": pending.proposal_id,
                    "message": "Database write failed while committing proposal.",
                },
            )
            await _send_json(
                websocket,
                {
                    "type": "error",
                    "code": "database_failure",
                    "message": f"Failed to execute proposal {pending.proposal_id}: {exc}",
                },
            )
            return True

        await _send_json(
            websocket,
            {"type": "proposal_resolved", "decision": decision.model_dump(mode="json")},
        )
        if decision.confirmation_status == ProposalStatus.CONFIRMED:
            tool_ctx.record_confirmed(pending.proposal_id)
            await _send_json(websocket, {"type": "status", "state": "action_completed"})
        else:
            await _send_json(websocket, {"type": "status", "state": "listening"})

        try:
            status_word = (
                "confirmed and committed"
                if decision.confirmation_status == ProposalStatus.CONFIRMED
                else "cancelled"
            )
            note = (
                f"[Backend Confirmation Executed] User confirmed via speech ('{utterance}'). "
                f"Proposal {decision.proposal_id} is now {status_word}: {decision.message}."
            )
            if decision.result:
                note += f" Committed database result: {json.dumps(decision.result)}"
            note += " Report the exact committed outcome concisely and do not ask for confirmation again."
            if from_speech:
                tool_ctx.pending_speech_confirm_notes[pending.proposal_id] = note
            else:
                await live_session.send_client_content(
                    turns=types.Content(role="user", parts=[types.Part(text=note)]),
                    turn_complete=True,
                )
        except Exception:
            logger.debug("Unable to send backend confirmation update to Gemini Live.")

        return True


async def notify_ui_proposal_decision(decision: ProposalDecisionResponse) -> None:
    """Broadcast REST-driven proposal confirmation/cancellation to an active voice session."""
    active = ACTIVE_VOICE_SESSIONS.get(decision.session_id)
    if active is None:
        return

    try:
        await _send_json(
            active.websocket,
            {"type": "proposal_resolved", "decision": decision.model_dump(mode="json")},
        )
        if decision.confirmation_status == ProposalStatus.CONFIRMED:
            await _send_json(active.websocket, {"type": "status", "state": "action_completed"})
    except Exception:
        logger.debug("WebSocket unavailable while broadcasting UI proposal decision.")

    try:
        status_word = (
            "confirmed and committed"
            if decision.confirmation_status == ProposalStatus.CONFIRMED
            else "cancelled"
        )
        note = (
            f"[UI Event] User {status_word} proposal {decision.proposal_id} "
            f"({decision.action_type.value}) via the interface. {decision.message}"
        )
        if decision.result:
            note += f" Actual committed data: {json.dumps(decision.result)}"
        await active.live_session.send_client_content(
            turns=types.Content(role="user", parts=[types.Part(text=note)]),
            turn_complete=True,
        )
    except Exception:
        logger.debug("Unable to notify live Gemini session about UI proposal decision.")


async def _forward_client_messages(
    websocket: WebSocket,
    live_session: Any,
    tool_ctx: SessionToolContext,
    tool_lock: asyncio.Lock,
    stop_event: asyncio.Event,
) -> None:
    """Forward browser microphone PCM chunks and control events to Gemini Live."""
    speech_burst_chunks = 0
    speech_turn_counted = False

    try:
        while not stop_event.is_set():
            message = await websocket.receive()
            msg_type = message.get("type")
            if msg_type == "websocket.disconnect":
                stop_event.set()
                break

            audio_bytes = message.get("bytes")
            if audio_bytes:
                threshold = (
                    SPEECH_BARGE_IN_RMS_THRESHOLD
                    if tool_ctx.assistant_speaking
                    else SPEECH_RMS_THRESHOLD
                )
                if _pcm16_rms(audio_bytes) >= threshold:
                    speech_burst_chunks += 1
                    if not speech_turn_counted and speech_burst_chunks >= SPEECH_CHUNKS_FOR_TURN:
                        tool_ctx.mark_user_activity()
                        speech_turn_counted = True
                else:
                    speech_burst_chunks = 0
                    speech_turn_counted = False

                await live_session.send_realtime_input(
                    audio=types.Blob(data=audio_bytes, mime_type=INPUT_AUDIO_MIME)
                )
                continue

            raw_text = message.get("text")
            if not raw_text:
                continue

            try:
                event = json.loads(raw_text)
            except json.JSONDecodeError:
                await _send_json(
                    websocket,
                    {
                        "type": "error",
                        "code": "invalid_event",
                        "message": "Invalid JSON control payload.",
                    },
                )
                continue

            event_type = event.get("type")
            if event_type == "text_input":
                text = str(event.get("text") or "").strip()
                if not text:
                    continue
                tool_ctx.mark_user_activity(text)
                await _send_json(
                    websocket,
                    {
                        "type": "transcript",
                        "speaker": "user",
                        "text": text,
                        "is_final": True,
                    },
                )
                handled = await _execute_confirmation_from_utterance(
                    websocket,
                    live_session,
                    tool_ctx,
                    tool_lock,
                    text,
                    from_speech=False,
                )
                if handled:
                    continue
                await _send_json(websocket, {"type": "status", "state": "processing"})
                await live_session.send_client_content(
                    turns=types.Content(role="user", parts=[types.Part(text=text)]),
                    turn_complete=True,
                )
            elif event_type == "audio_stream_end":
                speech_burst_chunks = 0
                speech_turn_counted = False
                await live_session.send_realtime_input(audio_stream_end=True)
            elif event_type == "end_session":
                stop_event.set()
                break
    except WebSocketDisconnect:
        stop_event.set()


def _append_transcription_chunk(current: str, incoming: str) -> str:
    """Safely accumulate either delta or cumulative transcription fragments."""
    if not incoming:
        return current
    if current and incoming.startswith(current):
        return incoming
    return f"{current}{incoming}"


async def _forward_provider_messages(
    websocket: WebSocket,
    live_session: Any,
    tool_ctx: SessionToolContext,
    tool_lock: asyncio.Lock,
    stop_event: asyncio.Event,
) -> None:
    """Stream Gemini Live audio, transcripts, and tool calls back to the browser."""
    is_speaking = False
    tx_turn_marked = False
    user_utterance_buf = ""

    while not stop_event.is_set():
        received_any = False
        async for message in live_session.receive():
            received_any = True
            if stop_event.is_set():
                break

            tool_call = getattr(message, "tool_call", None)
            if tool_call and getattr(tool_call, "function_calls", None):
                t_tool_start = time.perf_counter()
                function_responses: list[types.FunctionResponse] = []
                for func_call in tool_call.function_calls:
                    fn_name = str(getattr(func_call, "name", "") or "")
                    fn_args = dict(getattr(func_call, "args", None) or {})
                    call_id = getattr(func_call, "id", None)

                    await _send_json(
                        websocket,
                        {"type": "status", "state": "processing"},
                    )
                    async with tool_lock:
                        response_payload, ws_events = await asyncio.to_thread(
                            dispatch_tool_call, fn_name, fn_args, tool_ctx
                        )
                    for evt in ws_events:
                        await _send_json(websocket, evt)

                    logger.info(
                        "Executed tool %s (session_id=%s) in %.1fms",
                        fn_name,
                        tool_ctx.session.id,
                        (time.perf_counter() - t_tool_start) * 1000,
                    )

                    function_responses.append(
                        types.FunctionResponse(
                            id=call_id,
                            name=fn_name,
                            response=response_payload,
                        )
                    )

                await live_session.send_tool_response(
                    function_responses=function_responses
                )
                tx_turn_marked = False
                user_utterance_buf = ""
                continue

            cancellation = getattr(message, "tool_call_cancellation", None)
            if cancellation and getattr(cancellation, "ids", None):
                logger.info("Gemini cancelled tool calls: %s", cancellation.ids)

            server_content = getattr(message, "server_content", None)
            if server_content is not None:
                interim = getattr(server_content, "interim_input_transcription", None)
                if interim and getattr(interim, "text", None):
                    user_utterance_buf = _append_transcription_chunk(
                        user_utterance_buf, interim.text
                    )
                    if not tx_turn_marked:
                        tool_ctx.mark_user_activity(user_utterance_buf)
                        tx_turn_marked = True
                    else:
                        tool_ctx.last_user_text = user_utterance_buf.strip().lower()
                    await _send_json(
                        websocket,
                        {
                            "type": "transcript",
                            "speaker": "user",
                            "text": interim.text,
                            "is_final": False,
                        },
                    )

                input_tx = getattr(server_content, "input_transcription", None)
                if input_tx and getattr(input_tx, "text", None):
                    user_utterance_buf = _append_transcription_chunk(
                        user_utterance_buf, input_tx.text
                    )
                    if not tx_turn_marked:
                        tool_ctx.mark_user_activity(user_utterance_buf)
                        tx_turn_marked = True
                    else:
                        tool_ctx.last_user_text = user_utterance_buf.strip().lower()
                    finished = bool(getattr(input_tx, "finished", False))
                    await _send_json(
                        websocket,
                        {
                            "type": "transcript",
                            "speaker": "user",
                            "text": input_tx.text,
                            "is_final": finished,
                        },
                    )
                    if finished:
                        utterance_to_check = user_utterance_buf
                        user_utterance_buf = ""
                        tx_turn_marked = False
                        await _execute_confirmation_from_utterance(
                            websocket,
                            live_session,
                            tool_ctx,
                            tool_lock,
                            utterance_to_check,
                            from_speech=True,
                        )

                output_tx = getattr(server_content, "output_transcription", None)
                if output_tx and getattr(output_tx, "text", None):
                    await _send_json(
                        websocket,
                        {
                            "type": "transcript",
                            "speaker": "assistant",
                            "text": output_tx.text,
                            "is_final": bool(getattr(output_tx, "finished", False)),
                        },
                    )

                if getattr(server_content, "interrupted", False):
                    is_speaking = False
                    tool_ctx.assistant_speaking = False
                    tx_turn_marked = False
                    user_utterance_buf = ""
                    await _send_json(websocket, {"type": "interrupted"})
                    pending_after_interrupt = await asyncio.to_thread(
                        get_latest_pending_action_for_session,
                        tool_ctx.settings.sqlite_path,
                        tool_ctx.session.id,
                    )
                    await _send_json(
                        websocket,
                        {
                            "type": "status",
                            "state": (
                                "awaiting_confirmation"
                                if pending_after_interrupt is not None
                                else "listening"
                            ),
                        },
                    )
                    continue

                model_turn = getattr(server_content, "model_turn", None)
                if model_turn and getattr(model_turn, "parts", None):
                    for part in model_turn.parts:
                        inline_data = getattr(part, "inline_data", None)
                        mime_type = (getattr(inline_data, "mime_type", "") or "").lower()
                        audio_data = getattr(inline_data, "data", None)
                        if inline_data and audio_data and "audio/pcm" in mime_type:
                            if not is_speaking:
                                is_speaking = True
                                tool_ctx.assistant_speaking = True
                                await _send_json(
                                    websocket, {"type": "status", "state": "speaking"}
                                )
                            await websocket.send_bytes(bytes(audio_data))

                if getattr(server_content, "turn_complete", False):
                    is_speaking = False
                    tool_ctx.assistant_speaking = False
                    tx_turn_marked = False
                    pending_utterance = user_utterance_buf
                    user_utterance_buf = ""
                    if pending_utterance.strip():
                        await _execute_confirmation_from_utterance(
                            websocket,
                            live_session,
                            tool_ctx,
                            tool_lock,
                            pending_utterance,
                            from_speech=True,
                        )
                    pending_after_turn = await asyncio.to_thread(
                        get_latest_pending_action_for_session,
                        tool_ctx.settings.sqlite_path,
                        tool_ctx.session.id,
                    )
                    await _send_json(websocket, {"type": "turn_complete"})
                    await _send_json(
                        websocket,
                        {
                            "type": "status",
                            "state": (
                                "awaiting_confirmation"
                                if pending_after_turn is not None
                                else "listening"
                            ),
                        },
                    )
                    if tool_ctx.pending_speech_confirm_notes:
                        notes = list(tool_ctx.pending_speech_confirm_notes.values())
                        tool_ctx.pending_speech_confirm_notes.clear()
                        try:
                            await live_session.send_client_content(
                                turns=types.Content(
                                    role="user",
                                    parts=[types.Part(text="\n".join(notes))],
                                ),
                                turn_complete=True,
                            )
                        except Exception:
                            logger.debug(
                                "Unable to send deferred speech confirmation note to Gemini Live."
                            )

            if getattr(message, "go_away", None) is not None:
                await _send_json(
                    websocket,
                    {
                        "type": "warning",
                        "message": "Voice session approaching provider timeout.",
                    },
                )

        if not received_any:
            break


LiveConnector = Callable[[Settings, types.LiveConnectConfig], Any]


async def handle_voice_websocket(
    websocket: WebSocket,
    session_id: str,
    settings: Settings,
    *,
    live_connector: LiveConnector | None = None,
) -> None:
    """Manage a full-duplex browser <-> Gemini Live voice session with tools."""
    await websocket.accept()

    session = await asyncio.to_thread(get_session, settings.sqlite_path, session_id)
    if session is None:
        await _send_json(
            websocket,
            {
                "type": "error",
                "code": "session_not_found",
                "message": "Voice session does not exist.",
            },
        )
        await websocket.close(code=4404)
        return

    if session.ended_at is not None:
        await _send_json(
            websocket,
            {
                "type": "error",
                "code": "session_ended",
                "message": "This voice session has already ended. Start a new session.",
            },
        )
        await websocket.close(code=4400)
        return

    if not settings.voice_provider_configured:
        await _send_json(
            websocket,
            {
                "type": "error",
                "code": "missing_api_key",
                "message": "GEMINI_API_KEY is not configured on the backend. Add it to .env and restart.",
            },
        )
        await websocket.close(code=4401)
        return

    instruction = build_session_instruction(session, settings, tools_enabled=True)
    config = build_live_connect_config(settings, instruction)
    connector = live_connector or default_live_connector
    tool_ctx = SessionToolContext(session=session, settings=settings)
    tool_lock = asyncio.Lock()
    stop_event = asyncio.Event()

    try:
        async with connector(settings, config) as live_session:
            ACTIVE_VOICE_SESSIONS[session.id] = ActiveVoiceConnection(
                websocket=websocket,
                live_session=live_session,
                tool_ctx=tool_ctx,
                tool_lock=tool_lock,
            )

            await _send_json(
                websocket,
                {
                    "type": "status",
                    "state": "listening",
                    "session_id": session.id,
                    "mode": session.mode.value,
                    "model": settings.gemini_live_model,
                },
            )

            client_task = asyncio.create_task(
                _forward_client_messages(
                    websocket, live_session, tool_ctx, tool_lock, stop_event
                )
            )
            provider_task = asyncio.create_task(
                _forward_provider_messages(
                    websocket, live_session, tool_ctx, tool_lock, stop_event
                )
            )

            done, pending = await asyncio.wait(
                {client_task, provider_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            stop_event.set()
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

            for task in done:
                if task.cancelled():
                    continue
                exc = task.exception()
                if exc is not None and not isinstance(exc, WebSocketDisconnect):
                    raise exc

    except WebSocketDisconnect:
        logger.info("Voice client disconnected cleanly (session_id=%s)", session_id)
    except Exception as exc:
        code, safe_message = classify_provider_error(exc)
        logger.exception("Voice session error (session_id=%s, code=%s)", session_id, code)
        try:
            await _send_json(
                websocket,
                {"type": "error", "code": code, "message": safe_message},
            )
            await _send_json(websocket, {"type": "status", "state": "error"})
        except Exception:
            pass
    finally:
        ACTIVE_VOICE_SESSIONS.pop(session_id, None)
        try:
            await asyncio.to_thread(end_session, settings.sqlite_path, session_id)
        except Exception:
            logger.exception("Failed to mark session ended (session_id=%s)", session_id)
        try:
            await _send_json(websocket, {"type": "status", "state": "disconnected"})
        except Exception:
            pass
        try:
            await websocket.close()
        except Exception:
            pass
