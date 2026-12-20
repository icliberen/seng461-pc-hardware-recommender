# AI PC Hardware Advisor

An AI-first full-stack web application built for **Web Programming with Python and Git**. Users chat freely with an AI Hardware Advisor powered by the **Google Gemini API (`google-genai`) with Google Search Grounding** to ask about live PC component pricing, socket/RAM compatibility, bottlenecks, and complete custom builds—while a **Live Recommended Build Panel** updates in real time with itemized parts, server-verified totals, estimated wattage, and PSU headroom checks.

---

## Key Features

- **Chat-First Split Workspace (`/`):**
  - Left/center interactive chat stream with starter prompt chips, safe Markdown rendering, clickable **Web Search Source Badges** extracted from Gemini `grounding_metadata`, and multi-session switching (`New Chat`, session dropdown, `Delete`).
  - Right-hand **Live Recommended Build Panel** (collapsible offcanvas drawer on mobile `< 992px`) displaying itemized hardware parts, server-verified total cost, estimated system wattage, compatibility badge, quick follow-up buttons (*"Lower budget by 15%"*, *"Check bottlenecks"*), **Save Build**, and **Email Summary**.
- **Saved Builds Manager (`/builds`):**
  - Browse, inspect itemized parts, email a formatted build summary, delete builds, or click **Reopen in Chat** (`/?build_id=<id>`) to continue iterating on any saved rig.
- **Google Search Grounding + Resilient Build Extraction:**
  - Gemini responds naturally in the user's language while appending a delimited `<build_json>...</build_json>` block whenever proposing or modifying a PC build.
  - The Flask backend strips `<build_json>`, recovers common formatting issues (code fences, trailing commas), recomputes prices server-side, checks core component presence and 20% PSU headroom, and stores citations + snapshots in SQLite/PostgreSQL.
- **Offline Demo Mode (`MockAdvisorProvider`):**
  - When `GEMINI_API_KEY` is unset (or during `pytest`), the app switches cleanly to a deterministic mock advisor and displays a non-blocking demo banner—keeping automated tests 100% offline.
- **CSRF-Protected Forms & Email Fallback:**
  - Flask-WTF protects HTML form routes (`/preferences`, `/builds/save`, `/builds/email`, `/builds/<id>/delete`) while `/api/v1/*` JSON endpoints remain CSRF-exempt for stateless API clients.
  - `Flask-Mail` sends build summaries via SMTP when configured, or outputs a safe console preview locally when SMTP is unset.

---

## System Architecture

```mermaid
flowchart LR
    U["Browser UI (Jinja2 + Bootstrap 5 + Vanilla JS)"] -->|"HTML / WTForms (CSRF)"| M["Main Blueprint (app/blueprints/main.py)"]
    U -->|"JSON Fetch (/api/v1/*)"| A["API Blueprint (app/blueprints/api.py)"]
    M --> DB[("SQLAlchemy DB (SQLite / PostgreSQL)")]
    A --> DB
    A --> S["HardwareAdvisorService (app/services/gemini_service.py)"]
    S -->|"GEMINI_API_KEY set"| G["GeminiAdvisorProvider + Google Search Tool"]
    S -->|"Key missing or Testing"| K["MockAdvisorProvider (Offline Demo)"]
    G --> P["build_parser.py + compatibility.py"]
    K --> P
    M --> E["email_service.py (Flask-Mail / Console Fallback)"]
```

---

## Gemini Search Grounding & `<build_json>` Strategy

Combining Google Search Grounding (`types.Tool(google_search=types.GoogleSearch())`) with strict JSON-only output mode can limit conversational prose or fail across model versions. To stay resilient:

