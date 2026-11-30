# incidentAI frontend

React UI for the incident API. It shows incidents, the AI analysis, and lets a user resolve an incident or paste logs to diagnose.

## Run

```bash
# 1. Start the backend (from the repo root)
docker compose up -d db
cd backend && uv run alembic upgrade head && uv run python -m app   # API on port 8000

# 2. In a second terminal, start the worker so the analysis gets made
cd backend && uv run python -m app.worker

# 3. In a third terminal, start the UI
cd frontend
npm install
npm run dev          # http://localhost:5173
npm run build        # type check (tsc) + production build into dist/
```

## Structure

```
src/
  main.tsx                 QueryClient + router setup
  App.tsx                  top bar and routes
  api.ts                   fetch wrapper, ApiError, TypeScript types for the API
  format.ts                time and label helpers
  components/Badges.tsx    status pill, severity, confidence meter, log template
  components/States.tsx    loading, error and empty views
  pages/IncidentListPage.tsx    /               list, filters, "Load more"
  pages/IncidentDetailPage.tsx  /incidents/:id  detail, analysis polling, resolve form
  pages/DiagnosePage.tsx        /diagnose       paste logs, then go to the incident
  index.css                design tokens and all styles
```

## Key decisions

- **Vite dev proxy, no CORS.** `vite.config.ts` sends `/api/*` to `localhost:8000`. The browser sees one origin, so FastAPI needs no CORS code. In production, one reverse proxy serves `dist/` and `/api` in the same way.
- **TanStack Query for server state.** It keeps the cache, loading and error state, and retries. 4xx errors are not retried, because the same request gives the same answer.
- **Keyset pagination.** The API returns `next_cursor`. `useInfiniteQuery` passes it back for "Load more". A failed "Load more" keeps the rows that are already loaded.
- **Polling, not WebSockets.** After a diagnose, the detail page asks for the incident every 2 s while `analysis` is null. It stops when the analysis comes, when the incident is resolved, or after 3 minutes. Polling is simple and the worker needs no push channel.
- **409 on resolve.** The backend uses one conditional UPDATE, so two users cannot both resolve. The UI shows a message and loads the current state.
- **Filters in the URL.** `?service=&status=` lets a user reload or share a filtered view.
- **Types copy the Pydantic models.** `api.ts` matches `backend/app/incidents.py`. Change both files together.
- **Plain CSS, no UI library.** Design tokens are CSS variables in `index.css`. Warm colors mean a problem (open, severity). The one cool accent means "you can act here". Severity also has a thicker left edge, and confidence has a 3-bar meter, so color is not the only signal.
