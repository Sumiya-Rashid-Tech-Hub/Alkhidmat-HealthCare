# Alkhidmat Health AI Assistant

Production-grade AI assistant for Alkhidmat Foundation — embeddable chat widget + dedicated admin dashboard, built with FastAPI, LangChain-style RAG (FAISS vector store), and a LangGraph multi-agent supervisor workflow (admin-only).

## Features

- **Public chat** (`/` and embeddable `widget.js`): FAQ cache → prompt-injection guardrail → vector retrieval → fast LLM. Conversation display is temporary and resets on page refresh; chat messages are not saved. Answers that abstain are logged in the admin unresolved-query queue and do not cite retrieved files as evidence.
- **Deployment-safe vector index**: startup validates the FAISS index and its chunk metadata, rebuilding it from `data/kb/*.md` before serving requests if either file is missing, corrupt, or inconsistent.
- **Prompt-injection defense**: pattern + encoded-payload detection, polite refusals, immutable audit log.
- **FAQ semantic cache** (`data/faqs.csv`): exact + embedding similarity (threshold 0.90); auto-appends new grounded answers.
- **Rich UI**: center-location cards (address/hours/phone/Maps), image & video cards, grouped source badges. Haversine "nearest center" via browser geolocation.
- **Admin panel** (`/admin`, unlisted): JWT auth, bcrypt password, **5-attempt IP lockout** (silent redirect to public chat), unrecognized-IP alerts with "Yes it's me" / "Kick him out", analytics dashboard, unresolved-query queue, KB file manager, read-only audit log, `.zip` backup.
- **Agentic data gathering** (LangGraph supervisor → scraper/diff → writer → human approval interrupt): approve saves to KB + index; disapprove pauses with a "Continue Again" button that moves to the newest failure log.
- **Admin Ask AI**: plain-language queries over logs, KB upload by file attach, URL gathering, index rebuild.

## Quick start (local)

```bash
python -m venv .venv && .venv\Scripts\activate   # Windows
pip install -r requirements.txt
copy .env.example .env
# edit .env: set LLM_API_KEY and ADMIN_PASSWORD_HASH
python -c "from passlib.hash import bcrypt; print(bcrypt.hash('your-admin-password'))"
python -m backend.app.db.seed        # creates DB, seed KB, centers.json, faqs.csv
uvicorn backend.app.main:app --reload --port 8000
```

Open `http://localhost:8000/` (public chat), `http://localhost:8000/admin` (dashboard), or embed the widget on any site:

```html
<script src="https://your-domain/widget.js" data-api="https://your-domain" async></script>
```

## Docker

```bash
docker compose up --build
```

## Tests

```bash
pip install pytest pytest-asyncio
pytest tests/ -v
```

## Configuration (.env)

| Var | Purpose |
|---|---|
| `LLM_BASE_URL` / `LLM_API_KEY` | Any OpenAI-compatible endpoint |
| `FAST_MODEL` / `ADMIN_AGENT_MODEL` | Model routing (cheap public / capable admin) |
| `LOCAL_EMBEDDINGS` | `true` = local sentence-transformers, no API cost |
| `ADMIN_PASSWORD_HASH` | bcrypt hash of admin password |
| `JWT_SECRET` | Session signing secret |
| `FAQ_SIMILARITY_THRESHOLD` | FAQ cache threshold (default 0.90) |
| `LOCKOUT_MAX_ATTEMPTS` / `LOCKOUT_WINDOW_MINUTES` | Admin IP lockout policy |

### Railway deployment

Set these variables in the Railway service's **Variables** settings:

- `LLM_API_KEY`: a valid API key for the provider configured by `LLM_BASE_URL`.
- `ADMIN_PASSWORD_HASH`: a bcrypt hash of a new admin password. Generate one locally with
  `python -c "from passlib.hash import bcrypt; print(bcrypt.hash('your-new-password'))"`,
  then copy the output into Railway. The admin username is `admin`; there is no working
  built-in default password.
- `JWT_SECRET`: a long, random secret used to sign admin sessions.

After saving variable changes, redeploy or restart the Railway service. Without
`LLM_API_KEY`, public queries report that AI responses are not configured rather than
returning a raw dump of retrieved knowledge-base text. Without `ADMIN_PASSWORD_HASH`,
admin login returns a configuration error.

## Project layout

```
backend/app/
  api/        public.py, admin.py
  core/       config.py
  rag/        pipeline.py, vectorstore.py, faqs.py, embeddings.py, llm.py, centers.py, media.py
  agents/     supervisor.py (LangGraph), scraper.py
  security/   auth.py (JWT/IP lockout), injection.py
  db/         database.py, models.py, seed.py
  schemas/    (reserved for pydantic schemas)
frontend/     index.html, admin.html, widget.js
tests/        injection, faq cache, lockout, ip revoke, HITL flow
data/         sqlite db, kb/*.md, centers.json, faqs.csv, vectorstore/
```

## Notes

- Without `LLM_API_KEY` retrieval can still run, but AI answers are unavailable; configure the key in the deployment environment.
- Reverse proxy: set `X-Forwarded-For` handling — `client_ip()` already trusts the first XFF hop.
- The public bot never mentions `/admin`, file names, prompts, or internal features.
