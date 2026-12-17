# ShiftRelay Demo Plan & Technical Interview Walkthrough

## 1. Demo Video Outline (Under 5 Minutes)

- **0:00–0:25 — Problem:** Show how verbal/register handovers lose pending equipment issues and deadlines, and explain why speaking at shift end beats filling out forms.
- **0:25–1:50 — Outgoing Shift:** Open `Live Session` (`Outgoing`), speak naturally in Hinglish/English about two Lab 2 issues (`System 12` not booting, `System 15` network issue) with a 9 AM deadline. Show Relay asking a targeted follow-up, proposing tasks in the `Handover` tab, obtaining confirmation, returning real SQLite task IDs (`#1`, `#2`), and saving a handover snapshot.
- **1:50–3:10 — Incoming Shift:** End Session 1. Start a fresh `Incoming` session (different employee). Ask *"What needs my immediate attention?"* Show Relay calling `list_tasks` / `get_last_handover` against SQLite, then resolve `System 12` by voice + confirmation and verify the database and `/tasks` & `/handovers` pages reflect the updated state.
- **3:10–3:50 — Reliability & Edge Case:** Demonstrate a mid-sentence correction (`System 12` → `System 21` or changing deadline) or an ambiguous reference where Relay asks which task is meant instead of guessing or creating duplicates.
- **3:50–4:40 — Engineering Decisions:** Briefly walk through `AudioWorklet` `16 kHz` / `24 kHz` WebSocket streaming, `pending_actions` confirmation gate with `BEGIN IMMEDIATE` idempotency, one real limitation (live Hinglish/ambient noise or SQLite single-node scope), and deliberately excluded features (auth, RAG, multi-agent).

---

## 2. Technical Interview Walkthrough

### Voice Transport (Browser ↔ Backend ↔ Gemini Live)
- **Uplink:** [audio-worklet-processor.js](file:///e:/Majduri/Comsync/frontend/public/audio-worklet-processor.js) captures mono mic audio (`echoCancellation`, `noiseSuppression`, `autoGainControl`), reads the browser `AudioContext.sampleRate` (`44.1 kHz` / `48 kHz` / `16 kHz`), linearly resamples to `16,000 Hz`, packs `800`-sample (`50 ms`) chunks into little-endian Int16 PCM `ArrayBuffer`s, and sends binary WebSocket frames to `WS /ws/voice/{session_id}`. [voice.py](file:///e:/Majduri/Comsync/backend/app/agent/voice.py) forwards them via `session.send_realtime_input(audio=types.Blob(..., mime_type="audio/pcm;rate=16000"))`.
- **Downlink:** [voice.py](file:///e:/Majduri/Comsync/backend/app/agent/voice.py) loops `while not stop_event.is_set(): async for message in live_session.receive():` (needed because `AsyncSession.receive()` stops after each turn). Incoming `24,000 Hz` Int16 PCM `inline_data` is sent as binary WS frames; [useVoiceSession.ts](file:///e:/Majduri/Comsync/frontend/hooks/useVoiceSession.ts) decodes them into `AudioBuffer(1, len, 24000)` nodes scheduled gaplessly via `nextPlayTimeRef` through an `AnalyserNode` (driving the real waveform) and stops active nodes immediately on `interrupted` (barge-in).

### Conversation State, Tool Calling & Confirmation
- **Tool Calling:** `LiveConnectConfig` registers declarations from [tools.py](file:///e:/Majduri/Comsync/backend/app/agent/tools.py). When Gemini emits `tool_call`, `_forward_provider_messages` invokes `dispatch_tool_call`, forwards UI events (`proposal_created`, `proposal_resolved`), and replies via `send_tool_response` matching `call_id`.
- **Confirmation Gate:** `create_tasks`, `update_task`, and `generate_handover` validate arguments deterministically and insert into `pending_actions` (`confirmation_status='pending'`) without touching `tasks` or `handovers`.
- **Anti-Self-Authorization:** `SessionToolContext` tracks `user_turn_seq`; `confirm_pending_action` refuses to run in the same turn a proposal was created (`user_confirmation_required`) and checks `is_explicit_rejection()`. UI **Confirm** / **Cancel** buttons hit `POST /api/proposals/{id}/confirm` or `/cancel` and notify the active Gemini session via `notify_ui_proposal_decision`.
- **Idempotency & Atomicity:** `confirm_pending_action()` in [services.py](file:///e:/Majduri/Comsync/backend/app/services.py) uses `BEGIN IMMEDIATE` + conditional `UPDATE pending_actions SET confirmation_status='confirmed' WHERE proposal_id=? AND confirmation_status='pending'` and persists `result_payload`, returning cached results without duplicate writes if confirmed twice.

### Cross-Session Continuity & Error Handling
- Each shift session gets its own `sessions` row and a fresh Gemini Live WebSocket. Incoming sessions never rely on previous chat history—Relay is instructed to call `list_tasks` and `get_last_handover`, which compares historical handover snapshots against live `tasks` rows.
- Provider errors map cleanly in `classify_provider_error` (`invalid_api_key`, `quota_exceeded`, `unsupported_model`, `provider_connection_error`) without leaking `GEMINI_API_KEY`. Most likely failure points in production are ambient lab noise triggering false VAD turns, Hinglish asset-number ASR errors, and WebSocket drops.

### Key Files for Live Code Walkthrough
- [backend/app/agent/voice.py](file:///e:/Majduri/Comsync/backend/app/agent/voice.py) — Gemini Live WebSocket loop & active session sync
- [backend/app/agent/tools.py](file:///e:/Majduri/Comsync/backend/app/agent/tools.py) — 5 tool schemas, `dispatch_tool_call`, turn-gated confirmation
- [backend/app/services.py](file:///e:/Majduri/Comsync/backend/app/services.py) — Shared SQLite CRUD, duplicate/ambiguity checks, `confirm_pending_action`
- [backend/app/agent/system_prompt.txt](file:///e:/Majduri/Comsync/backend/app/agent/system_prompt.txt) — Multilingual behavior instructions
- [frontend/hooks/useVoiceSession.ts](file:///e:/Majduri/Comsync/frontend/hooks/useVoiceSession.ts) — Mic capture lifecycle, `24 kHz` playback queue, WebSocket state

### Scaling From MVP to 1,000 Users
- **Database:** Replace SQLite with PostgreSQL (async pool via `asyncpg` / SQLAlchemy) using `SELECT ... FOR UPDATE` on `pending_actions` and proper migrations.
- **Auth & Isolation:** Add workspace/lab authentication (JWT/OAuth) scoping every `tasks`, `handovers`, `sessions`, and `pending_actions` query by `workspace_id`.
- **WebSockets & State:** Move `ACTIVE_VOICE_SESSIONS` out of process memory into Redis pub/sub so horizontally scaled FastAPI pods can route UI proposal confirmations to whichever pod holds the WebSocket, plus `session_resumption` handles.
- **Quota & Observability:** Add per-workspace rate limiting, connection caps, ephemeral Gemini auth tokens (or direct WebRTC/token exchange), structured JSON logs, latency/tool-error metrics, and alerting.
