# JournalJogAI

Modular journaling backend that wraps a Flask API layer around an Ollama-powered Llama model. The project now follows a service/blueprint architecture so any client (SwiftUI, React Native, Flutter, web, etc.) can hit the same `POST /api/chat` endpoint without depending on the bundled demo UI.

## Prerequisites

1. **Install Ollama** from [https://ollama.com/](https://ollama.com/) (Windows, macOS, and Linux supported).
2. Pull a Llama model, e.g. `ollama pull llama3.2`. Keep the Ollama service running (`ollama serve`) so it listens on `http://localhost:11434`. If your Ollama build is older and lacks `/api/chat`, the backend automatically falls back to `/api/generate`.

## Setup

1. Create/activate the virtual environment (`.\.venv\Scripts\Activate.ps1`) if you have not already.
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Copy `.env.example` to `.env` (or edit the existing placeholder) and set:
   - `LLAMA_API_BASE` - Ollama endpoint (defaults to `http://localhost:11434`).
   - `LLAMA_MODEL` - model to chat with (defaults to `llama3.2`; change to any model you've pulled).
   - `LLAMA_TIMEOUT` - optional request timeout in seconds.
   - `PORT` - Flask port (defaults to 5000).
   - `CORS_ORIGINS` - comma-separated list of origins that may call `/api/*` (use `*` during development, tighten for production/mobile builds).
   - `DATABASE_URL` - SQLAlchemy connection string (defaults to `sqlite:///journaljogai.db`).
   - `FLASK_SECRET_KEY` - secret used for session cookies; set to a strong random value in production.
4. `.gitignore` already excludes `.env`, `.venv/`, and `__pycache__/`.

### Download Required Models (not tracked in Git)

GitHub rejects binaries larger than 100 MB, so grab these resources locally before running the app:

1. **Conversational LLM (Ollama)**
   ```bash
   ollama pull llama3.2
   ```
   Replace `llama3.2` with whatever you configure in `LLAMA_MODEL`.

2. **Whisper STT weights (faster-whisper)**
   ```bash
   python -m faster_whisper.download --model-size small --output-dir .models/whisper
   ```
   - Change `--model-size` to `base`, `medium`, etc., if you need a different balance of accuracy vs. compute.
   - The `.models/` folder is ignored by Git; each developer should run the download once on their own machine (or set `STT_MODEL_DIR` to another path).

Feel free to store the weights elsewhere (e.g., shared drive, S3) and update your environment variables accordingly—the backend only needs the paths.

## Run

```bash
python Main.py
```

Flask exposes:

- `GET /health` – quick readiness probe, returns `{"status":"ok","model":"..."}`.
- `POST /api/chat` – conversational endpoint for final exchanges or summaries. Body:
  ```json
  {
    "messages": [
      {"role": "system", "content": "...optional instructions..."},
      {"role": "user", "content": "Share your thoughts here."}
    ]
  }
  ```
  Response:
  ```json
  {"response": "Assistant reply text"}
  ```
- `POST /api/insights` – lightweight “Journal Buddy” endpoint the UI calls as the user types. Body:
  ```json
  {"journal": "Full text the user is currently writing"}
  ```
  Response:
  ```json
  {
    "mode": "question",
    "content": "Short, single-sentence nudge."
  }
  ```
- `POST /api/transcribe` – accepts `multipart/form-data` with an `audio` file (WebM/OGG/WAV) and returns `{ "transcript": "..." }`. Used by the new voice-record button to append speech to the journal.
- `POST /journal/save` – saves the current editor contents for the signed-in user (auto-creates/updates the daily journal entry). The UI hits this when you press “Save Entry”.
- `GET /journal/entries` – journal archive page that lists each day’s entry (auto-titled + grouped by date).

The web demo hosted at `/` already consumes `/api/insights` for the sidebar prompts, but any other front end (Swift, React Native, etc.) can POST the same payloads to reuse the coaching experience.

## User Accounts

The site now supports persistent accounts with email/password:

1. Start the server (`python Main.py`), visit `http://localhost:5000/auth/signup`, and create an account.
2. After signing in, the Journal Studio, Insights Hub, and Voice Lab routes become available.
3. Sessions are powered by Flask-Login + SQLAlchemy; data is stored in the database configured via `DATABASE_URL`. The default SQLite file (`journaljogai.db`) lives alongside the project and is created automatically.
4. The “Settings → Personal Information” section now auto-updates whenever Journal Buddy sees an explicit detail (age, location, pronouns, etc.) in your entries and is confident (>60%). You can still override any field manually via the inline Edit/Save controls.

Future features (saved journals, analytics, etc.) can scope data to `current_user` by referencing the `User` model in `app/models.py`.

## Journal Persistence

- The editor auto-saves your draft locally (in `localStorage`) so switching pages doesn’t lose your text.
- Press “Save Entry” to persist the current note on the server. If you save multiple times in a day, they append to the same entry with timestamps.
- Visit `/journal/entries` (or the “Saved Journals” link in the menu) to review each day’s writing. Titles are auto-generated; summaries are produced on demand when you open an entry (you’ll see “Generating journal summary…” until it finishes).

## Architecture

- `app/config.py` – loads environment variables into a `Settings` dataclass (API URL, model, timeout, CORS, port).
- `app/extensions.py` – houses shared SQLAlchemy + Flask-Login instances.
- `app/models.py` – defines the `User` table plus password helpers.
- `app/services/llama_client.py` – single responsibility client that knows how to talk to the Ollama HTTP API (with `/api/chat` → `/api/generate` fallback).
- `app/routes/chat.py` – API endpoints for chat/insights/transcription.
- `app/routes/auth.py` – signup/login/logout routes.
- `app/__init__.py` – application factory that wires settings, service clients, blueprints, CORS, and database initialization in one place.
- `Main.py` – thin entry point for running the app locally; a WSGI/ASGI server can import `create_app()` directly.

This layout keeps the conversational engine independent from presentation layers, making it straightforward to embed the backend behind other apps or to deploy it once and reuse it across many front ends.

## Voice Capture (Whisper STT)

The built-in “Voice Entry” button records audio in the browser and posts it to `/api/transcribe`, which runs [Whisper](https://github.com/openai/whisper) locally via [`faster-whisper`](https://github.com/guillaumekln/faster-whisper). To enable the feature:

1. Install the extra dependency (already listed in `requirements.txt`): `pip install faster-whisper`.
2. Ensure you have FFmpeg available on your PATH (most platforms already do; Windows users can grab builds from https://ffmpeg.org/ if needed).
3. On first run, faster-whisper will download the specified model (see `.env` `STT_MODEL_SIZE`, default `small`) into `STT_MODEL_DIR` (default `.models/whisper`). For faster downloads you can pre-fetch a model with `python -m faster_whisper.download --model-size small --output-dir .models/whisper`.
4. If you want to disable STT entirely (e.g., on low-resource hosts), set `ENABLE_STT=false` in `.env` and restart the server. The frontend will show a disabled voice button in that case.

Recommended free model: `small` (≈480 MB) balances accuracy and speed on CPU-only machines. Upgrade to `medium` if you have more CPU/GPU headroom, or drop to `base` for lower memory devices. Update `STT_MODEL_SIZE` accordingly.