1. **System Prompt Contract:** `build_system_instruction()` instructs Gemini to answer in the user's language with live pricing/reasoning and append `<build_json>...</build_json>` at the end only when proposing or updating a build.
2. **Backend Parsing (`app/services/build_parser.py`):** `parse_advisor_response()` strips `<build_json>` from the visible markdown, recovers code fences or trailing commas, normalizes category aliases (`CPU`, `Cooler`, `Motherboard`, `RAM`, `Storage`, `GPU`, `Case`, `PSU`), and extracts deduplicated URLs/domains from `grounding_metadata.grounding_chunks`.
3. **Server-Side Verification (`app/services/compatibility.py`):** `evaluate_build_compatibility()` ignores LLM-computed totals, recalculates `total_price` from itemized parts, checks for missing core parts, and validates PSU wattage headroom (`< load` → `incompatible`, `< 1.2x load` → `warning`, `>= 1.2x load` → `compatible`).

---

## Tech Stack

- **Backend:** Python 3.11+, Flask 3.1+ (Application Factory + Blueprints), Flask-SQLAlchemy, Flask-WTF, Flask-Mail
- **AI SDK:** `google-genai` (`gemini-2.5-flash` configurable via `GEMINI_MODEL`)
- **Database:** SQLite (`instance/app.db`) locally, PostgreSQL-compatible via `DATABASE_URL`
- **Frontend:** Jinja2 templates, Bootstrap 5.3, custom CSS design tokens, modular Vanilla JS (Fetch API)
- **Testing & Deployment:** `pytest`, `gunicorn`, `Procfile`, `render.yaml`

---

## Local Setup & Configuration

### 1. Clone & Create Virtual Environment

**Windows PowerShell:**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure Environment Variables

Copy `.env.example` to `.env` and fill in your values:

```bash
cp .env.example .env
```

| Variable | Default | Description |
|---|---|---|
| `FLASK_ENV` | `development` | Config profile (`development`, `testing`, `production`) |
| `FLASK_DEBUG` | `1` | Enable Flask debug mode locally |
| `SECRET_KEY` | `change-me-...` | Flask session & CSRF signing key (required in `production`) |
| `DATABASE_URL` | `sqlite:///app.db` | SQLAlchemy URI (`postgres://` auto-normalized to `postgresql://`) |
| `GEMINI_API_KEY` | *(empty)* | Google AI Studio key; leave empty for Offline Demo Mode |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Gemini model ID |
| `CHAT_RATE_LIMIT_PER_MINUTE` | `30` | Per-IP chat requests/minute (`0` disables) |
| `MAIL_SERVER` | *(empty)* | SMTP host; empty triggers safe console fallback |
| `MAIL_PORT` | `587` | SMTP port |
| `MAIL_USE_TLS` | `true` | Enable STARTTLS |
| `MAIL_USERNAME` | *(empty)* | SMTP username |
| `MAIL_PASSWORD` | *(empty)* | SMTP password |
| `MAIL_DEFAULT_SENDER` | `noreply@pc-hardware-advisor.local` | Default sender email |

### 3. Initialize Database & Run

```bash
flask --app run init-db
python run.py
```

Open `http://127.0.0.1:5000` in your browser.

---

## REST API Reference (`/api/v1`)

| Method & Path | Description | Status Codes |
|---|---|---|
| `GET /health` | App health & active `ai_mode` (`live` / `mock`) | `200` |
| `GET /api/v1/health` | Versioned API health payload | `200` |
| `GET /api/v1/sessions` | List chat sessions (newest updated first) | `200` |
| `POST /api/v1/sessions` | Create a new chat session (`{"title": "..."}` optional) | `201`, `400` |
| `GET /api/v1/sessions/<id>` | Get session details, `current_build`, and messages | `200`, `404` |
| `DELETE /api/v1/sessions/<id>` | Delete session & messages (keeps saved builds) | `200`, `404` |
| `GET /api/v1/sessions/<id>/messages` | Get ordered messages & active build snapshot | `200`, `404` |
| `POST /api/v1/sessions/<id>/chat` | Send prompt, run advisor, persist turn & build | `200`, `400`, `404`, `429`, `502` |
| `GET /api/v1/builds` | List all saved PC builds with parts | `200` |
| `POST /api/v1/builds` | Save a build from `session_id` draft or explicit `parts` | `201`, `400`, `404` |
| `GET /api/v1/builds/<id>` | Get a saved build and itemized parts | `200`, `404` |
| `DELETE /api/v1/builds/<id>` | Delete a saved build and cascade its parts | `200`, `404` |

