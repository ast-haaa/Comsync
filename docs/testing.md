# ShiftRelay Testing Report

This document distinguishes **verified automated/mocked checks**, **live Gemini Live API backend probes**, and **unverified hardware microphone / browser UI checks**.

---

## 1. Automated Backend Tests (Real SQLite, Deterministic)

Command:

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

Result: **27/27 passed** (after critical bug fixes).

### Covered Real SQLite, Confirmation Lifecycle, & Tool Logic

| Test Module | What Was Verified | Provider Mode |
| :--- | :--- | :--- |
| `tests/test_health.py` | SQLite schema creation (`tasks`, `handovers`, `sessions`, `pending_actions`), `Asia/Kolkata` timezone validation (`tzdata`), graceful missing-key handling, `503` on simulated DB error | Local / No LLM |
| `tests/test_schemas_and_db.py` | SQLite `CHECK` and foreign-key constraints, whitespace normalization, rejection of naive datetimes, UTC conversion | Local / No LLM |
| `tests/test_db_management.py` | Idempotent demo dataset seeding and clean database reset (`reset` / `seed`) | Local / No LLM |
| `tests/test_tools_and_persistence.py` | Proposal-first `create_tasks`, same-turn self-confirmation block, duplicate active asset prevention, ambiguous multi-task reference (`ambiguous_reference`), missing task ID (`task_not_found`), date-only deadline rejection, repeated confirmation idempotency (`POST /api/proposals/{id}/confirm`), simulated DB write rollback returning `500`, `PATCH /api/tasks/{id}` | Local / Deterministic |
| `tests/test_reliability_edge_cases.py` | Exact asset matching (`System 1` vs `System 12`), empty lookup-hint rejection on `update_task`, user self-correction superseding stale pending proposal (`System 12` → `System 21`), spoken rejection guard (`Nahi` blocking `confirm`), English/Hindi/Hinglish phrase classification (`"Yes"`, `"Haan, confirm hai"`, `"Haan, kar do"`, `"Theek hai, kar do"`), `no_pending_proposal` guard, canonical `"parameters"` JSON wire schema & `ThinkingConfig(thinking_budget=0)` check, `_pcm16_rms` & zero `GEMINI_API_KEY` exposure | Local / Deterministic |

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

## 3. Live Gemini Live API Probe (Real Provider Calls, Text Prompts -> Native Audio + Tools)

Executed via temporary scratch probe against `gemini-2.5-flash-native-audio-preview-12-2025` (`v1beta`, real `GEMINI_API_KEY` in `.env`, local SQLite DB):

- **Before Fixes (`task-497`):** `parameters_json_schema` dropped on wire -> `create_tasks` returned `invalid_arguments`; Turn 1 `first_evt=2.14s`, `TURN_COMPLETE=10.42s`; Turn 2 `first_evt=1.88s`, `TURN_COMPLETE=17.46s`; Turn 3 `TURN_COMPLETE=17.94s`; **0 tasks saved in SQLite**.
- **After Final Fixes (`task-744`, Outgoing + Independent Incoming Session):**
  - Outgoing Session connected in `0.99s`:
    - Turn 1 (`"Lab 2 mein system 12 start nahi ho raha aur Lab 2 mein hi system 15 mein internet nahi chal raha. Kal subah 9 baje practical hai."`): `first_evt=0.70s`, `TURN_COMPLETE=14.09s`.
    - Turn 2 (`"Dono Lab 2 mein hain aur maintenance ko inform nahi kiya hai. High priority mein propose kar do."`): `create_tasks` executed at `t+1.98s` (`first_evt=1.98s`) -> `proposal_created` + `status=awaiting_confirmation`, asked confirmation in Hinglish, `TURN_COMPLETE=12.25s`.
    - Turn 3 (`"Haan, confirm hai."`): `confirm_pending_action` executed at `t+0.47s` (`first_evt=0.47s`), committed Task `#1` and Task `#2` to SQLite, `TURN_COMPLETE=6.06s`.
  - Independent Incoming Session connected in `0.40s`:
    - Turn 1 (`"What needs my immediate attention?"`): `first_evt=0.41s`, called `get_last_handover` at `t+0.41s`, accurately retrieved both Lab 2 High priority tasks, `TURN_COMPLETE=12.16s`.
    - Turn 2 (`"System 12 is fixed now, mark it resolved."`): `first_evt=0.50s`, called `update_task` at `t+0.50s` (`proposal_created`), asked confirmation once, `TURN_COMPLETE=7.12s`.
    - Turn 3 (`"Yes"`): `first_evt=0.44s`, called `confirm_pending_action` at `t+0.44s`, committed Task `#1` as `Resolved` while Task `#2` remained `Open`, `TURN_COMPLETE=3.08s`.
- **Reliability Note:** Intermediate probes (`task-606`, `task-720`, and two Turn 1 retries) observed intermittent upstream `1011 Internal error occurred` closes from `gemini-2.5-flash-native-audio-preview-12-2025` (also noted when the system instruction was overly long or `speech_config` omitted in isolation).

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

1. **Real Browser Microphone Input, Acoustic Echo Gate & Barge-In:** Browser `getUserMedia` capture, `AudioWorklet` resampling to `16 kHz`, audible `24 kHz` Relay playback, verification that the `380ms` post-playback cooldown + `0.08` barge-in RMS threshold prevents speaker self-triggering on user laptop hardware, and manual UI Confirm/Cancel interaction alongside voice.
2. **Real-User Validation (`PENDING`):** External tester validation using [docs/real-user-testing.md](file:///e:/Majduri/Comsync/docs/real-user-testing.md) remains explicitly **PENDING** until conducted with an operational tester.
