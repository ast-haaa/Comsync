# ShiftRelay

**Nothing gets lost between shifts.**

A multilingual voice-first operational handover agent (**Relay**) that turns spoken shift handovers into validated, persistent tasks and helps the incoming employee pick up exactly where the previous employee left off.

---

## The Problem

Small operational teams—such as college computer labs, technical support desks, hostels, or shops—frequently pass operational context through verbal chats, paper registers, or scattered WhatsApp messages. Maintenance issues are forgotten, deadlines slip, ownership gets blurred, and incoming staff spend time reconstructing what already happened or what was already fixed.

## Why Voice Is the Right Interface

At the end of a shift, staff rarely want to fill out multi-field maintenance forms while locking up or handling active equipment. Speaking naturally in English, Hindi, or Hinglish lets an employee report multiple issues in seconds while Relay extracts structured details, asks one targeted follow-up question at a time, handles mid-sentence corrections, and confirms before committing persistent database records.

---

## Core Workflows

1. **Outgoing Shift:** An employee speaks naturally about pending issues, locations/assets, actions taken, and deadlines. Relay clarifies missing details, handles corrections (e.g., switching an asset ID or deadline), presents structured proposed tasks for confirmation, persists them to SQLite with real task IDs, and optionally generates a handover snapshot.
2. **Incoming Shift:** A different employee starts a completely separate session and asks what needs attention. Relay queries SQLite (`list_tasks` / `get_last_handover`) without relying on memory from the previous conversation, briefs priorities, and updates task status through voice after confirmation.
3. **Corrections & Ambiguity:** When multiple tasks match a spoken reference or a deadline lacks a specific time, backend validation surfaces structured candidates or asks for clarification instead of guessing or creating duplicates.

---

## Implemented vs. Pending Verification

### Implemented Functionality
- **Full-duplex Voice WebSocket (`WS /ws/voice/{session_id}`):** Streams `16 kHz` 16-bit PCM microphone audio to Google Gemini Live API (`google-genai==3.11.1`) and plays `24 kHz` PCM responses with real-time `AudioWorklet` resampling, barge-in queue cancellation, mute/end controls, and an accessibility text fallback.
- **Five Operational Agent Tools + Turn-Gated Confirmation (`backend/app/agent/tools.py`):** `create_tasks`, `list_tasks`, `update_task`, `generate_handover`, `get_last_handover`, plus turn-gated `confirm_pending_action` paired with UI **Confirm** / **Cancel** REST buttons.
- **SQLite Persistence (`backend/app/services.py`):** Shared transactional logic for `tasks`, `handovers`, `sessions`, and `pending_actions` (atomic `BEGIN IMMEDIATE` confirmation, repeated-confirmation idempotency, active duplicate checks, and live-vs-snapshot diffs).
- **Strictly Monochromatic All-Black UI (`frontend/`):** Three pages (**Live Session**, **Tasks**, **Handovers**) using `#080808`–`#F5F5F5` grayscale tokens, live audio-reactive waveform, search/status/priority filters, task detail editing (`PATCH /api/tasks/{id}`), and expandable handover history with plain-text copy/download.
- **Clean DB Utility (`backend/scripts/manage_db.py`):** Reset database before user testing (`reset`), inspect real vs. synthetic demo counts (`status`), or load optional synthetic lab records (`seed-demo`).

