# ShiftRelay

**Nothing gets lost between shifts.**

A voice-first operational handover agent (**Relay**) that turns spoken operational handovers into structured, persistent tasks and helps the next employee pick up where the previous shift left off.

> **Current Status:** Phase 1 (Project Foundation) — FastAPI + SQLite foundation and Next.js monochromatic all-black shell. Voice streaming, agent tools, and full handover workflows are scheduled for Phases 2–4.

## The Problem

Small operational teams (such as college computer labs) often handle shift handovers through verbal chats, paper registers, or scattered messages. Pending maintenance issues, deadlines, and resolved vs. unresolved work easily get lost between shifts.

## Architecture

```mermaid
flowchart TD
    A[Outgoing Employee] --> C[Browser Voice Interface]
    B[Incoming Employee] --> C

    C <-->|Audio and Events| D[FastAPI Backend]
    D <-->|Voice Conversation| E[Voice AI Provider]

    E -->|Function Calls| F[Agent Tool Dispatcher]
    F --> G[Validation and Business Logic]
    G <--> H[(SQLite Database)]

    G -->|Actual Tool Results| F
    F --> E

    G --> I[Tasks and Handovers UI]
```

## Technology Stack

- **Frontend:** Next.js (App Router), TypeScript, Tailwind CSS, Lucide React
- **Backend:** Python 3.12, FastAPI, Uvicorn, Pydantic, SQLite (`sqlite3`), Pytest
- **Voice AI (Phase 2):** Google Gemini Live API (`google-genai`)

## Implemented Functionality (Phase 1)

- Project structure, `.gitignore`, `.env.example`, and progress tracking (`docs/progress.md`)
- FastAPI backend (`backend/app/main.py`) with Pydantic settings (`backend/app/config.py`), SQLite health checks (`backend/app/database.py`), CORS configuration, and `GET /health`
- Next.js App Router frontend (`frontend/`) using the strictly monochromatic all-black design palette (`#080808`–`#F5F5F5`), top navigation (`Live Session`, `Tasks`, `Handovers`), and live `/health` verification
- Backend Pytest suite (`backend/tests/test_health.py`)

## Local Setup (Windows PowerShell)

### 1. Environment Variables

Copy `.env.example` to `.env` in the repository root and configure values as needed:

```powershell
Copy-Item .env.example .env
```

See `.env.example` for all supported variables (`GEMINI_API_KEY`, `GEMINI_LIVE_MODEL`, `DATABASE_URL`, `APP_TIMEZONE`, `ALLOWED_ORIGINS`, `LOG_LEVEL`, `NEXT_PUBLIC_API_BASE_URL`, `NEXT_PUBLIC_WS_BASE_URL`).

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
.\.venv\Scripts\python.exe -m pytest
```

### 3. Frontend

```powershell
cd frontend
npm install
npm run dev
```

Build for production:

```powershell
cd frontend
npm run build
```

## Deliberately Excluded Features

- User authentication / multi-organization isolation
- Analytics dashboards, charts, or RAG pipelines
- Telephony, WhatsApp, email, or external maintenance integrations
