# ShiftRelay

**Nothing gets lost between shifts.**

A voice-first operational handover agent (**Relay**) that turns spoken operational handovers into structured, persistent tasks and helps the next employee pick up where the previous shift left off.

> **Current Status:** Phase 2 (Voice Agent Integration) — FastAPI + SQLite foundation, session API, Gemini Live API WebSocket bridge, browser 16 kHz PCM microphone capture / 24 kHz playback, and monochromatic testing console. Persistent task tools and full Tasks/Handovers views are scheduled for Phases 3–4.

## The Problem

Small operational teams (such as college computer labs) often handle shift handovers through verbal chats, paper registers, or scattered messages. Pending maintenance issues, deadlines, and resolved vs. unresolved work easily get lost between shifts.

## Architecture

```mermaid
flowchart TD
    A[Outgoing Employee] --> C[Browser Voice Interface]
    B[Incoming Employee] --> C

    C <-->|16kHz / 24kHz PCM & Events WS| D[FastAPI Backend]
    D <-->|BidiGenerateContent WS| E[Gemini Live API]

    E -->|Function Calls Phase 3| F[Agent Tool Dispatcher]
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

## Implemented Functionality (Through Phase 2)

- Repository configuration (`.gitignore`, `.env.example`, `docs/progress.md`)
- SQLite schema initialization (`tasks`, `handovers`, `sessions`, `pending_actions`) and Pydantic v2 validation schemas
- Version-controlled agent prompt (`backend/app/agent/system_prompt.txt`) supporting English, Hindi, and Hinglish
- Session lifecycle API (`POST /api/sessions`, `POST /api/sessions/{id}/end`), health/status endpoints (`GET /health`, `GET /api/voice/status`), and full-duplex voice WebSocket (`WS /ws/voice/{session_id}`)
- Browser `AudioWorklet` PCM capture + resampling (`frontend/public/audio-worklet-processor.js`), `24 kHz` PCM playback queue with barge-in support (`frontend/hooks/useVoiceSession.ts`), audio-reactive monochromatic waveform, live transcript, mute/end controls, and text accessibility fallback
- Backend Pytest suite (`backend/tests/test_health.py`, `test_schemas_and_db.py`, `test_voice_sessions.py`)

## Local Setup (Windows PowerShell)

### 1. Environment Variables

Copy `.env.example` to `.env` in the repository root and add your `GEMINI_API_KEY` from Google AI Studio (`https://aistudio.google.com/apikey`):

```powershell
Copy-Item .env.example .env
```

See `.env.example` for all supported variables (`GEMINI_API_KEY`, `GEMINI_LIVE_MODEL`, `GEMINI_API_VERSION`, `GEMINI_VOICE_NAME`, `DATABASE_URL`, `APP_TIMEZONE`, `ALLOWED_ORIGINS`, `LOG_LEVEL`, `NEXT_PUBLIC_API_BASE_URL`, `NEXT_PUBLIC_WS_BASE_URL`).

### 2. Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Verify Gemini Live model access once `GEMINI_API_KEY` is configured:

```powershell
Invoke-RestMethod "http://localhost:8000/api/voice/status?verify=true"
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
