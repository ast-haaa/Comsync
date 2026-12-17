# ShiftRelay

**Nothing gets lost between shifts.**

A voice-first operational handover agent (**Relay**) that turns spoken operational handovers into structured, persistent tasks and helps the next employee pick up where the previous shift left off.

> **Current Status:** Phase 3 (Agent Tools & Persistent Handover) — Full tool execution (`create_tasks`, `list_tasks`, `update_task`, `generate_handover`, `get_last_handover`), backend confirmation gate, SQLite persistence across sessions, and REST endpoints. Phase 4 will refine the full all-black UI/UX for Tasks and Handovers.

## The Problem

Small operational teams (such as college computer labs) often handle shift handovers through verbal chats, paper registers, or scattered messages. Pending maintenance issues, deadlines, and resolved vs. unresolved work easily get lost between shifts.

## Architecture

```mermaid
flowchart TD
    A[Outgoing Employee] --> C[Browser Voice Interface]
    B[Incoming Employee] --> C

    C <-->|16kHz / 24kHz PCM & Events WS| D[FastAPI Backend]
    D <-->|BidiGenerateContent WS| E[Gemini Live API]

    E -->|Function Calls| F[Agent Tool Dispatcher]
    F --> G[Validation and Business Logic]
    G <--> H[(SQLite Database)]

    G -->|Actual Tool Results| F
    F --> E

    G --> I[Tasks and Handovers UI]
```

## Technology Stack

- **Frontend:** Next.js 16 (App Router), TypeScript, Tailwind CSS v4, Lucide React, Web Audio API (`AudioWorklet`)
- **Backend:** Python 3.12, FastAPI, Uvicorn, Pydantic v2, SQLite (`sqlite3`), Pytest
- **Voice AI:** Google Gemini Live API (`google-genai==3.11.1`, `16 kHz` PCM input, `24 kHz` PCM output)

## Agent Tools & Endpoints

- **Agent Tools (`backend/app/agent/tools.py`):** `create_tasks`, `list_tasks`, `update_task`, `generate_handover`, `get_last_handover`, plus turn-gated `confirm_pending_action`
- **REST & WebSocket Endpoints (`backend/app/main.py`):**
  - `GET /health`, `GET /api/voice/status`
  - `POST /api/sessions`, `POST /api/sessions/{id}/end`
  - `GET /api/tasks`, `GET /api/tasks/{id}`, `PATCH /api/tasks/{id}`
  - `GET /api/handovers`, `GET /api/handovers/latest`, `GET /api/handovers/{id}`
  - `POST /api/proposals/{id}/confirm`, `POST /api/proposals/{id}/cancel`
  - `WS /ws/voice/{session_id}`

## Local Setup (Windows PowerShell)

### 1. Environment Variables

Copy `.env.example` to `.env` in the repository root and add your `GEMINI_API_KEY` from Google AI Studio (`https://aistudio.google.com/apikey`):

```powershell
Copy-Item .env.example .env
```

### 2. Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Run backend tests:

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

### 3. Frontend

```powershell
cd frontend
npm install
npm run dev
```

Verify lint and production build:

```powershell
cd frontend
npm run lint
npm run build
```

## Deliberately Excluded Features

- User authentication / multi-organization isolation
- Analytics dashboards, charts, or RAG pipelines
- Telephony, WhatsApp, email, or external maintenance integrations
