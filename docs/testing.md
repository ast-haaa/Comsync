# ShiftRelay Testing Report

This document distinguishes **verified automated/mocked checks**, **live Gemini Live API backend probes**, and **unverified hardware microphone / browser UI checks**.

---

## 1. Automated Backend Tests (Real SQLite, Deterministic)

Command:

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

Result: **31/31 passed** (`5.32s`, run after final backend edits).

### Covered Real SQLite, Confirmation Lifecycle, & Tool Logic

| Test Module | What Was Verified | Provider Mode |
| :--- | :--- | :--- |
| `tests/test_health.py` | SQLite schema creation (`tasks`, `handovers`, `sessions`, `pending_actions`), `Asia/Kolkata` timezone validation (`tzdata`), graceful missing-key handling, `503` on simulated DB error | Local / No LLM |
| `tests/test_schemas_and_db.py` | SQLite `CHECK` and foreign-key constraints, whitespace normalization, rejection of naive datetimes, UTC conversion | Local / No LLM |
| `tests/test_db_management.py` | Idempotent demo dataset seeding and clean database reset (`reset` / `seed`) | Local / No LLM |
| `tests/test_tools_and_persistence.py` | Proposal-first `create_tasks`, same-turn self-confirmation block, duplicate active asset prevention, ambiguous multi-task reference (`ambiguous_reference`), missing task ID (`task_not_found`), date-only deadline rejection, repeated confirmation idempotency (`POST /api/proposals/{id}/confirm`), simulated DB write rollback returning `500`, `PATCH /api/tasks/{id}` | Local / Deterministic |
| `tests/test_reliability_edge_cases.py` | Exact asset matching (`System 1` vs `System 12`), empty lookup-hint rejection on `update_task`, user self-correction superseding stale pending proposal (`System 12` → `System 21`), spoken rejection guard (`Nahi` blocking `confirm`), English/Hindi/Hinglish phrase classification (`"Ha"`, `"Yes."`, `"Haan, confirm hai"`, `"Haan, kar do."`, `"हा"`, `"हाँ।"`, `"जी हाँ।"`, `"कर दो।"`, `"Bana do."` with Unicode `ँ`/`ं` normalization), `Language Adaptation Rules` prompt assertions, single-chunk loud PCM + unfinished `ha` `transcript_finalize` & commit test, `no_pending_proposal` guard, canonical `"parameters"` JSON wire schema & `START_SENSITIVITY_HIGH` with unset end-of-speech VAD, `_pcm16_rms` & zero `GEMINI_API_KEY` exposure, bounded `MAX_PROVIDER_RECONNECTS=1` preserving pending SQLite state without replay | Local / Deterministic |

---

## 2. Mocked Voice WebSocket E2E Tests (Workflows A–J)

Verified inside `tests/test_voice_sessions.py`, `tests/test_tools_and_persistence.py`, and `tests/test_reliability_edge_cases.py` using scripted async mocks (`FakeLiveSession`, `ScriptedToolLiveSession`, `_QueuedVoiceSession`) replacing `client.aio.live.connect`:

- `POST /api/sessions` & `POST /api/sessions/{id}/end` lifecycle and idempotency.
- `WS /ws/voice/{session_id}` rejection on unknown session (`session_not_found`) and missing key (`missing_api_key`).
- Binary `16 kHz` PCM uplink forwarding (`audio/pcm;rate=16000`), `audio_stream_end` mute signals, `text_input` fallback, multi-turn `24 kHz` PCM downlink, and `interrupted` barge-in preserving `awaiting_confirmation` when a proposal is active.
- Spoken Hinglish `"Haan, kar do"` followed by repeated confirm (`"Haan, confirm hai"` + model `confirm_pending_action`) executing task creation **exactly once** (`already_processed=True`, 2 tasks created, zero duplicates).
- Frontend Confirm button (`POST /api/proposals/{id}/confirm`) broadcasting `proposal_resolved` -> `action_completed` directly over the active WebSocket.
- Simulated SQLite write error during voice confirmation emitting `proposal_failed` + `error(code="database_failure")` without false success.
- Cross-session defining workflow: Employee A WebSocket session creates Lab 2 tasks (`System 12`, `System 15`) and handover snapshot -> Session 1 ends -> independent Employee B WebSocket session retrieves actual SQLite records via `list_tasks` / `get_last_handover`, resolves `System 12`, and `/api/handovers/latest` reflects the live status change.

---

## 3. Live Gemini Live API Isolation & 3-Session Streaming Audio E2E Results

