# ShiftRelay Submission Note

## 1. Who It Is For and Why I Picked This Use Case

ShiftRelay is designed for small operational teams—starting with college computer lab assistants and support staff—who pass pending issues, equipment faults, and deadlines across shift changes. Currently, handovers happen through quick verbal chats, paper registers, or scattered WhatsApp messages, so unresolved issues and updated statuses easily get lost. I picked a voice-first workflow because outgoing staff rarely want to fill out structured issue forms at the end of a shift, whereas speaking naturally in English, Hindi, or Hinglish lets an agent clarify missing details, confirm proposed records, and persist real database tasks that the incoming shift can query in a fresh session.

## 2. What Broke and What I Did About It

- **Offline Font Build Failure:** `next build` failed inside the restricted environment when `next/font/google` tried fetching Geist from Google Fonts. I replaced it with the self-hosted `geist` npm package (`geist/font/sans` and `geist/font/mono`) so production builds run cleanly offline.
- **React 19 Effect Lint Error:** `npm run lint` flagged synchronous `setLoading(true)` inside `useEffect` (`react-hooks/set-state-in-effect`). I refactored data fetching in the frontend views to run inside async callbacks with cancellation guards.
- **Single-Turn Live Receive Exit:** Inspecting `google-genai==3.11.1` source (`AsyncSession.receive()`) showed the iterator exits at the end of each model turn (`_is_interaction_complete`). I wrapped `session.receive()` in a controlled `while not stop_event.is_set()` loop so multi-turn conversations stay open across tool calls.
- **Substring Asset Collision & Missing Hints:** Code audit caught that `resolve_task_candidates()` delegated directly to partial `LIKE` matching (`System 1` matching `System 12`) and allowed updates with zero lookup hints. I added exact normalized asset matching priority and required at least one identifier.
- **Async Mic Unmount Race & Rapid Confirm Clicks:** Added post-`await` mount checks after `getUserMedia` / session creation, `pagehide` resource teardown, and synchronous in-flight proposal tracking to prevent leaked mic tracks or duplicate confirm requests.
- **Gemini Live Wire Schema, `thinking_budget=0` Regression, & Audio Concurrency:** Post-implementation voice testing revealed that `parameters_json_schema` dropped tool parameters on wire setup (preventing proposal UI controls), and subsequently `ThinkingConfig(thinking_budget=0)` plus unpaused `send_realtime_input(audio=...)` during `tool_call` execution triggered WebSocket `1011 Internal error occurred` disconnects on `"जी हां"`. Through 3 isolated live-audio tests, I rebuilt schemas using canonical `types.Schema`, removed incompatible `thinking_budget=0` / aggressive custom VAD, gated audio transmission while tools execute with an `asyncio.Lock`, added Unicode normalization for Hindi Devanagari confirmations, and drained all `asyncio.wait` task exceptions cleanly.
- **Pending Browser & External Validation:** Hardware microphone/speaker validation in Chrome and unscripted external user testing (`docs/real-user-testing.md`) remain explicitly marked `PENDING`.

## 3. What the Other Person Said or Did When They Tried It

**Status: `PENDING` — Real-user validation has not yet been completed.**

*(A clean database reset utility `backend/scripts/manage_db.py` and an unscripted observation protocol `docs/real-user-testing.md` are prepared. Genuine observations, quotes, and any usability fixes from the external tester session will be recorded here once the test is completed.)*

## 4. What I Would Build Next With One More Week

- Verify and tune live Hindi/Hinglish voice latency, VAD sensitivity, and barge-in edge cases using real user audio sessions.
- Add authentication and configurable location/team workspaces so multiple labs or hostel/shop teams stay isolated.
- Move persistence from SQLite to PostgreSQL for concurrent multi-shift writes.
- Add session resumption (`session_resumption`) for flaky Wi-Fi and optional webhook/email notifications to maintenance teams.

## 5. Tools and AI Systems Used

- **Backend:** Python 3.12, FastAPI, Uvicorn, Pydantic v2, SQLite (`sqlite3`), `tzdata`, Pytest, `httpx`
- **Frontend:** Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS v4, Lucide React, Web Audio API (`AudioWorklet`)
- **Voice AI & SDK:** Google Gemini Live API via `google-genai` Python SDK (`v1beta`)
- **AI Coding Assistant:** Google Antigravity
