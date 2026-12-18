"""Gemini Live API WebSocket bridge, tool dispatch, and active session registry."""

from array import array
import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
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
    normalize_input_transcript_for_session,
)
from app.config import Settings
from app.models import ProposalStatus, SessionMode
from app.schemas import ProposalDecisionResponse, SessionResponse
from app.services import (
    cancel_pending_action,
    confirm_pending_action,
    end_session,
    get_latest_pending_action_for_session,
    get_pending_action,
    get_session,
)

logger = logging.getLogger("shiftrelay.voice")

SYSTEM_PROMPT_PATH = Path(__file__).resolve().with_name("system_prompt.txt")
INPUT_AUDIO_MIME = "audio/pcm;rate=16000"
SPEECH_RMS_THRESHOLD = 220.0
SPEECH_BARGE_IN_RMS_THRESHOLD = 1600.0
SPEECH_CHUNKS_FOR_TURN = 1
SPEECH_BARGE_IN_CHUNKS_FOR_TURN = 2
MAX_PROVIDER_RECONNECTS = 1


@dataclass
class ActiveVoiceConnection:
    """In-memory handle for synchronizing UI actions with an active voice session."""

    websocket: WebSocket
    live_session: Any
    tool_ctx: SessionToolContext
    tool_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    provider_write_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


ACTIVE_VOICE_SESSIONS: dict[str, ActiveVoiceConnection] = {}


def load_system_prompt(path: Path = SYSTEM_PROMPT_PATH) -> str:
    """Read the version-controlled system prompt for Relay."""
    return path.read_text(encoding="utf-8").strip()


def build_session_instruction(
    session: SessionResponse,
    settings: Settings,
    *,
    tools_enabled: bool = True,
    recovery_context: str | None = None,
) -> str:
    """Combine Relay's core prompt with runtime shift context and tool rules."""
    base_prompt = load_system_prompt()
    tz = ZoneInfo(settings.app_timezone)
    local_now = datetime.now(tz)
    local_now_str = local_now.strftime("%Y-%m-%d %H:%M %Z")
    today_str = local_now.strftime("%Y-%m-%d")
    tomorrow_str = (local_now + timedelta(days=1)).strftime("%Y-%m-%d")
    iso_offset = local_now.strftime("%z")
    iso_offset_formatted = (
        f"{iso_offset[:3]}:{iso_offset[3:]}" if len(iso_offset) == 5 else "+05:30"
    )
    employee_label = session.display_name or "Not provided"

    if session.mode == SessionMode.OUTGOING:
        mode_guidance = (
            "The employee is in an OUTGOING shift handover. Extract reported tasks, "
            "locations, equipment, inferred priority, and deadlines. Silently call create_tasks "
            "or generate_handover first once details are clear, then acknowledge the issues, briefly "
            "explain the proposed action, and naturally ask for permission before saving."
        )
    else:
        assignee_hint = (
            f"The incoming employee's name is {session.display_name}."
            if session.display_name
            else "The incoming employee has not provided their display name yet; ask for their name before assigning tasks if they have not stated it."
        )
        mode_guidance = (
            "The employee is in an INCOMING shift handover. When asked what needs attention, what happened last shift, "
            "or what is pending, silently call get_last_handover and list_tasks FIRST. Strictly matching the user's current "
            "spoken language (pure English if they spoke English, with no Hinglish words), acknowledge their check-in, present "
            "the latest handover summary (if one exists) AND live pending tasks with priorities, deadlines, and any current assignee, "
            f"then proactively offer to assign those pending tasks to the incoming employee. {assignee_hint} "
            "When assigning or updating existing tasks, NEVER use create_tasks; silently call update_task with task_id or task_ids "
            "and assigned_to (or status/updates) FIRST, then acknowledge the request, briefly explain the proposed assignment or update, "
            "and naturally ask for permission before saving."
        )

    lines = [
        base_prompt,
        "",
        "Runtime Session Context:",
        f"- Session ID: {session.id}",
        f"- Shift Mode: {session.mode.value}",
        f"- Employee Name: {employee_label}",
        f"- Current Local Date/Time: {local_now_str} (ISO offset: {iso_offset_formatted}, TZ: {settings.app_timezone})",
        f"- Date Reference: Today = {today_str} | Tomorrow = {tomorrow_str} (e.g. tomorrow 9 AM = {tomorrow_str}T09:00:00{iso_offset_formatted})",
        f"- Mode Focus: {mode_guidance}",
    ]

    if tools_enabled:
        lines.extend(
            [
                "Execution Rules:",
                "- Reply concisely in short plain sentences with no markdown or lists, strictly matching the user's language (pure English for English input with zero Hindi/Hinglish words, natural conversational Hindi without English mixing for Hindi input, or Hinglish only when the user mixes Hindi and English).",
                "- Extract title, description, location, asset_identifier, priority, priority_reason, and ISO-8601 due_at automatically from what the user already said. Never ask for information the user already provided or whether maintenance was notified.",
                f"- Resolve relative deadlines using Today ({today_str}), Tomorrow ({tomorrow_str}), and offset {iso_offset_formatted}; do not demand a deadline if none was stated for routine issues.",
                "- Always query list_tasks or get_last_handover for task or handover questions.",
                "- Across task creation, handover generation, task assignment, and task updates or resolution: silently call create_tasks, update_task, or generate_handover FIRST with zero pre-tool speech, never claim anything is saved or display-ready before approval, then acknowledge the reported issue or request, briefly explain the proposed action, and naturally ask once for permission (e.g. 'Shall I create these tasks?', 'Shall I save this handover?', 'Shall I assign these tasks?', or 'Shall I mark it resolved?').",
                "- When the user asks to generate a handover summary, NEVER ask the user to provide or dictate the summary. Silently call generate_handover FIRST (with empty {} or concise context notes) so it compiles pending issues, completed tasks, priorities, and deadlines, then acknowledge the request, present the summary concisely, and naturally ask permission to save it.",
                "- Execute actions only after explicit user approval (via confirm_pending_action unless already executed by backend/UI), then acknowledge successful completion concisely once in the user's active language without repeating confirmation prompts.",
                "- When the user corrects details before confirmation, call the proposal tool again with updated values.",
                "- Never invent task or handover IDs.",
            ]
        )
    else:
        lines.append(
            "- Important Runtime Boundary: Persistent database tools are disabled in this session."
        )

    if recovery_context:
        lines.extend(["", recovery_context])

    return "\n".join(lines)


