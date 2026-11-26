# LLMs for Archives

A web application for processing oral history interview transcripts using LLMs. It runs transcripts through an automated pipeline that produces chapter summaries, tables of contents, discussion questions, engagement scores, and clip recommendations — with real-time progress streaming and a full run history.

## What it does

Upload an SRT transcript file and the app walks it through an 11-step pipeline:

1. **Metadata** — capture interview title, subject, date, collection
2. **Upload** — parse and segment the SRT file
3. **Labeling** — assign thematic labels to transcript segments
4. **TOC** — generate a table of contents
5. **Chapterization** — group labeled segments into chapters
6. **Summarization** — produce chapter summaries and a main interview summary
7. **Questions** — generate discussion and research questions
8. **Tuning** — review and adjust pipeline parameters
9. **Engagement** — score the interview for researcher engagement value
10. **Clips** — identify the strongest segments for video excerpts
11. **Results** — export the full structured output as JSON

Each step can be run, re-run, or manually edited independently. Results are cached so re-running a step doesn't repeat unchanged upstream work.

**Batch mode** processes a folder of transcripts in parallel, with per-interview progress tracking.

**Collection profiles** let you configure the pipeline for different archival collections — customizing topics, known entities, facts databases, and prompt behavior without changing code.

## LLM support

Supports both Anthropic Claude and OpenAI models. Set whichever API key(s) you have and select the model in the UI. Claude Opus 5.5 is the default.

## Stack

| Layer | Technology |
|---|---|
| Frontend | React 19, TypeScript, Vite, PatternFly |
| Backend | Python 3, Flask, Gunicorn |
| Database | SQLite |
| Streaming | Server-Sent Events (SSE) |

## Running locally

You need Python 3.12+ and Node 24+ installed.

**1. Backend**

```bash
cd UI
pip install -r requirements.txt

export ANTHROPIC_API_KEY=your-key   # and/or OPENAI_API_KEY
export FLASK_SECRET_KEY=$(python -c "import secrets; print(secrets.token_hex(32))")
export FLASK_DEBUG=1                # optional, enables auto-reload

python app.py
# Flask starts on http://localhost:5001
```

**2. Frontend** (in a second terminal)

```bash
cd UI/frontend
npm install
npm run dev
# Vite dev server starts on http://localhost:5173
# /api/* requests are automatically proxied to the Flask server on :5001
```

Open `http://localhost:5173` in your browser. The Flask server on `:5001` handles all API calls; you do not need to open it directly.

The SQLite database (`UI/ccr.db`) and uploaded files (`UI/uploads/`) are created automatically on first run.

## Running with Docker

Copy `.env.example` to `.env` and fill in your values:

```bash
cp .env.example .env
# Edit .env: set FLASK_SECRET_KEY, ANTHROPIC_API_KEY and/or OPENAI_API_KEY
```

Build and start:

```bash
docker compose up -d --build
```

The app runs on port 80 by default. Set `HTTP_PORT` in `.env` to change it.

Persistent data (the SQLite database and uploaded files) is stored in the `app-data` Docker volume and survives container restarts.

## Repository layout

```
UI/                     Flask backend + React frontend
  app.py                Main Flask application
  db.py                 SQLite persistence layer
  srt_parser.py         SRT transcript parser
  api/                  REST API blueprints
  processor/            Pipeline step implementations
  processor_prompts/    LLM prompt templates
  importers/            File import handlers (PDF → SRT)
  templates/            Legacy Jinja2 templates
  static/               Legacy static assets
  frontend/             React SPA source
  civil_rights_facts.json   Facts database for grounding prompts
  StandardizedRubric_1.md   Scoring rubric for engagement evaluation

nginx/nginx.conf        nginx reverse proxy configuration
Dockerfile.nginx        Multi-stage build: Node → nginx (serves React SPA)
UI/Dockerfile           Flask + Gunicorn image
docker-compose.yml      Orchestrates nginx and flask services
review/                 Non-application files moved out of active tree
```
