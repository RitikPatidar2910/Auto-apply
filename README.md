# Naukri Auto-Apply Agent & Control Dashboard

An autonomous, local-first **Naukri Job Application Agent** built with Python 3, Playwright, SQLite, and FastAPI.

---

## Features

- 🔑 **Persistent Session Auth**: Log in ONCE via an interactive browser window to save cookies/session context safely—no plain-text password storage needed.
- 🎯 **Smart Search Filtering**: Auto-generates Naukri search URLs based on job keywords, target locations, experience bounds, minimum salary, and job freshness filter.
- 🤖 **Form & Questionnaire Solver**: Automatically answers standard screening questions (Experience, Notice Period, Current CTC, Expected CTC, Relocation, Radio/Checkbox choices).
- 🛡️ **Rate Limit & Anti-Detection**: Enforces daily application limits (e.g. 30 apps/run) and random delays (3-7s) between actions.
- 📊 **Real-time Web Dashboard**: View live log streaming via SSE, view job application history, manage profile preferences, and monitor metrics.
- 🗄️ **SQLite DB Persistence**: Prevents applying to the same job twice across multiple runs.

---

## Quick Start

### 1. Launch the Server

Inside the project directory, run:

```bash
./venv/bin/python app.py
```

Or run with Uvicorn:

```bash
./venv/bin/uvicorn app:app --reload --port 8000
```

### 2. Open the Dashboard

Navigate to `http://localhost:8000` in your web browser.

### 3. Log In to Naukri (One Time Setup)

1. Click **🔑 Launch Login Window** in the top right header.
2. An interactive browser window will pop up at `https://www.naukri.com/nlogin/login`.
3. Log in with your phone/email & OTP.
4. Once logged in, the agent automatically detects your active session, saves your context, and closes the login browser window.

### 4. Configure Preferences & Start Applying

1. Go to the **Preferences & Profile** tab to set your target job keywords, locations, notice period, and experience level.
2. Click **💾 Save Settings**.
3. Click **▶️ Start Auto-Apply** to start applying autonomously!

---

## Project Structure

- `naukri_agent.py`: Playwright browser automation core engine & form solver.
- `app.py`: FastAPI server with REST endpoints & SSE log stream.
- `db.py`: SQLite tracking database (`naukri_jobs.db`).
- `config.py`: Pydantic validation & JSON settings loader (`config.json`).
- `static/`: Modern glassmorphism web UI frontend (`index.html`, `styles.css`, `app.js`).