def build_live_connect_config(
    settings: Settings,
    instruction: str,
    *,
    tools: list[types.Tool] | None = None,
) -> types.LiveConnectConfig:
    """Construct verified LiveConnectConfig for Gemini Live native audio and tools."""
    resolved_tools = get_gemini_tool_declarations() if tools is None else tools
    return types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        system_instruction=instruction,
        tools=resolved_tools,
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                    voice_name=settings.gemini_voice_name
                )
            )
        ),
        input_audio_transcription=types.AudioTranscriptionConfig(
            language_codes=["en-US", "en-IN", "hi-IN"],
            mode=types.AudioTranscriptionConfigMode.VERBATIM,
        ),
        output_audio_transcription=types.AudioTranscriptionConfig(
            mode=types.AudioTranscriptionConfigMode.VERBATIM,
        ),
        realtime_input_config=types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(
                start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_HIGH,
                silence_duration_ms=700,
            ),
            activity_handling=types.ActivityHandling.START_OF_ACTIVITY_INTERRUPTS,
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


async def _send_provider_note(
    live_session: Any,
    tool_ctx: SessionToolContext,
    provider_write_lock: asyncio.Lock,
    note: str,
) -> None:
    """Send a backend state update using the active channel without interleaving protocols."""
    async with provider_write_lock:
        if tool_ctx.realtime_audio_active:
            await live_session.send_realtime_input(text=note)
        else:
            await live_session.send_client_content(
                turns=types.Content(role="user", parts=[types.Part(text=note)]),
                turn_complete=True,
            )


