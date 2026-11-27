# IncidentIQ v2

IncidentIQ collects application logs, finds error spikes, and makes one incident for each problem.
It uses Python, FastAPI, PostgreSQL with pgvector, and React.

The work is in progress. Each feature comes in one pull request.

## Run the backend on your computer

You need Docker and [uv](https://docs.astral.sh/uv/).

1. Start PostgreSQL:

   ```bash
   docker compose up -d db
   ```

2. Install the dependencies:

   ```bash
   cd backend
   uv sync
   ```

3. Apply the migrations:

   ```bash
   uv run alembic upgrade head
   ```

4. Start the API:

   ```bash
   uv run python -m app
   ```

5. Do a check of the API:

   ```bash
   curl localhost:8000/livez
   curl localhost:8000/readyz
   ```

## Run the checks

```bash
cd backend
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

The tests need PostgreSQL. They use `DATABASE_URL`, or the local Docker database if it is not set.

## Health endpoints

| Endpoint | Meaning |
|---|---|
| `GET /livez` | The process is alive. It does not use the database. |
| `GET /readyz` | The database answers and the schema is at the Alembic head. If not, it gives 503. |

Each response has an `X-Request-ID` header. Each log line is one JSON object with `request_id`.
