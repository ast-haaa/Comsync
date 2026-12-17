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

### 9. High Voice Turn Latency (`thinking_budget` Default) & Model Skipping Proposal Staging
- **Phase:** Post-Phase 7 Critical Bug Fix (Manual Testing Discovery)
- **What broke:** Subsequent conversational turns slowed significantly (`first_evt=1.88–2.14s`, full turn completion `10.42–17.94s`, and up to `21.67s` when generating verbose markdown blocks). On some turns Gemini verbally asked `"Should I save...?"` without first calling `create_tasks`, leaving no pending proposal in SQLite and causing later confirmation attempts to fail or hallucinate IDs (`prop_ses_*`). One live probe run (`task-606`) also encountered an intermittent upstream Gemini preview error (`1011 Internal error occurred`).
- **How discovered:** Timing multi-turn turns directly against `gemini-2.5-flash-native-audio-preview-12-2025` via `live_probe.py`.
- **Root cause:** (a) Default model thinking was unconstrained on a latency-sensitive native-audio model, and `realtime_input_config.automatic_activity_detection` was unconfigured; (b) `system_prompt.txt` listed `"7. Summarize -> 8. Obtain confirmation -> 9. Execute"` without clarifying that `create_tasks`/`update_task`/`generate_handover` must run **before** asking confirmation; (c) `confirm_pending_action` checked `can_spoken_confirm` before verifying whether `proposal_id` existed.
- **What was changed:** Configured `ThinkingConfig(thinking_budget=0)` and `AutomaticActivityDetection` (`silence_duration_ms=450`, `prefix_padding_ms=160`, high start/end sensitivity) in [backend/app/agent/voice.py](file:///e:/Majduri/Comsync/backend/app/agent/voice.py); updated [system_prompt.txt](file:///e:/Majduri/Comsync/backend/app/agent/system_prompt.txt) and `build_session_instruction` to require plain spoken sentences (no markdown) and mandatory proposal tool calls before asking; updated `confirm_pending_action` in [tools.py](file:///e:/Majduri/Comsync/backend/app/agent/tools.py) to return `no_pending_proposal` clearly when no proposal exists.
- **Status:** Latency & proposal staging resolved (live probe `first_evt` reduced to `0.40–1.10s`, tool execution `0.40–2.96s`); intermittent upstream `1011` internal errors on the Google `-preview-12-2025` model remain a provider-side limitation surfaced cleanly via error classification.

---

### 10. Confirmation Loop, Turn-Sequence Reset on Reused Proposals, and Mid-Speech Injection Race
- **Phase:** Post-Phase 7 Critical Bug Fix
- **What broke:** Spoken English/Hindi/Hinglish confirmations (`"Yes"`, `"Haan"`, `"Haan, confirm hai"`, `"Haan, kar do"`) could trigger repeated prompts or concurrent execution if Gemini did not invoke `confirm_pending_action` immediately, reusing an identical proposal reset `proposal_turn_seq`, and injecting `send_client_content(..., turn_complete=True)` right when `input_transcription(finished=True)` fired risked colliding with an active Gemini speech response.
- **How discovered:** Auditing [tools.py](file:///e:/Majduri/Comsync/backend/app/agent/tools.py), [voice.py](file:///e:/Majduri/Comsync/backend/app/agent/voice.py), and WebSocket integration tests.
- **Root cause:** Lack of deterministic multilingual confirmation intent execution synced with `asyncio.Lock`; `ctx.record_proposal` unconditionally resetting `proposal_turn_seq`; and eager `send_client_content` emission on speech transcription turns. Also uncovered an edge-triggered `asyncio.Event` race in test helper `ScriptedToolLiveSession`.
- **What was changed:** Added `match_confirmation_intent()` covering English/Hindi/Hinglish confirmation/cancellation/hedge phrases, fixed `record_proposal(..., is_new=...)`, added per-session `asyncio.Lock` around deterministic confirmation execution + `proposal_executing`/`proposal_resolved`/`proposal_failed` WebSocket events, deferred speech confirmation context notes until `turn_complete` unless already consumed by `confirm_pending_action`, and switched `ScriptedToolLiveSession` to `asyncio.Queue`.
- **Status:** Resolved and covered by automated regression tests; live browser voice confirmation needs manual user verification.

---

### 11. Speaker-to-Mic Acoustic Feedback, Premature `Listening` Status, & Waveform Re-Renders
- **Phase:** Post-Phase 7 Critical Bug Fix
- **What broke:** When backend `turn_complete` fired while browser Web Audio chunks were still queued in `AudioContext`, the UI transitioned immediately from `Speaking` to `Listening`, allowing speaker playback to bleed back into the microphone and cause continuous self-responses; `setAudioLevel` also fired every animation/worklet frame.
- **How discovered:** Code-path trace of [frontend/hooks/useVoiceSession.ts](file:///e:/Majduri/Comsync/frontend/hooks/useVoiceSession.ts) and [backend/app/agent/voice.py](file:///e:/Majduri/Comsync/backend/app/agent/voice.py).
- **Root cause:** Unsynchronized backend `turn_complete` vs browser Web Audio buffer duration (`activeSourcesRef`), absence of an acoustic echo gate / post-playback cooldown during microphone capture, overwriting `awaiting_confirmation` with `listening` on `turn_complete`, and unthrottled meter state updates.
- **What was changed:** Preserved `awaiting_confirmation` across `turn_complete` and `interrupted` when a pending proposal exists in [voice.py](file:///e:/Majduri/Comsync/backend/app/agent/voice.py); deferred post-playback status changes in [useVoiceSession.ts](file:///e:/Majduri/Comsync/frontend/hooks/useVoiceSession.ts) until `activeSourcesRef` drains; added a `380ms` post-playback acoustic cooldown and threshold gate (`micLevel >= 0.08` for 2 consecutive chunks required for barge-in during playback); throttled quantized waveform level updates (~55ms); and added `proposal_executing` / `proposal_failed` UI handling in [VoiceSessionConsole.tsx](file:///e:/Majduri/Comsync/frontend/components/voice/VoiceSessionConsole.tsx).
- **Status:** Resolved in code (`tsc`, `eslint`, `next build` pass); real microphone/speaker acoustic behavior must be verified manually with browser audio hardware.