def _assistant_already_spoke_confirmation_outcome(text: str) -> bool:
    """Return True if the model already spoke a complete confirmation outcome without asking."""
    cleaned = text.strip()
    if len(cleaned) < 6 or "?" in cleaned:
        return False
    lowered = cleaned.lower()
    reask_markers = (
        "shall i",
        "should i",
        "would you like",
        "do you want",
        "please confirm",
        "कन्फर्म कर",
        "सेव कर दूँ",
        "करना चाहेंगे",
        "क्या मैं",
    )
    if any(marker in lowered for marker in reask_markers):
        return False
    outcome_markers = (
        "saved",
        "confirmed",
        "cancelled",
        "canceled",
        "updated",
        "resolved",
        "created",
        "committed",
        "सेव हो",
        "सेव कर दिया",
        "कन्फर्म",
        "हो गया",
        "हो गई",
        "रद्द",
    )
    return any(marker in lowered for marker in outcome_markers)


def _model_already_spoke_confirmation(
    fn_name: str,
    pre_speech_text: str,
    response_payload: dict[str, Any],
) -> bool:
    """Detect when native-audio already spoke the proposal/confirmation before tool_call."""
    if "error" in response_payload or "output" not in response_payload:
        return False
    cleaned = pre_speech_text.strip()
    if not cleaned:
        return False
    lowered = cleaned.lower()
    if fn_name in {"create_tasks", "update_task"}:
        prompt_markers = (
            "confirm",
            "save",
            "propose",
            "proposed",
            "assign",
            "assigned",
            "shall i",
            "should i",
            "can i",
            "may i",
            "would you like",
            "create this",
            "create these",
            "mark it",
            "mark this",
            "सेव",
            "कर दूँ",
            "करूँ",
            "बना दूँ",
            "मार्क कर",
            "असाइन कर",
            "करना चाहेंगे",
            "प्रस्ताव",
            "कन्फर्म",
            "पुष्टि",
            "असाइन",
        )
        return len(cleaned) >= 20 and ("?" in cleaned or any(m in lowered for m in prompt_markers))
    if fn_name == "generate_handover":
        handover_markers = (
            "confirm",
            "save",
            "shall i",
            "should i",
            "can i",
            "may i",
            "would you like",
            "सेव",
            "कर दूँ",
            "करूँ",
            "करना चाहेंगे",
            "कन्फर्म",
        )
        return len(cleaned) >= 45 and ("?" in cleaned or any(m in lowered for m in handover_markers))
    if fn_name == "confirm_pending_action":
        return _assistant_already_spoke_confirmation_outcome(cleaned)
    return False