### Isolation Tests A, B, B1–B7 (`gemini-2.5-flash-native-audio-preview-12-2025`, real 16 kHz PCM streaming):
- **Test A (Minimal audio, NO tools):** Passed 3 turns cleanly (`IN='लैब दो में सिस्टम 12...'`, `IN='जी हां'`, `IN='System 12 is fixed now.'`).
- **Test B-Min (Minimal 1-tool doc schema + paused audio during tool):** Passed 2 turns (`log_lab_issue` + `"जी हां"`).
- **Ablation B1–B7 (Full ShiftRelay tools + real 16 kHz PCM):**
  - `B4_only_think0` (`ThinkingConfig(thinking_budget=0)`): Skipped `create_tasks` on Turn 1 and **crashed `APIError: 1011` on Turn 2 (`"जी हां"`)**.
  - `B5_only_custom_vad` (`AutomaticActivityDetection(450ms, HIGH/HIGH)`): Stalled Turn 1 after `create_tasks`.
  - `B7_only_unpaused_unlocked` (continuous `send_realtime_input` during `tool_call`): **Crashed `APIError: 1011`**.
  - `B3` (no `thinking_budget=0`, default VAD, paused audio during `tool_call`, `asyncio.Lock` write serialization, no `send_client_content` mixing): **Passed** (`create_tasks` 3 tasks -> `"जी हां"` -> `confirm_pending_action` -> `#1, #2, #3` persisted in SQLite).

### Live 3 Consecutive Multi-Turn WebSocket Audio Sessions Through FastAPI (`uvicorn`):
- **`gemini-2.5-flash-native-audio-preview-12-2025` (`task-929`, `task-961`, `task-978`):** `task-929` committed Session 1 (`3` tasks via `"जी हां"`) and retrieved them in Session 2, while `task-961` and `task-978` stalled silently after `send_tool_response` (`485 KB` pre-tool audio monologue + preview stall).
- **`gemini-3.1-flash-live-preview` Multilingual & Brief Confirmation Audio Probe (`verify_language_and_ha.py`, run after final backend edits):** **Passed all 3 sessions (`1m18s`, exit code 0):**
  - **Session 1 (English Outgoing PCM):** `"In lab one, printer two is out of paper and jamming before the 11 AM workshop tomorrow."` -> `create_tasks` (`30.0ms`) + pure English reply `"I've staged fixing the printer in Lab 1. Shall I save that?"` -> brief `"Yes."` -> `confirm_pending_action` (`34.3ms`, Task `#1` saved) -> `"Done, I've saved the task."`
  - **Session 2 (Hindi Outgoing + Brief `"हाँ।"` + Switch to English):** `"लैब 3 में प्रोजेक्टर चल नहीं रहा है और कल सुबह 10:00 सेमिनार है।"` -> `create_tasks` (`43.8ms`) + natural Hinglish reply (`"Lab 3 projector na chalne ka task maine propose kar diya hai. Kya main ise save kar doon?"`, zero Sanskritized wording) -> brief `400ms` `"हाँ।"` detected cleanly via `START_SENSITIVITY_HIGH` -> `confirm_pending_action` (`34.2ms`, Task `#2` saved) -> `"Task save ho gaya hai. Kuch aur report karna hai?"` -> mid-session switch `"Please speak in English. Which tasks are open right now?"` -> `list_tasks` (`7.9ms`) -> replied cleanly in English (`"Sure, there are two open tasks..."`).
  - **Session 3 (English Incoming PCM):** `"What needs my immediate attention?"` -> `list_tasks` (`11.5ms`) -> summarized both committed tasks accurately in natural English.
  - Note: All turns emitted `transcript_finalize` cleanly despite Gemini 3.1 leaving `input_transcription.finished` as `None`.
- **`gemini-3.1-flash-live-preview` Cross-Session 3-Session Baseline (`verify_3_live_sessions.py`, pre-UI-refinement baseline):** Passed all 3 consecutive multi-turn audio sessions (`1m27s`, 0 disconnects, 0 `1011`).

---

## 4. Frontend Type Check, Lint, & Production Build

Commands:

```powershell
cd frontend
npx tsc --noEmit
npm run lint
npm run build
```

Results (run after final frontend edits):
- `npx tsc --noEmit`: Passed with 0 errors.
- `npm run lint`: Passed with 0 errors and 0 warnings.
- `npm run build`: Passed (`next build` compiled and prerendered `/`, `/tasks`, `/handovers`, `/_not-found`).

---

## 5. Unverified / Pending Hardware & User Tests

The following require live browser audio hardware and manual external user interaction and remain **pending**:

1. **Real Browser Microphone Input, Acoustic Echo Gate & Barge-In:** Browser `getUserMedia` capture, `AudioWorklet` resampling to `16 kHz`, audible `24 kHz` Relay playback, verification that the `150ms` tail cooldown (`>= 0.04` RMS) and `>= 0.08` active-playback barge-in gate prevent speaker self-triggering on user laptop hardware, and manual UI Confirm/Cancel interaction alongside voice. Note: update host `.env` to `GEMINI_LIVE_MODEL=gemini-3.1-flash-live-preview` before live testing (`gemini-2.5-flash-native-audio-preview-12-2025` stalled silently on Turn 2).
2. **Automated Browser Visual Inspection (`Chrome DevTools` / `Playwright`):** Interactive browser inspection via `browser` subagent could not attach (`DevToolsActivePort` missing because Chrome remote debugging was disabled) and `playwright` is not installed in the Python venv; visual layout/responsive behavior across Desktop (`1440×900`) and Mobile (`390×844`) should be verified directly in Chrome at `http://localhost:3000`.
3. **Real-User Validation (`PENDING`):** External tester validation using [docs/real-user-testing.md](file:///e:/Majduri/Comsync/docs/real-user-testing.md) remains explicitly **PENDING** until conducted with an operational tester.
