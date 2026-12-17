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
- **What broke:** Live Gemini Live API connection, model availability (`GEMINI_LIVE_MODEL`), and real spoken Hindi/Hinglish/English microphone round-trips could not be executed.
- **How discovered:** Checking `.env` presence and `GET /api/voice/status`.
- **Root cause:** No Google AI Studio `GEMINI_API_KEY` configured in the workspace yet.
- **What was changed:** Verified missing-key error handling (`missing_api_key`) cleanly prevents crashes and surfaces clear instructions in UI and logs.
- **Status:** Open / Pending user credentials and live microphone test (if Gemini Live API encounters account/quota/model issues once keyed, the documented turn-based fallback will be activated).
