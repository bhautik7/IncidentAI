# IncidentAI

[![CI](https://github.com/bhautik7/IncidentAI/actions/workflows/ci.yml/badge.svg)](https://github.com/bhautik7/IncidentAI/actions/workflows/ci.yml)

IncidentAI turns a flood of application logs into one incident per problem, then explains the probable cause.

It masks secrets, groups similar log lines, and applies detection rules. When an incident opens, a background worker collects evidence: the last deploy, its code diff, and similar past incidents. An LLM then writes the explanation from that evidence. The app also works with no LLM key.

![Incident list with three open incidents](docs/images/incidents.png)

<details>
<summary>Incident detail page</summary>

![Incident detail with probable cause and suggested actions](docs/images/incident-detail.png)

</details>

The screenshots use sample data and no LLM key.

## Features

- **Log grouping:** lines that differ only in IDs, IPs or numbers become one pattern.
- **Three detection rules:** new error after a deploy, count threshold, and rate spike.
- **One open incident per problem:** a partial unique index in PostgreSQL prevents duplicates.
- **Root-cause analysis:** deploy history, GitHub diff, and vector search over resolved incidents.
- **Secret redaction:** logs are masked at ingest and checked again before each LLM call. A private key blocks its text from the LLM.
- **Slack alerts:** optional, through an incoming webhook.
- **Web UI:** list, inspect and resolve incidents, or paste logs to diagnose them.

## How it works

```mermaid
flowchart LR
    logs[Application logs] --> api[FastAPI]
    deploys[Deploys and GitHub webhook] --> api
    api -->|mask, group, check rules| db[(PostgreSQL + pgvector)]
    db -->|job queue| worker[Analysis worker]
    worker --> evidence[Deploy, diff, similar incidents]
    evidence --> ranker[Rule-based ranker]
    ranker --> llm[LLM, optional]
    llm --> db
    ranker -->|no key or LLM failure| db
    ui[React UI] --> api
```

## Tech stack

| Part | Tools |
| --- | --- |
| Backend | Python 3.12, FastAPI, SQLAlchemy (async), Alembic |
| Database | PostgreSQL 16, pgvector |
| AI | Any OpenAI-compatible chat and embedding API |
| Frontend | React 19, TypeScript, Vite, TanStack Query |
| Quality | pytest, Ruff, GitHub Actions |

## Getting started

You need Docker, [uv](https://docs.astral.sh/uv/) and Node.js 22 or later.

**1. Start the database and the API**

```bash
git clone https://github.com/bhautik7/IncidentAI.git
cd IncidentAI
docker compose up -d db
cp .env.example backend/.env
echo "ALLOW_UNAUTHENTICATED_DEV=true" >> backend/.env   # local use only

cd backend
uv sync
uv run alembic upgrade head
uv run python -m app            # http://localhost:8000
```

**2. Start the worker** in a second terminal

```bash
cd backend
uv run python -m app.worker
```

**3. Start the UI** in a third terminal

```bash
cd frontend
npm install
npm run dev                     # http://localhost:5173
```

**4. Create a test incident**

```bash
python3 - <<'PY' | curl -s -X POST http://localhost:8000/api/v1/logs/batch \
  -H "Content-Type: application/json" -d @-
import json
lines = [f"ERROR charge failed for user {i}: status=500" for i in range(100)]
print(json.dumps({"service": "payments-api", "environment": "production", "lines": lines}))
PY
```

The response shows 100 accepted lines and 1 pattern. Open the UI to see the incident.

The interface still shows IncidentIQ, the earlier name of this project.

## Configuration

Set these values in `backend/.env`. All of them are optional for local use.

| Variable | Purpose |
| --- | --- |
| `API_KEY` | Protects `/api/v1`. Clients send it in the `X-Api-Key` header. |
| `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL` | LLM provider. With no key, the rule-based ranker gives the answer. |
| `EMBEDDING_API_KEY`, `EMBEDDING_BASE_URL`, `EMBEDDING_MODEL` | Turns on the search for similar incidents. |
| `GITHUB_TOKEN` | Reads commit diffs from private repositories. |
| `GITHUB_WEBHOOK_SECRET` | Verifies deployment webhooks from GitHub. |
| `SLACK_WEBHOOK_URL` | Sends an alert after each analysis. |

If `API_KEY` is not set and `ALLOW_UNAUTHENTICATED_DEV` is not `true`, the API answers 503.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/api/v1/logs/batch` | Send up to 1,000 log lines |
| `POST` | `/api/v1/deployments` | Record a deploy |
| `POST` | `/api/v1/webhooks/github` | Receive GitHub deployment events |
| `POST` | `/api/v1/diagnose` | Analyze pasted logs |
| `GET` | `/api/v1/incidents` | List incidents |
| `GET` | `/api/v1/incidents/{id}` | Get one incident and its analysis |
| `POST` | `/api/v1/incidents/{id}/resolve` | Resolve an incident and save the fix |

Interactive docs are at `http://localhost:8000/docs`.

## Design decisions

- **PostgreSQL as the job queue.** Workers claim jobs with `FOR UPDATE SKIP LOCKED` and a lease. The analysis and the job status are saved in one transaction, so a crash cannot split them.
- **Evidence before the LLM.** A deterministic ranker finds the cause first. The LLM can lower the confidence but cannot raise it.
- **Fail closed.** If a secret is still in the error text, the LLM call does not happen.

## Tests

```bash
cd backend
uv run pytest -q
uv run ruff check .
```

The suite has 189 test cases and needs the database from step 1.

## Known limits

- Numbers joined to a unit, such as `3000ms`, are not masked yet. Lines with different durations become different patterns.
- There is no Docker image for the API, worker or UI yet.

## License

[MIT](LICENSE)