async def _execute_confirmation_from_utterance(
    websocket: WebSocket,
    live_session: Any,
    tool_ctx: SessionToolContext,
    tool_lock: asyncio.Lock,
    provider_write_lock: asyncio.Lock,
    utterance: str,
    *,
    from_speech: bool,
    at_turn_complete: bool = False,
    already_spoken_text: str = "",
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
        if pending.proposal_id in tool_ctx.confirmation_handled_ids:
            return True

        logger.info(
            "confirmation_received session_id=%s proposal_id=%s intent=%s source=%s",
            tool_ctx.session.id,
            pending.proposal_id,
            intent,
            "speech" if from_speech else "text",
        )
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
            logger.exception(
                "confirmation_failed session_id=%s proposal_id=%s",
                tool_ctx.session.id,
                pending.proposal_id,
            )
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

        logger.info(
            "confirmation_executed session_id=%s proposal_id=%s db_status=%s already_processed=%s",
            tool_ctx.session.id,
            decision.proposal_id,
            decision.confirmation_status.value,
            decision.already_processed,
        )
        tool_ctx.ui_notified_ids.add(decision.proposal_id)
        await _send_json(
            websocket,
            {"type": "proposal_resolved", "decision": decision.model_dump(mode="json")},
        )
        if decision.confirmation_status == ProposalStatus.CONFIRMED:
            tool_ctx.record_confirmed(pending.proposal_id)
            await _send_json(websocket, {"type": "status", "state": "action_completed"})
        else:
            tool_ctx.confirmation_handled_ids.add(pending.proposal_id)
            await _send_json(websocket, {"type": "status", "state": "listening"})

        try:
            if decision.already_processed:
                return True
            if (
                from_speech
                and at_turn_complete
                and _assistant_already_spoke_confirmation_outcome(already_spoken_text)
            ):
                # Model already spoke the confirmation outcome in Turn 1 before turn_complete;
                # do not trigger a duplicate Turn 2 confirmation message.
                return True

            status_word = (
                "confirmed and committed"
                if decision.confirmation_status == ProposalStatus.CONFIRMED
                else "cancelled"
            )
            note = (
                f"[Backend Confirmation Executed] Proposal {decision.proposal_id} is now "
                f"{status_word}: {decision.message}."
            )
            if decision.result:
                note += f" Committed database result: {json.dumps(decision.result)}"
            note += (
                " Acknowledge successful completion concisely once in the user's current spoken language "
                "(or confirm cancellation if cancelled) and do not re-ask for confirmation."
            )
            if from_speech and not at_turn_complete:
                tool_ctx.suppress_confirmation_output = True
                tool_ctx.pending_speech_confirm_notes[pending.proposal_id] = note
            elif from_speech:
                tool_ctx.pending_speech_confirm_notes[pending.proposal_id] = note
            else:
                await _send_provider_note(
                    live_session, tool_ctx, provider_write_lock, note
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
            active.tool_ctx.record_confirmed(decision.proposal_id)
            await _send_json(active.websocket, {"type": "status", "state": "action_completed"})
        else:
            active.tool_ctx.confirmation_handled_ids.add(decision.proposal_id)
            await _send_json(active.websocket, {"type": "status", "state": "listening"})
    except Exception:
        logger.debug("WebSocket unavailable while broadcasting UI proposal decision.")

    if decision.already_processed or decision.proposal_id in active.tool_ctx.ui_notified_ids:
        return
    active.tool_ctx.ui_notified_ids.add(decision.proposal_id)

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
        note += " Acknowledge the committed action concisely once in the user's current conversational language."
        await _send_provider_note(
            active.live_session, active.tool_ctx, active.provider_write_lock, note
        )
    except Exception:
        logger.debug("Unable to notify live Gemini session about UI proposal decision.")


async def _forward_client_messages(
    websocket: WebSocket,
    live_session: Any,
    tool_ctx: SessionToolContext,
    tool_lock: asyncio.Lock,
    provider_write_lock: asyncio.Lock,
    audio_send_allowed: asyncio.Event,
    attempt_stop_event: asyncio.Event,
    client_closed_event: asyncio.Event,
) -> None:
    """Forward browser microphone PCM chunks and control events to Gemini Live."""
    speech_burst_chunks = 0
    speech_turn_counted = False

    try:
        while not attempt_stop_event.is_set() and not client_closed_event.is_set():
            message = await websocket.receive()
            msg_type = message.get("type")
            if msg_type == "websocket.disconnect":
                client_closed_event.set()
                attempt_stop_event.set()
                break

            if attempt_stop_event.is_set() or client_closed_event.is_set():
                break

            audio_bytes = message.get("bytes")
            if audio_bytes:
                tool_ctx.realtime_audio_active = True
                if not audio_send_allowed.is_set():
                    continue
                threshold = (
                    SPEECH_BARGE_IN_RMS_THRESHOLD
                    if tool_ctx.assistant_speaking
                    else SPEECH_RMS_THRESHOLD
                )
                required_chunks = (
                    SPEECH_BARGE_IN_CHUNKS_FOR_TURN
                    if tool_ctx.assistant_speaking
                    else SPEECH_CHUNKS_FOR_TURN
                )
                if _pcm16_rms(audio_bytes) >= threshold:
                    speech_burst_chunks += 1
                    if not speech_turn_counted and speech_burst_chunks >= required_chunks:
                        tool_ctx.mark_user_activity()
                        speech_turn_counted = True
                else:
                    speech_burst_chunks = 0
                    speech_turn_counted = False

                if attempt_stop_event.is_set() or not audio_send_allowed.is_set():
                    continue
                async with provider_write_lock:
                    if attempt_stop_event.is_set() or not audio_send_allowed.is_set():
                        continue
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
                logger.info(
                    "user_turn_complete session_id=%s turn_seq=%s source=text",
                    tool_ctx.session.id,
                    tool_ctx.user_turn_seq,
                )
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
                    provider_write_lock,
                    text,
                    from_speech=False,
                )
                if handled:
                    continue
                await _send_json(websocket, {"type": "status", "state": "processing"})
                await _send_provider_note(
                    live_session, tool_ctx, provider_write_lock, text
                )
            elif event_type == "audio_stream_end":
                speech_burst_chunks = 0
                speech_turn_counted = False
                tool_ctx.realtime_audio_active = False
                async with provider_write_lock:
                    if not attempt_stop_event.is_set():
                        await live_session.send_realtime_input(audio_stream_end=True)
            elif event_type == "end_session":
                client_closed_event.set()
                attempt_stop_event.set()
                break
    except WebSocketDisconnect:
        client_closed_event.set()
        attempt_stop_event.set()
    finally:
        attempt_stop_event.set()


def _append_transcription_chunk(current: str, incoming: str) -> str:
    """Safely accumulate either delta or cumulative transcription fragments."""
    if not incoming:
        return current
    if not current:
        return incoming
    if incoming == current:
        return current
    if len(incoming) > len(current) and incoming.startswith(current):
        return incoming
    if len(current) >= 8 and incoming.strip() == current.strip():
        return current
    return f"{current}{incoming}"


async def _forward_provider_messages(
    websocket: WebSocket,
    live_session: Any,
    tool_ctx: SessionToolContext,
    tool_lock: asyncio.Lock,
    provider_write_lock: asyncio.Lock,
    audio_send_allowed: asyncio.Event,
    attempt_stop_event: asyncio.Event,
) -> None:
    """Stream Gemini Live audio, transcripts, and tool calls back to the browser."""
    is_speaking = False
    tx_turn_marked = False
    user_tx_finalized = False
    suppress_post_tool_output = False
    user_utterance_buf = ""
    assistant_output_buf = ""
    assistant_output_last_sent = ""

    try:
        while not attempt_stop_event.is_set():
            received_any = False
            async for message in live_session.receive():
                received_any = True
                if attempt_stop_event.is_set():
                    break

                tool_call = getattr(message, "tool_call", None)
                if tool_call and getattr(tool_call, "function_calls", None):
                    if user_utterance_buf.strip() and not user_tx_finalized:
                        user_tx_finalized = True
                        await _send_json(
                            websocket,
                            {"type": "transcript_finalize", "speaker": "user"},
                        )
                    t_tool_start = time.perf_counter()
                    pre_tool_speech = assistant_output_buf.strip()
                    suppress_next_post_tool = False
                    audio_send_allowed.clear()
                    function_responses: list[types.FunctionResponse] = []
                    try:
                        for func_call in tool_call.function_calls:
                            fn_name = str(getattr(func_call, "name", "") or "")
                            fn_args = dict(getattr(func_call, "args", None) or {})
                            call_id = getattr(func_call, "id", None)
                            proposal_id = ""
                            if fn_name == "confirm_pending_action":
                                proposal_id = str(fn_args.get("proposal_id") or "")
                                if not proposal_id:
                                    proposal_id = (
                                        tool_ctx.last_confirmed_proposal_id
                                        or tool_ctx.last_proposal_id
                                        or ""
                                    )
                                if proposal_id:
                                    tool_ctx.pending_speech_confirm_notes.pop(proposal_id, None)
                                tool_ctx.suppress_confirmation_output = False

                            logger.info(
                                "tool_call_received session_id=%s tool=%s call_id=%s",
                                tool_ctx.session.id,
                                fn_name,
                                call_id,
                            )
                            await _send_json(
                                websocket,
                                {"type": "status", "state": "processing"},
                            )
                            if (
                                fn_name == "confirm_pending_action"
                                and proposal_id
                                and proposal_id in tool_ctx.confirmation_handled_ids
                            ):
                                pending = await asyncio.to_thread(
                                    get_pending_action,
                                    tool_ctx.settings.sqlite_path,
                                    proposal_id,
                                )
                                response_payload = {
                                    "output": pending.model_dump(mode="json")
                                    if pending is not None
                                    else {
                                        "proposal_id": proposal_id,
                                        "confirmation_status": "confirmed",
                                        "already_processed": True,
                                    }
                                }
                                response_payload["output"]["already_processed"] = True
                                response_payload["output"]["message"] = (
                                    "Already confirmed and committed; do not execute or announce this confirmation again."
                                )
                                ws_events = []
                            else:
                                async with tool_lock:
                                    response_payload, ws_events = await asyncio.to_thread(
                                        dispatch_tool_call, fn_name, fn_args, tool_ctx
                                    )
                            for evt in ws_events:
                                if evt.get("type") == "proposal_created":
                                    prop = evt.get("proposal", {})
                                    logger.info(
                                        "proposal_created session_id=%s proposal_id=%s action=%s",
                                        tool_ctx.session.id,
                                        prop.get("proposal_id"),
                                        prop.get("action_type"),
                                    )
                                elif evt.get("type") == "proposal_resolved":
                                    dec = evt.get("decision", {})
                                    dec_id = dec.get("proposal_id")
                                    if dec_id:
                                        tool_ctx.ui_notified_ids.add(str(dec_id))
                                await _send_json(websocket, evt)

                            if _model_already_spoke_confirmation(
                                fn_name, pre_tool_speech, response_payload
                            ):
                                suppress_next_post_tool = True
                                response_payload = {
                                    **response_payload,
                                    "output": {
                                        **response_payload["output"],
                                        "message": (
                                            "Already prepared/completed and already spoken verbally to the user "
                                            "right before this tool call. Do NOT speak again or repeat the "
                                            "confirmation; wait silently for the user's response."
                                        ),
                                    },
                                }
                            elif "error" in response_payload:
                                suppress_next_post_tool = False

                            logger.info(
                                "tool_executed session_id=%s tool=%s elapsed_ms=%.1f",
                                tool_ctx.session.id,
                                fn_name,
                                (time.perf_counter() - t_tool_start) * 1000,
                            )

                            function_responses.append(
                                types.FunctionResponse(
                                    id=call_id,
                                    name=fn_name,
                                    response=response_payload,
                                )
                            )

                        suppress_post_tool_output = suppress_next_post_tool
                        async with provider_write_lock:
                            if not attempt_stop_event.is_set():
                                await live_session.send_tool_response(
                                    function_responses=function_responses
                                )
                    finally:
                        audio_send_allowed.set()

                    tx_turn_marked = False
                    user_tx_finalized = False
                    user_utterance_buf = ""
                    continue

                cancellation = getattr(message, "tool_call_cancellation", None)
                if cancellation and getattr(cancellation, "ids", None):
                    logger.info(
                        "tool_call_cancelled session_id=%s ids=%s",
                        tool_ctx.session.id,
                        cancellation.ids,
                    )

                server_content = getattr(message, "server_content", None)
                if server_content is not None:
                    interim = getattr(server_content, "interim_input_transcription", None)
                    if interim and getattr(interim, "text", None):
                        user_utterance_buf = normalize_input_transcript_for_session(
                            _append_transcription_chunk(user_utterance_buf, interim.text),
                            tool_ctx.active_language,
                        )
                        if not tx_turn_marked:
                            tool_ctx.mark_user_activity(user_utterance_buf)
                            tx_turn_marked = True
                        else:
                            tool_ctx.last_user_text = user_utterance_buf.strip().lower()
                            tool_ctx.update_language_from_text(user_utterance_buf)
                        await _send_json(
                            websocket,
                            {
                                "type": "transcript",
                                "speaker": "user",
                                "text": user_utterance_buf,
                                "is_final": False,
                            },
                        )

                    input_tx = getattr(server_content, "input_transcription", None)
                    if input_tx and getattr(input_tx, "text", None):
                        user_utterance_buf = normalize_input_transcript_for_session(
                            _append_transcription_chunk(user_utterance_buf, input_tx.text),
                            tool_ctx.active_language,
                        )
                        user_tx_finalized = False
                        if not tx_turn_marked:
                            tool_ctx.mark_user_activity(user_utterance_buf)
                            tx_turn_marked = True
                        else:
                            tool_ctx.last_user_text = user_utterance_buf.strip().lower()
                            tool_ctx.update_language_from_text(user_utterance_buf)
                        finished = bool(getattr(input_tx, "finished", False))
                        await _send_json(
                            websocket,
                            {
                                "type": "transcript",
                                "speaker": "user",
                                "text": user_utterance_buf,
                                "is_final": finished,
                            },
                        )
                        if finished:
                            utterance_to_check = normalize_input_transcript_for_session(
                                user_utterance_buf,
                                tool_ctx.active_language,
                            )
                            tool_ctx.update_language_from_text(utterance_to_check)
                            user_utterance_buf = ""
                            tx_turn_marked = False
                            user_tx_finalized = True
                            logger.info(
                                "user_turn_complete session_id=%s turn_seq=%s source=speech tx_len=%s",
                                tool_ctx.session.id,
                                tool_ctx.user_turn_seq,
                                len(utterance_to_check),
                            )
                            await _execute_confirmation_from_utterance(
                                websocket,
                                live_session,
                                tool_ctx,
                                tool_lock,
                                provider_write_lock,
                                utterance_to_check,
                                from_speech=True,
                                at_turn_complete=False,
                                already_spoken_text=assistant_output_buf.strip(),
                            )

                    output_tx = getattr(server_content, "output_transcription", None)
                    if output_tx and getattr(output_tx, "text", None):
                        if not tool_ctx.suppress_confirmation_output and not suppress_post_tool_output:
                            if user_utterance_buf.strip() and not user_tx_finalized:
                                user_tx_finalized = True
                                await _send_json(
                                    websocket,
                                    {"type": "transcript_finalize", "speaker": "user"},
                                )
                            if (
                                assistant_output_buf
                                and assistant_output_buf[-1] in ".?!।"
                                and not output_tx.text[0].isspace()
                            ):
                                assistant_output_buf += " "
                            assistant_output_buf = _append_transcription_chunk(
                                assistant_output_buf, output_tx.text
                            )
                            display_assistant = assistant_output_buf.strip()
                            if display_assistant and display_assistant != assistant_output_last_sent:
                                assistant_output_last_sent = display_assistant
                                await _send_json(
                                    websocket,
                                    {
                                        "type": "transcript",
                                        "speaker": "assistant",
                                        "text": display_assistant,
                                        "is_final": bool(getattr(output_tx, "finished", False)),
                                    },
                                )

                    if getattr(server_content, "interrupted", False):
                        is_speaking = False
                        tool_ctx.assistant_speaking = False
                        suppress_post_tool_output = False
                        tool_ctx.suppress_confirmation_output = False
                        assistant_output_buf = ""
                        assistant_output_last_sent = ""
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
                            if tool_ctx.suppress_confirmation_output or suppress_post_tool_output:
                                continue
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
                        suppress_post_tool_output = False
                        tool_ctx.suppress_confirmation_output = False
                        spoken_this_turn = assistant_output_buf.strip()
                        assistant_output_buf = ""
                        assistant_output_last_sent = ""
                        pending_utterance = normalize_input_transcript_for_session(
                            user_utterance_buf,
                            tool_ctx.active_language,
                        )
                        user_utterance_buf = ""
                        if pending_utterance.strip() and not user_tx_finalized:
                            tool_ctx.update_language_from_text(pending_utterance)
                            await _send_json(
                                websocket,
                                {
                                    "type": "transcript",
                                    "speaker": "user",
                                    "text": pending_utterance,
                                    "is_final": True,
                                },
                            )
                        user_tx_finalized = False
                        if pending_utterance.strip():
                            logger.info(
                                "user_turn_complete session_id=%s turn_seq=%s source=speech tx_len=%s finalized_at=turn_complete",
                                tool_ctx.session.id,
                                tool_ctx.user_turn_seq,
                                len(pending_utterance),
                            )
                            await _execute_confirmation_from_utterance(
                                websocket,
                                live_session,
                                tool_ctx,
                                tool_lock,
                                provider_write_lock,
                                pending_utterance,
                                from_speech=True,
                                at_turn_complete=True,
                                already_spoken_text=spoken_this_turn,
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
                            notes = "\n".join(tool_ctx.pending_speech_confirm_notes.values())
                            tool_ctx.pending_speech_confirm_notes.clear()
                            tool_ctx.suppress_confirmation_output = False
                            suppress_post_tool_output = False
                            try:
                                await _send_provider_note(
                                    live_session, tool_ctx, provider_write_lock, notes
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
    finally:
        audio_send_allowed.set()
        attempt_stop_event.set()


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

    connector = live_connector or default_live_connector
    tool_ctx = SessionToolContext(session=session, settings=settings)
    tool_lock = asyncio.Lock()
    provider_write_lock = asyncio.Lock()
    client_closed_event = asyncio.Event()
    reconnect_attempts = 0
    connected_once = False

    try:
        while not client_closed_event.is_set():
            recovery_context: str | None = None
            pending_existing = await asyncio.to_thread(
                get_latest_pending_action_for_session,
                settings.sqlite_path,
                session.id,
            )
            if reconnect_attempts > 0:
                if pending_existing is not None:
                    recovery_context = (
                        f"[Recovered Connection State] Existing pending proposal {pending_existing.proposal_id} "
                        f"({pending_existing.action_type.value}) is already staged in SQLite awaiting user confirmation: "
                        f"{json.dumps(pending_existing.validated_payload)}. Do not re-create it or replay prior confirmed writes."
                    )
                else:
                    recovery_context = (
                        "[Recovered Connection State] Connection recovered. Query list_tasks or "
                        "get_last_handover if needed before speaking; do not replay prior writes."
                    )

            instruction = build_session_instruction(
                session,
                settings,
                tools_enabled=True,
                recovery_context=recovery_context,
            )
            config = build_live_connect_config(settings, instruction)
            attempt_stop_event = asyncio.Event()
            audio_send_allowed = asyncio.Event()
            audio_send_allowed.set()

            async with connector(settings, config) as live_session:
                connected_once = True
                logger.info(
                    "provider_connected session_id=%s model=%s attempt=%s",
                    session.id,
                    settings.gemini_live_model,
                    reconnect_attempts,
                )
                ACTIVE_VOICE_SESSIONS[session.id] = ActiveVoiceConnection(
                    websocket=websocket,
                    live_session=live_session,
                    tool_ctx=tool_ctx,
                    tool_lock=tool_lock,
                    provider_write_lock=provider_write_lock,
                )

                if reconnect_attempts == 0:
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
                else:
                    await _send_json(
                        websocket,
                        {
                            "type": "warning",
                            "message": "Voice connection reconnected cleanly; pending actions preserved.",
                        },
                    )
                    await _send_json(
                        websocket,
                        {
                            "type": "status",
                            "state": (
                                "awaiting_confirmation"
                                if pending_existing is not None
                                else "listening"
                            ),
                        },
                    )

                client_task = asyncio.create_task(
                    _forward_client_messages(
                        websocket,
                        live_session,
                        tool_ctx,
                        tool_lock,
                        provider_write_lock,
                        audio_send_allowed,
                        attempt_stop_event,
                        client_closed_event,
                    )
                )
                provider_task = asyncio.create_task(
                    _forward_provider_messages(
                        websocket,
                        live_session,
                        tool_ctx,
                        tool_lock,
                        provider_write_lock,
                        audio_send_allowed,
                        attempt_stop_event,
                    )
                )

                done, pending = await asyncio.wait(
                    {client_task, provider_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                attempt_stop_event.set()
                audio_send_allowed.set()
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)

                first_error: BaseException | None = None
                for task in done:
                    if task.cancelled():
                        continue
                    task_exc = task.exception()
                    if task_exc is not None:
                        if first_error is None:
                            first_error = task_exc

            if client_closed_event.is_set() or isinstance(first_error, WebSocketDisconnect):
                logger.info("provider_closed session_id=%s reason=client_closed", session.id)
                break

            if first_error is None:
                logger.info("provider_closed session_id=%s reason=stream_ended", session.id)
                break

            err_code, _ = classify_provider_error(first_error)
            logger.warning(
                "provider_closed session_id=%s code=%s reconnect_attempts=%s err=%s:%s",
                session.id,
                err_code,
                reconnect_attempts,
                type(first_error).__name__,
                str(first_error)[:200],
            )
            if (
                connected_once
                and err_code == "provider_connection_error"
                and reconnect_attempts < MAX_PROVIDER_RECONNECTS
            ):
                reconnect_attempts += 1
                tool_ctx.assistant_speaking = False
                continue

            raise first_error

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