### Pending / Unverified Functionality
- **Real Browser Microphone & Speaker Hardware Round-Trip:** Live Gemini Live audio WebSocket streaming, Hindi/English tool calling (`"जी हां"`, `"Yes"`), and 3 consecutive cross-session SQLite handovers have been verified end-to-end against real `uvicorn` + `gemini-3.1-flash-live-preview`; interactive physical microphone hardware testing (`getUserMedia` + laptop echo gate) in Chrome awaits user re-test.
- **Chrome DevTools Visual Audit:** Automated Chrome DevTools inspection could not attach (`DevToolsActivePort` disabled on host Chrome); SSR routes and builds were verified instead.
- **Real-User Validation:** Prepared in [docs/real-user-testing.md](file:///e:/Majduri/Comsync/docs/real-user-testing.md) and marked `PENDING` until an external user completes testing.
- **Cloud Deployment:** Not deployed to remote hosting; documented below with local demo setup.

---

## Architecture

```mermaid
flowchart TD
    A[Outgoing Employee] --> C[Browser Voice Interface]
    B[Incoming Employee] --> C

    C <-->|16kHz / 24kHz PCM and JSON Events WS| D[FastAPI Backend]
    D <-->|BidiGenerateContent WS| E[Gemini Live API]

    E -->|Function Calls| F[Agent Tool Dispatcher]
    F --> G[Validation and Business Logic]
    G <--> H[(SQLite Database)]

    G -->|Actual Tool Results| F
    F --> E

    G --> I[Tasks and Handovers UI]
```

---

## Technology Stack

- **Frontend:** Next.js 16 (App Router), TypeScript, Tailwind CSS v4, Lucide React, local `geist` font package, Web Audio API (`AudioWorklet`)
- **Backend:** Python 3.12, FastAPI, Uvicorn, Pydantic v2, SQLite (`sqlite3`), `tzdata`, Pytest
- **Voice AI:** Google Gemini Live API (`google-genai==3.11.1`)

---

## Agent Tools & Endpoints

| Tool | Purpose | Confirmation Required |
| :--- | :--- | :--- |
| `create_tasks` | Validate tasks, check active duplicates, propose tasks | Yes (`pending_actions`) |
| `list_tasks` | Query SQLite tasks by status, location, priority, asset, or keyword | No (read-only) |
| `update_task` | Resolve target task (flagging ambiguity), validate update, propose patch | Yes (`pending_actions`) |
| `generate_handover` | Ground handover snapshot in live SQLite tasks and propose save | Yes (`pending_actions`) |
| `get_last_handover` | Retrieve latest snapshot plus live task state changes since handover | No (read-only) |
| `confirm_pending_action` | Execute/cancel a pending proposal strictly after a subsequent user turn | User turn required |

REST & WebSocket routes (`backend/app/main.py`):
`GET /health`, `GET /api/voice/status`, `POST /api/sessions`, `POST /api/sessions/{id}/end`, `GET /api/tasks`, `GET /api/tasks/{id}`, `PATCH /api/tasks/{id}`, `GET /api/handovers`, `GET /api/handovers/latest`, `GET /api/handovers/{id}`, `POST /api/proposals/{id}/confirm`, `POST /api/proposals/{id}/cancel`, `WS /ws/voice/{session_id}`.

---

## Local Setup (Windows PowerShell)

### 1. Environment Variables

Copy `.env.example` to `.env` in the repository root and set `GEMINI_API_KEY` from Google AI Studio (`https://aistudio.google.com/apikey`):

```powershell
Copy-Item .env.example .env
```

| Variable | Default / Purpose |
| :--- | :--- |
| `GEMINI_API_KEY` | Google AI Studio API key (kept backend-only) |
| `GEMINI_LIVE_MODEL` | `gemini-3.1-flash-live-preview` (configurable; recommended over `2.5-flash-native-audio-preview-12-2025` for tool-call stability) |
| `GEMINI_API_VERSION` | `v1beta` (required for Gemini Live API) |
| `GEMINI_VOICE_NAME` | `Kore` (prebuilt Gemini Live voice) |
| `DATABASE_URL` | `sqlite:///./shiftrelay.db` |
| `APP_TIMEZONE` | `Asia/Kolkata` |
| `ALLOWED_ORIGINS` | `http://localhost:3000` |
| `LOG_LEVEL` | `INFO` |
| `NEXT_PUBLIC_API_BASE_URL` | `http://localhost:8000` |
| `NEXT_PUBLIC_WS_BASE_URL` | `ws://localhost:8000` |

### 2. Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Optional database utilities:

```powershell
# Clean database before user testing
.\.venv\Scripts\python.exe scripts\manage_db.py reset

# Inspect real vs. synthetic demo record counts
.\.venv\Scripts\python.exe scripts\manage_db.py status

# Load optional synthetic college-lab demo records (is_demo=True)
.\.venv\Scripts\python.exe scripts\manage_db.py seed-demo
```

Verify Gemini Live model availability once `GEMINI_API_KEY` is set:

```powershell
Invoke-RestMethod "http://localhost:8000/api/voice/status?verify=true"
```

### 3. Frontend

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000` (and `http://localhost:8000/docs` for Swagger API docs).

---

## Testing Commands

```powershell
# Backend automated test suite (28 tests)
cd backend
.\.venv\Scripts\python.exe -m pytest -v

# Frontend type check, lint, and production build
cd frontend
npx tsc --noEmit
npm run lint
npm run build
```

See [docs/testing.md](file:///e:/Majduri/Comsync/docs/testing.md), [docs/failure-log.md](file:///e:/Majduri/Comsync/docs/failure-log.md), [docs/real-user-testing.md](file:///e:/Majduri/Comsync/docs/real-user-testing.md), [docs/submission-note.md](file:///e:/Majduri/Comsync/docs/submission-note.md), and [docs/technical-walkthrough.md](file:///e:/Majduri/Comsync/docs/technical-walkthrough.md).

---

## Deployment Instructions (Not Yet Deployed)

ShiftRelay has **not** been deployed to a live cloud URL yet; the recommended minimal deployment split is:
1. **Backend (`FastAPI` + persistent WebSockets):** Deploy `backend/` to a container/VM host supporting long-lived WebSocket connections and persistent disk volume (e.g., Render, Railway, or Fly.io)—do **not** deploy `WS /ws/voice/{session_id}` on stateless serverless functions that terminate WebSockets. Mount persistent storage for `DATABASE_URL` (otherwise SQLite resets on container restarts). Expose HTTPS/WSS and set `ALLOWED_ORIGINS` to your frontend domain. Verify health via `GET /health`.
2. **Frontend (`Next.js`):** Deploy `frontend/` on Vercel over HTTPS (required by browsers for `navigator.mediaDevices.getUserMedia`) with `NEXT_PUBLIC_API_BASE_URL=https://<backend-host>` and `NEXT_PUBLIC_WS_BASE_URL=wss://<backend-host>`.

---

## Known Limitations

- Live voice stability depends on upstream model behavior: `gemini-2.5-flash-native-audio-preview-12-2025` can experience intermittent preview tool-response stalls (or `1011` closes if `thinking_budget=0` is forced); `gemini-3.1-flash-live-preview` passed 3 consecutive multi-turn audio WebSocket sessions reliably and is now the recommended default. Physical laptop speaker-to-mic echo gating still requires browser hardware validation.
- SQLite is single-node; concurrent writes across many simultaneous shifts would require PostgreSQL.
- No authentication or workspace multi-tenancy (uses simple demonstration session identity).
- Spoken confirmation gates combine multilingual intent matching (`Yes`, `Confirm`, `Haan`, `Haan, confirm hai`, `Kar do`, `Bana do`, `Theek hai, kar do`) with turn ordering; UI **Confirm** / **Cancel** buttons remain available on every pending proposal.

## Deliberately Excluded Features

- User authentication, registration, and multi-organization isolation
- Role-based access control, payments, or analytics dashboards/charts
- RAG / vector databases, multi-agent orchestration, or LangChain/LangGraph
- Telephony, WhatsApp/email alerts, or external ticketing integrations

## Future Improvements

- Verify and tune Hindi/Hinglish live transcription and interruption thresholds with real user recordings.
- Migrate SQLite to PostgreSQL for concurrent multi-team usage.
- Add authentication, role/location scoping, and webhook integrations to existing ticketing tools.
- Add session resumption tokens (`session_resumption`) to recover seamlessly from mobile WebSocket drops.