### `curl` Quick Examples

```bash
# 1. Create a chat session
curl -s -X POST http://127.0.0.1:5000/api/v1/sessions \
  -H "Content-Type: application/json" \
  -d '{"title": "1440p Gaming Inquiry"}'

# 2. Send a chat message (replace 1 with your session id)
curl -s -X POST http://127.0.0.1:5000/api/v1/sessions/1/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Build a $1200 1440p gaming PC", "preferences": {"currency": "USD"}}'

# 3. Save the session's active build draft
curl -s -X POST http://127.0.0.1:5000/api/v1/builds \
  -H "Content-Type: application/json" \
  -d '{"name": "My 1440p Build", "session_id": 1}'

# 4. List saved builds
curl -s http://127.0.0.1:5000/api/v1/builds
```

---

## Automated Testing

Run the full offline `pytest` suite (zero live Gemini API calls):

```bash
pytest -v
```

Test coverage includes:
- `tests/test_foundation.py` — Application Factory configs, `DATABASE_URL` normalization, health endpoints, JSON 404s.
- `tests/test_models.py` — SQLAlchemy models, JSON properties, `recalculate_total()`, cascade deletes, `SET NULL` preservation, and `flask init-db`.
- `tests/test_ai_services.py` — `<build_json>` parsing, malformed JSON recovery, server-side totals, PSU compatibility rules, grounding extraction, injected `google-genai` client, and mock flows.
- `tests/test_api.py` — `/api/v1/*` CRUD, validation, atomic chat persistence on upstream failures, and rate limiting.
- `tests/test_ui.py` — Split workspace rendering, CSRF enforcement/exemption, Save Build, Email console fallback, Reopen in Chat, and Delete Build.

---

## Cloud Deployment Guide (Render / Gunicorn)

1. Push the repository to GitHub.
2. On **Render**, create a **New Blueprint** pointing to the repository (`render.yaml` is pre-configured) or create a Python Web Service using `Procfile`:
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `flask --app run init-db && gunicorn "app:create_app('production')"`
   - **Health Check Path:** `/health`
3. Set `GEMINI_API_KEY`, `SECRET_KEY` (auto-generated by `render.yaml`), and `DATABASE_URL` (e.g., Render PostgreSQL) in the service environment variables.

---

## Team & Git Development Workflow

Developed across 6 incremental feature branches using Conventional Commits and Pull Requests:

| Phase | Owner | Branch | Scope |
|---|---|---|---|
| 1 | **Tunay** (Member 1) | `feat/project-foundation` | App Factory, configs, `.env.example`, base Blueprints, `/health` |
| 2 | **Beren** (Member 2) | `feat/database-models` | SQLAlchemy models (`ChatSession`, `ChatMessage`, `SavedBuild`, `BuildPart`), `init-db` |
| 3 | **Tunay** (Member 1) | `feat/gemini-grounded-ai` | `google-genai` Search Grounding, `<build_json>` parser, compatibility validator, mock |
| 4 | **Memduh** (Member 3) | `feat/restful-api` | `/api/v1/` sessions, chat, builds endpoints, validation, rate limiting |
| 5 | **Beren** (Member 2) | `feat/chat-build-ui` | Chat-first split workspace, Live Build Panel, `/builds`, WTForms/CSRF, Flask-Mail |
| 6 | **Memduh** (Member 3) | `docs/readme-and-deployment` | `README.md`, `Procfile`, `render.yaml`, final quality audit |
