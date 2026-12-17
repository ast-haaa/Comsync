# ShiftRelay Testing Report

This document distinguishes **verified automated/mocked checks** from **unverified live voice and interactive browser tests** as of Phase 5.

---

## 1. Automated Backend Tests (Real SQLite, Deterministic)

Command:

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

Result: **21/21 passed** (after Phase 5 reliability edits).

### Covered Real SQLite & FastAPI Logic

| Test Module | What Was Verified | Provider Mode |
| :--- | :--- | :--- |
| `tests/test_health.py` | SQLite schema creation (`tasks`, `handovers`, `sessions`, `pending_actions`), `Asia/Kolkata` timezone validation (`tzdata`), graceful missing-key handling, `503` on simulated DB error | Local / No LLM |
| `tests/test_schemas_and_db.py` | SQLite `CHECK` and foreign-key constraints, whitespace normalization, rejection of naive datetimes, UTC conversion | Local / No LLM |
| `tests/test_tools_and_persistence.py` | Proposal-first `create_tasks`, same-turn self-confirmation block, duplicate active asset prevention, ambiguous multi-task reference (`ambiguous_reference`), missing task ID (`task_not_found`), date-only deadline rejection, repeated confirmation idempotency (`POST /api/proposals/{id}/confirm`), simulated DB write rollback returning `500`, `PATCH /api/tasks/{id}` | Local / Deterministic |
| `tests/test_reliability_edge_cases.py` | Exact asset matching (`System 1` vs `System 12`), empty lookup-hint rejection on `update_task`, user self-correction superseding stale pending proposal (`System 12` → `System 21`), spoken rejection guard (`Nahi` blocking `confirm`), `_pcm16_rms` speech detection, zero `GEMINI_API_KEY` exposure | Local / Deterministic |

---

## 2. Mocked Voice Provider E2E Tests

Verified inside `tests/test_voice_sessions.py` and `tests/test_tools_and_persistence.py` using scripted async mocks (`FakeLiveSession`, `ScriptedToolLiveSession`) replacing `client.aio.live.connect`:

- `POST /api/sessions` & `POST /api/sessions/{id}/end` lifecycle and idempotency.
- `WS /ws/voice/{session_id}` rejection on unknown session (`session_not_found`) and missing key (`missing_api_key`).
- Binary `16 kHz` PCM uplink forwarding (`audio/pcm;rate=16000`), `audio_stream_end` mute signals, `text_input` fallback, multi-turn `24 kHz` PCM downlink, transcripts, and `interrupted` barge-in events.
- Cross-session defining workflow: Employee A WebSocket session creates Lab 2 tasks (`System 12`, `System 15`) and handover snapshot -> Session 1 ends -> independent Employee B WebSocket session retrieves actual SQLite records via `list_tasks` / `get_last_handover`, resolves `System 12`, and `/api/handovers/latest` reflects the live status change.

> **Important:** Mocked provider tests validate ShiftRelay's WebSocket bridge, tool dispatcher, confirmation gate, and SQLite persistence; they do **not** prove live Gemini Live API account compatibility or spoken audio recognition.

---

## 3. Frontend Type Check, Lint, Production Build, & SSR Smoke Checks

Commands:

```powershell
cd frontend
npx tsc --noEmit
npm run lint
npm run build
```

Results:
- `npx tsc --noEmit`: Passed with 0 TypeScript errors.
- `npm run lint`: Passed with 0 ESLint errors or warnings.
- `npm run build`: Passed (`next build` compiled and prerendered `/`, `/tasks`, `/handovers`, `/_not-found`).
- Live local server HTTP smoke check (`smoke_phase5.py` against Uvicorn + Next.js production server): verified `GET /health`, `GET /api/voice/status`, `POST /api/sessions`, `POST /api/sessions/{id}/end`, `GET /api/tasks`, `GET /api/tasks/999` (`404`), `GET /api/handovers`, `GET /api/handovers/latest`, `POST /api/proposals/prop_missing/confirm` (`404`), `GET /`, `GET /tasks`, `GET /handovers`, and `GET /audio-worklet-processor.js` with clean backend logs.

---

## 4. Unverified / Pending Live Tests

The following require manual setup and live hardware/browser access and remain **unverified**:

1. **Live Gemini Live API Connection & Model Check (`GEMINI_API_KEY`):** `.env` is not yet configured in the workspace, so `GET /api/voice/status?verify=true` against Google AI Studio has not yet run.
2. **Real Spoken Microphone Input & Speaker Output:** Browser `getUserMedia` permission grant/denial, live `AudioWorklet` resampling, audible `24 kHz` Relay playback, speaker echo behavior, and barge-in interruption on real audio hardware.
3. **Live English / Hindi / Hinglish Speech Recognition & Tool Calling:** Real spoken multi-turn conversation, spoken corrections, and spoken confirmation latency with Gemini Live.
4. **Interactive Chrome DevTools Visual Audit:** Chrome remote debugging (`chrome://inspect/#remote-debugging`) was not active during Phase 4, so desktop/mobile visual rendering in live Chrome awaits manual or remote-debug verification.
5. **Real-User Validation (`PENDING`):** External tester validation using [docs/real-user-testing.md](file:///e:/Majduri/Comsync/docs/real-user-testing.md) has been prepared (including clean DB reset via `backend/scripts/manage_db.py`) and is explicitly marked **PENDING** until the developer conducts the session and reports real observations.
