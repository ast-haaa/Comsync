# ShiftRelay Honest Failure Log

This log records only **actual issues encountered** during implementation and testing.

---

### 1. Offline `next/font/google` Production Build Failure
- **Phase:** Phase 1
- **What broke:** `next build` failed during `Turbopack` compilation while requesting `Geist` and `Geist Mono` from `https://fonts.googleapis.com`.
- **How discovered:** Running `npm run build` in the offline sandbox environment.
- **Root cause:** `next/font/google` requires outbound HTTPS access at build time, which fails in offline or restricted environments.
- **What was changed:** Installed the official local `geist` npm package and updated [frontend/app/layout.tsx](file:///e:/Majduri/Comsync/frontend/app/layout.tsx) to import `GeistSans` (`geist/font/sans`) and `GeistMono` (`geist/font/mono`).
- **Status:** Resolved. Both offline and online builds succeed.

---

### 2. React 19 ESLint `react-hooks/set-state-in-effect` Error
- **Phase:** Phase 1
- **What broke:** `npm run lint` failed on `SystemHealthPanel.tsx` because calling `setLoading(true)` synchronously inside a helper invoked directly in `useEffect` triggered React 19's `react-hooks/set-state-in-effect` rule.
- **How discovered:** Running `npm run lint`.
- **Root cause:** Calling synchronous `setState` at effect entry causes unnecessary cascading renders under React 19 lint rules.
- **What was changed:** Updated `useEffect` data loaders in [TasksView.tsx](file:///e:/Majduri/Comsync/frontend/components/tasks/TasksView.tsx), [HandoversView.tsx](file:///e:/Majduri/Comsync/frontend/components/handovers/HandoversView.tsx), and [VoiceSessionConsole.tsx](file:///e:/Majduri/Comsync/frontend/components/voice/VoiceSessionConsole.tsx) to execute async fetches with cancellation flags and only update state inside async callbacks.
- **Status:** Resolved (`npm run lint` passes with 0 errors/warnings).

---

### 3. `google-genai` `AsyncSession.receive()` Single-Turn Termination
- **Phase:** Phase 2
- **What broke (caught during SDK source inspection):** Inspecting `google.genai.live.AsyncSession.receive()` in `google-genai==3.11.1` showed that the async iterator explicitly `break`s when `_is_interaction_complete(result.server_content)` becomes true (end of a single model turn).
- **How discovered:** Inspecting `inspect.getsource(live.AsyncSession.receive)` prior to coding `_forward_provider_messages`.
- **Root cause:** SDK design scopes `receive()` to one interaction/turn rather than the full WebSocket lifetime.
- **What was changed:** Wrapped `async for message in live_session.receive():` inside `while not stop_event.is_set():` with a `received_any` guard in [backend/app/agent/voice.py](file:///e:/Majduri/Comsync/backend/app/agent/voice.py).
- **Status:** Resolved and verified via multi-turn mocked WebSocket tests; awaits live multi-turn verification with `GEMINI_API_KEY`.

---

### 4. Partial Substring Collision & Empty-Hint Acceptance in `resolve_task_candidates`
- **Phase:** Phase 5 (Code Audit)
- **What broke:** In `backend/app/services.py`, `resolve_task_candidates` delegated directly to `list_tasks` (`LIKE '%...%'`), which meant searching for `asset_identifier="System 1"` could match both `"System 1"` and `"System 12"` (falsely triggering `ambiguous_reference`), and calling `update_task` with no lookup arguments matched all tasks in the database.
- **How discovered:** Engineering audit of [backend/app/services.py](file:///e:/Majduri/Comsync/backend/app/services.py) and [backend/app/agent/tools.py](file:///e:/Majduri/Comsync/backend/app/agent/tools.py).
- **Root cause:** Reusing broad partial-search queries for targeted update resolution without an exact-asset tie-breaker or required-hint check.
- **What was changed:** Added exact normalized `asset_identifier` matching priority and required at least one of `task_id`, `location`, `asset_identifier`, or `title_query` in `resolve_task_candidates()`.
- **Status:** Resolved and covered by `tests/test_reliability_edge_cases.py`.

---

### 5. Async Microphone Permission Unmount Race & Rapid Proposal Double-Click Risk
- **Phase:** Phase 5 (Code Audit)
- **What broke:** Navigating away while `navigator.mediaDevices.getUserMedia(...)` or `createVoiceSession(...)` was still awaiting resolution could acquire an active `MediaStream` or session after component unmount, and rapid double-clicks on `Confirm` / `Cancel` could race before React re-rendered `executing: true`.
- **How discovered:** Audit of [frontend/hooks/useVoiceSession.ts](file:///e:/Majduri/Comsync/frontend/hooks/useVoiceSession.ts).
- **Root cause:** Missing mount/cancel guards across `await` boundaries and state-only button disablement.
- **What was changed:** Added `mountedRef` post-`await` cleanup checks, a `pagehide` listener calling `cleanupResources()` and `endVoiceSession()`, and synchronous `inFlightProposalIdsRef` tracking in `confirmProposal` / `cancelProposal`.
- **Status:** Resolved (`tsc`, `eslint`, and `next build` pass); real browser tab-switch/refresh behavior awaits live browser verification.

---

### 6. Automated Chrome DevTools Connection Unavailable (`DevToolsActivePort` Missing)
- **Phase:** Phase 4
- **What broke:** `browser` subagent could not inspect rendered pages via `chrome_devtools` MCP (`ENOENT` on `DevToolsActivePort`).
- **How discovered:** Invoking `browser` subagent against `http://localhost:3000`.
- **Root cause:** Chrome remote debugging (`chrome://inspect/#remote-debugging`) is not enabled on the host browser instance.
- **What was changed:** Verified rendered SSR HTML routes over HTTP instead and documented manual/remote-debug browser verification as pending.
- **Status:** Open / Pending user action.

---

### 7. Missing `.env` / `GEMINI_API_KEY` Prevents Live Voice Verification
- **Phases:** Phases 2–5
- **What broke:** Live Gemini Live API connection, model availability (`GEMINI_LIVE_MODEL`), and real spoken Hindi/Hinglish/English microphone round-trips could not be executed before `.env` configuration.
- **How discovered:** Checking `.env` presence and `GET /api/voice/status`.
- **Root cause:** No Google AI Studio `GEMINI_API_KEY` configured during initial phases.
- **What was changed:** Verified missing-key error handling (`missing_api_key`) cleanly prevents crashes; once `.env` was configured with `gemini-2.5-flash-native-audio-preview-12-2025`, ran live API verification probes (`verify_live_models` and multi-turn bidirectional sessions).
- **Status:** Resolved for `.env` / API probe; real hardware microphone testing remains required in the browser.

---

### 8. Gemini Live Dropped Tool Parameter Schemas (`parameters_json_schema` vs Canonical `parameters`)
- **Phase:** Post-Phase 7 Critical Bug Fix (Manual Testing Discovery)
- **What broke:** During real spoken testing, `create_tasks` returned `invalid_arguments`, no `pending_actions` row or `proposal_created` event was generated, no Confirm/Cancel buttons appeared in the UI, and asking `"Yes"` / `"Haan, confirm hai"` looped repeatedly asking confirmation again.
- **How discovered:** Inspecting `google.genai._live_converters._LiveConnectParameters_to_mldev` wire JSON serialization and running a live probe (`gemini-2.5-flash-native-audio-preview-12-2025`), where Gemini called `create_tasks` with hallucinated `{'new_tasks': [{'asset': ..., 'deadline': ...}]}` and `confirm_pending_action` with `{}`.
- **Root cause:** Passing `parameters_json_schema={...}` to `types.FunctionDeclaration` serialized snake_case `"parameters_json_schema"` (or alias `parametersJsonSchema`) rather than canonical `"parameters"`, causing Gemini Live's `BidiGenerateContent` setup to receive empty parameter schemas for all tools.
- **What was changed:** Rebuilt all 6 declarations in [backend/app/agent/tools.py](file:///e:/Majduri/Comsync/backend/app/agent/tools.py) with `types.Schema` passed via `parameters=...`, verified canonical `"parameters"` JSON wire output, and added safe minor alias normalization (`new_tasks` -> `tasks`, `asset` -> `asset_identifier`, `deadline` -> `due_at`).
- **Status:** Resolved and verified by both wire-serialization regression test and live Gemini API probe.

---

### 9. Model Skipping Proposal Staging & `e9bf5ea` `ThinkingConfig(thinking_budget=0)` + Custom VAD Regression (`1011`)
- **Phase:** Post-Phase 7 Bug Fix -> Post-`e9bf5ea` P0 Isolation
- **What broke:**
  1. Initially, vague prompt ordering (`Summarize -> Obtain confirmation -> Execute`) caused Gemini Live to verbally ask `"Should I create...?"` without first calling `create_tasks`, leaving no pending proposal in SQLite.
  2. In `e9bf5ea`, adding `ThinkingConfig(thinking_budget=0)` and aggressive `AutomaticActivityDetection` (`silence_duration_ms=450`, `START_SENSITIVITY_HIGH`, `END_SENSITIVITY_HIGH`) initially lowered text-turn latency in mock/text probes, **but under live microphone PCM streaming it caused a reproducible P0 `1011 Internal error occurred` crash right after `"जी हां"`**, skipped tool calling before verbal confirmation, and triggered mid-sentence turn stalls.
- **How discovered:** Systematic live 16 kHz PCM audio ablation (`Tests A, B-Min, B1–B7`):
  - `B4_only_think0` (`ThinkingConfig(thinking_budget=0)` alone) skipped `create_tasks` on Turn 1 and crashed with `APIError: 1011` on Turn 2 (`"जी हां"`).
  - `B5_only_custom_vad` (`AutomaticActivityDetection` alone) stalled Turn 1 completion after `create_tasks`.
  - `B7_only_unpaused_unlocked` (continuing unpaused/unlocked `send_realtime_input(audio=...)` during `tool_call` -> `send_tool_response`) also triggered `APIError: 1011` even with default config.
  - `B3` (omitting `thinking_budget=0` and custom VAD, pausing `send_realtime_input` during pending tool calls, serializing writes with `asyncio.Lock`, and avoiding `send_client_content` interleaving during realtime audio) passed cleanly across Turn 1 (`create_tasks` for 3 assets) and Turn 2 (`"जी हां"` -> `confirm_pending_action` -> 3 SQLite tasks).
- **Root cause:** Per `google-genai` SDK docs and live behavior on `gemini-2.5-flash-native-audio-preview-12-2025`, Gemini Live native audio defaults to minimal thinking (`thinking_level` rather than `thinking_budget=0`), requires `send_realtime_input` to pause while `tool_call` awaits `send_tool_response`, and warns against interleaving `send_client_content` with `send_realtime_input`.
- **What was changed:** Removed `thinking_config=ThinkingConfig(thinking_budget=0)` and aggressive `AutomaticActivityDetection` from [backend/app/agent/voice.py](file:///e:/Majduri/Comsync/backend/app/agent/voice.py); added `provider_write_lock` (`asyncio.Lock`) and `audio_send_allowed` gating to drop/pause mic frames while `tool_call` executes; routed realtime backend notes via `send_realtime_input(text=...)` instead of `send_client_content` when `realtime_audio_active=True`; and enforced `no_pending_proposal` validation in [tools.py](file:///e:/Majduri/Comsync/backend/app/agent/tools.py).
- **Status:** Resolved in backend and verified via live PCM audio ablation (`B3`).

---

### 10. Confirmation Loop, Turn-Sequence Reset on Reused Proposals, and Mid-Speech Injection Race
- **Phase:** Post-Phase 7 Critical Bug Fix
- **What broke:** Spoken English/Hindi/Hinglish confirmations (`"Yes"`, `"Haan"`, `"Haan, confirm hai"`, `"Haan, kar do"`) could trigger repeated prompts or concurrent execution if Gemini did not invoke `confirm_pending_action` immediately, reusing an identical proposal reset `proposal_turn_seq`, and injecting `send_client_content(..., turn_complete=True)` right when `input_transcription(finished=True)` fired risked colliding with an active Gemini speech response.
- **How discovered:** Auditing [tools.py](file:///e:/Majduri/Comsync/backend/app/agent/tools.py), [voice.py](file:///e:/Majduri/Comsync/backend/app/agent/voice.py), and WebSocket integration tests.
- **Root cause:** Lack of deterministic multilingual confirmation intent execution synced with `asyncio.Lock`; `ctx.record_proposal` unconditionally resetting `proposal_turn_seq`; and eager `send_client_content` emission on speech transcription turns. Also uncovered an edge-triggered `asyncio.Event` race in test helper `ScriptedToolLiveSession`.
- **What was changed:** Added `match_confirmation_intent()` covering English/Hindi/Hinglish confirmation/cancellation/hedge phrases, fixed `record_proposal(..., is_new=...)`, added per-session `asyncio.Lock` around deterministic confirmation execution + `proposal_executing`/`proposal_resolved`/`proposal_failed` WebSocket events, deferred speech confirmation context notes until `turn_complete` unless already consumed by `confirm_pending_action`, routed realtime notes through `send_realtime_input(text=...)` instead of `send_client_content`, and switched `ScriptedToolLiveSession` to `asyncio.Queue`.
- **Status:** Resolved and covered by automated regression tests; live browser voice confirmation needs manual hardware verification.

---

### 11. Speaker-to-Mic Acoustic Feedback, Premature `Listening` Status, & Waveform Re-Renders
- **Phase:** Post-Phase 7 Critical Bug Fix
- **What broke:** When backend `turn_complete` fired while browser Web Audio chunks were still queued in `AudioContext`, the UI transitioned immediately from `Speaking` to `Listening`, allowing speaker playback to bleed back into the microphone and cause continuous self-responses; `setAudioLevel` also fired every animation/worklet frame.
- **How discovered:** Code-path trace of [frontend/hooks/useVoiceSession.ts](file:///e:/Majduri/Comsync/frontend/hooks/useVoiceSession.ts) and [backend/app/agent/voice.py](file:///e:/Majduri/Comsync/backend/app/agent/voice.py).
- **Root cause:** Unsynchronized backend `turn_complete` vs browser Web Audio buffer duration (`activeSourcesRef`), absence of an acoustic echo gate / post-playback cooldown during microphone capture, overwriting `awaiting_confirmation` with `listening` on `turn_complete`, and unthrottled meter state updates.
- **What was changed:** Preserved `awaiting_confirmation` across `turn_complete` and `interrupted` when a pending proposal exists in [voice.py](file:///e:/Majduri/Comsync/backend/app/agent/voice.py); deferred post-playback status changes in [useVoiceSession.ts](file:///e:/Majduri/Comsync/frontend/hooks/useVoiceSession.ts) until `activeSourcesRef` drains; added a `380ms` post-playback acoustic cooldown and threshold gate (`micLevel >= 0.08` for 2 consecutive chunks required for barge-in during playback); throttled quantized waveform level updates (~55ms); and added `proposal_executing` / `proposal_failed` UI handling in [VoiceSessionConsole.tsx](file:///e:/Majduri/Comsync/frontend/components/voice/VoiceSessionConsole.tsx).
- **Status:** Resolved in code (`tsc`, `eslint`, `next build` pass); real microphone/speaker acoustic behavior must be verified manually with browser audio hardware.

---

### 12. Unretrieved `asyncio` Task Exceptions, Devanagari Chandrabindu Mismatch, & Recovery
- **Phase:** Post-`e9bf5ea` P0 Bug Fix
- **What broke:**
  1. When Gemini Live dropped with `1011`, backend logs emitted `asyncio: Task exception was never retrieved` alongside line 856 (`handle_voice_websocket`).
  2. Spoken Hindi Devanagari `"हाँ, कर दो"` (`U+0901` chandrabindu `ँ`) returned `"none"` in `match_confirmation_intent()` because `CONFIRM_PHRASES` only listed anusvara (`हां`, `U+0902` `ं`); short `"जी हां"` was also observed in live ASR as `'જીહા'`.
  3. Mid-session disconnects needed bounded recovery without dropping or replaying SQLite state.
- **How discovered:** Inspecting `for task in done:` loop in [voice.py](file:///e:/Majduri/Comsync/backend/app/agent/voice.py) and testing Devanagari strings directly against `match_confirmation_intent()`.
- **Root cause:** Raising inside `for task in done: raise exc` exited the loop before draining `.exception()` on the second finished task (`client_task` / `provider_task`) when both errored in the same `asyncio.wait` tick; Unicode `ँ` vs `ं` lacked normalization.
- **What was changed:** Updated [voice.py](file:///e:/Majduri/Comsync/backend/app/agent/voice.py) to inspect and drain every completed/cancelled task exception before raising, ensure `stop_event` immediately halts audio forwarding, add structured diagnostic events (`provider_connected`, `user_turn_complete`, `tool_call_received`, `proposal_created`, `confirmation_received`, `confirmation_executed`, `provider_closed`), and add `MAX_PROVIDER_RECONNECTS = 1` preserving SQLite `pending_actions` without replaying confirmed writes. Normalized `NFC` and `ँ` -> `ं` in [tools.py](file:///e:/Majduri/Comsync/backend/app/agent/tools.py).
- **Status:** Resolved and covered by automated regression tests.

---

### 13. Brief `"ha"` / `"हाँ।"` Confirmations Missed by Default VAD, Hindi Bias on English Turns, & Unfinalized User Transcripts
- **Phase:** Post-Phase 7 UI Refinement, Spoken Confirmation & Multilingual Adaptation Fix
- **What broke:**
  1. During live manual voice usage, brief single-syllable confirmations like `"ha"` failed to confirm cleanly and caused Relay to re-ask confirmation, while live English sessions frequently triggered Hindi/Hinglish replies from Relay.
  2. Live `gemini-3.1-flash-live-preview` probe revealed `input_transcription` emits `finished=None` on every turn, leaving UI user transcript bubbles stuck in the `"live"` state and allowing trailing/duplicate bubble entries if finalized only via `status: speaking`.
  3. Live tests running against `.env` initially picked up `gemini-2.5-flash-native-audio-preview-12-2025` (from the host `.env` file), which stalled silently on Turn 2 (`EN-Confirm-Yes`) after `create_tasks` returned.
  4. Testing an ultra-short `400ms` synthesized `"हाँ।"` clip on `gemini-3.1-flash-live-preview` with default server VAD produced zero `START_OF_SPEECH` detection (`TimeoutError` over 40s), while `SPEECH_CHUNKS_FOR_TURN = 2` (`100ms` @ `300` RMS) + browser `380ms` acoustic cooldown risked dropping soft single-syllable responses before `confirm_pending_action` validation.
  5. On the UI, Handovers previously listed urgent tasks inside both `Urgent Issues` and `Pending Work` (duplicate rows) and exposed `prop_*` / `create_tasks` / `#id` technical labels across Conversation and Handover views.
- **How discovered:** Live PCM audio WebSocket verification (`verify_language_and_ha.py` comparing `2.5` vs `3.1` and testing `0.40s` `"हाँ।"` / `0.76s` `"Yes."`), inspecting `useVoiceSession.ts`, `voice.py`, and UI screenshots/renders.
- **Root cause:** Prompt `Execution Rules` embedded Hindi sample phrases (`'Haan, confirm hai'`, `'Kar do'`, `'Bana do'`) without explicit dynamic language matching; default `StartSensitivity` missed ultra-short `400ms` `"हाँ।"`; `voice.py` lacked a dedicated `transcript_finalize` event when a tool call or assistant reply began after unfinished `input_transcription`.
- **What was changed:**
  - Updated [backend/app/agent/system_prompt.txt](file:///e:/Majduri/Comsync/backend/app/agent/system_prompt.txt), [backend/app/agent/tools.py](file:///e:/Majduri/Comsync/backend/app/agent/tools.py), and [backend/app/agent/voice.py](file:///e:/Majduri/Comsync/backend/app/agent/voice.py) with explicit `Language Adaptation Rules` (match English -> English, natural conversational Hindi without Sanskritized phrases, Hinglish -> Hinglish, immediate explicit switches such as `"Please speak in English."`, preserve active language on short turns, never ask permission before calling `create_tasks`/`update_task`/`generate_handover`).
  - Added `automatic_activity_detection=types.AutomaticActivityDetection(start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_HIGH)` (leaving `silence_duration_ms` and `end_of_speech_sensitivity` unset) plus `SPEECH_CHUNKS_FOR_TURN = 1` (`SPEECH_RMS_THRESHOLD = 220.0`), browser `150ms` tail cooldown in [useVoiceSession.ts](file:///e:/Majduri/Comsync/frontend/hooks/useVoiceSession.ts), expanded Devanagari/Hinglish phrase variants (`"हा"`, `"हाँ।"`, `"जी हाँ।"`, `"कर दो।"`, `"haa"`) in `CONFIRM_PHRASES`, and added `transcript_finalize` events + UI deduplication.
  - Redesigned [VoiceSessionConsole.tsx](file:///e:/Majduri/Comsync/frontend/components/voice/VoiceSessionConsole.tsx), [TasksView.tsx](file:///e:/Majduri/Comsync/frontend/components/tasks/TasksView.tsx), and [HandoversView.tsx](file:///e:/Majduri/Comsync/frontend/components/handovers/HandoversView.tsx) with an inline Confirmation Card inside Conversation (`Confirm & save`, `Saving...`, `Task saved`, `Retry save`), hidden diagnostics popover, removed raw `prop_*`/`create_tasks` clutter, and deduplicated urgent-vs-pending tasks in Handovers.
- **Status:** Backend fixes verified (`31/31` pytest tests + live `gemini-3.1-flash-live-preview` 3-session English/Hindi/switch PCM audio run `task-1274`); `tsc`, `eslint`, and `next build` pass. Live hardware microphone testing and live Chrome remote-debug inspection (`chrome://inspect/#remote-debugging` not enabled on host Chrome; Python `playwright` not installed) remain pending user verification; **host `.env` must be updated by user to `GEMINI_LIVE_MODEL=gemini-3.1-flash-live-preview`**.
