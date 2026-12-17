# ShiftRelay Real-User Validation Protocol

**Status:** `PENDING` — Real-user testing has not yet been completed or confirmed by the developer.

This guide prepares a clean environment and an unscripted testing protocol for at least one person **other than the developer** who genuinely experiences shift or operational handovers (e.g., a college computer lab assistant, technical support staff member, hostel caretaker, or shop employee).

---

## 1. Facilitator Pre-Test Checklist (Before Inviting the Tester)

1. **Configure Credentials (`.env` in repository root):**
   ```powershell
   Copy-Item .env.example .env
   # Add your GEMINI_API_KEY from https://aistudio.google.com/apikey
   ```
2. **Reset the Database to a Clean State (No Demo Data):**
   ```powershell
   cd backend
   .\.venv\Scripts\python.exe scripts\manage_db.py reset
   .\.venv\Scripts\python.exe scripts\manage_db.py status
   ```
   Confirm all counts are `0` so the tester experiences genuine persistence without synthetic seed records.
3. **Start Backend and Verify Live Voice Model Access:**
   ```powershell
   cd backend
   .\.venv\Scripts\uvicorn.exe app.main:app --port 8000
   ```
   In another terminal:
   ```powershell
   Invoke-RestMethod "http://localhost:8000/api/voice/status?verify=true"
   ```
   Confirm `verified: True` and `configured_model_found: True` (or update `GEMINI_LIVE_MODEL` in `.env` using `available_live_models`).
4. **Start Frontend:**
   ```powershell
   cd frontend
   npm run dev
   ```
   Open `http://localhost:3000` in Chrome/Edge and verify microphone permission works on your machine before handing the device to the tester.

---

## 2. Tester Briefing (Keep Minimal — Do Not Over-Explain)

Give the tester only brief context:
> *"This is ShiftRelay, a voice assistant for handing over pending work between shifts. Imagine you are finishing your shift and want to leave clear updates for the next person, and then imagine you are the next person arriving for duty. Use your normal speaking style—English, Hindi, or Hinglish—and tell me honestly whenever anything feels confusing or breaks."*

Do **not** give the tester a scripted conversation. Let them use real scenarios from their own work or environment.

---

## 3. Natural Unscripted Test Flow (8 Steps)

Ask the tester to perform these naturally while you observe silently:

1. **Open the App:** Look at `http://localhost:3000` without detailed UI walkthroughs.
2. **Start Outgoing Voice Conversation:** Select **Outgoing**, optionally enter their name, click **Start conversation**, and grant microphone permission if prompted.
3. **Report a Real Operational Issue:** Describe an actual pending issue, deadline, or completed item from their own work naturally.
4. **Handle Follow-ups & Corrections:** Answer Relay's clarifying questions naturally (and if comfortable, correct one detail mid-sentence—such as an asset number or timing).
5. **Confirm Proposal:** Review the proposed task(s) (and optionally ask Relay to generate a handover), confirm via voice or the **Confirm** button, then click **End session**.
6. **Start Incoming Session:** Switch to **Incoming**, click **Start conversation** (simulating the incoming shift employee), and ask Relay what requires attention.
7. **Update Task via Voice:** Tell Relay that one of the pending issues has been checked or resolved, confirm the proposed update, and check what remains pending.
8. **Review & Debrief:** Briefly open **Tasks** and **Handovers**, then share honest feedback on what felt useful vs. frustrating.

---

## 4. Facilitator Observation Sheet (Complete After Real Test Only)

- **Test Status:** `PENDING`
- **Tester Role / Context:** *(e.g. Computer lab assistant / Hostel caretaker / Shop staff — to be filled after session)*
- **Language(s) Spoken:** *(e.g. Hinglish / Hindi / English)*
- **Did the tester understand how to start without guidance?**
- **Did Relay understand natural speech and accents accurately?**
- **Were follow-up questions relevant and concise?**
- **Were user corrections handled accurately?**
- **Did saved Tasks and Handovers match what the tester meant?**
- **Where did the conversation, latency, or UI break or frustrate the tester?**
- **Would the tester actually use this for shift handovers? Why or why not?**
- **Target Audience Validation:** *(Confirm whether college computer lab operations fit best or whether real-user feedback points to another environment such as hostel or shop operations.)*
