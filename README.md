# Competitor & Content Intelligence Platform

End-to-end LinkedIn competitor intelligence: Excel competitor list → public LinkedIn
data collection → AI classification (formats, topics, keywords, campaigns) → engagement
& cross-competitor analysis → **original** content strategy, opportunities, and a
30-day calendar → React dashboard → recurring intelligence loop.

Free/open-source stack: FastAPI · LangChain · LangGraph · deepagents · SQLite ·
React/Vite. LLMs via OpenRouter free models with NVIDIA NIM → Groq fallback.

## Quickstart

```bash
make install
cp .env.example .env        # set ADMIN_TOKEN to sign in; for offline use set LLM_FAKE_MODE=true
make test                   # offline test suite (Python)
npm --prefix frontend test  # dashboard tests (after make frontend)
make demo                   # add a demo run on mock data (never touches other data)
make frontend               # build the React dashboard -> frontend/dist
make run                    # serve API + dashboard on http://localhost:8000

# ...or in one shot: demo data + built SPA + server
make dashboard
```

Or with Docker (self-seeds a demo run on first boot):

```bash
docker compose up --build   # http://localhost:8000
```

Python packages are locked in `uv.lock` and frontend packages in `package-lock.json`. The
Makefile expects Linux, macOS or WSL. On Windows, run `uv sync --locked --extra dev`, then
use the programs in `.venv\Scripts`.

### Access

Visitors get a read-only view of demo runs. Uploading competitors, starting runs, managing
schedules, deleting, and seeing your own results need the `ADMIN_TOKEN` (24+ characters):
use **Sign in** in the dashboard, or `Authorization: Bearer <token>` from a script. Without
an `ADMIN_TOKEN` nobody can sign in. There is one administrator and no user accounts.

### Dashboard

Seven pages, client-side routed, served by FastAPI from `frontend/dist`:

1. **Overview** — KPI tiles, engagement-over-time per competitor, posts/week.
2. **Formats & Topics** — performance tables + bar charts, keyword frequency-vs-performance quadrant scatter.
3. **Campaigns** — campaign cards with drill-down to member posts.
4. **Competitors** — per-competitor strategy profile cards (themes, mix, cadence, windows, positioning).
5. **Opportunities & Gaps** — white spaces, format opportunities, keyword quadrants, opportunity cards with hook/angle/structure.
6. **Calendar** — 30-day grid with an entry detail panel.
7. **Runs** — upload Excel, start a run (period + adapter), live stage progress, schedule management.

Dev mode: `cd frontend && npm run dev` (Vite on :5173, proxies `/api` to :8000).

### API

`GET /api/health` · `GET /api/auth/me` · `POST /api/auth/{login|logout}` · `POST /api/competitors/upload` · `GET/DELETE /api/competitors[/{id}]`
· `POST /api/runs` (202 + background pipeline) · `GET /api/runs[/{id}]` (status + stage
timings) · `GET /api/results/{run_id}/{summary|posts|formats|topics|keywords|campaigns|
profiles|cross|top-content|strategy|opportunities|calendar|diff}` · `GET
/api/exports/{run_id}.{json|xlsx}` · `GET/POST/DELETE /api/schedule` (EPIC-08).
Results routes return **404** for an unknown run (or one a visitor may not see) and **409**
(RFC 7807 body) while a run is still processing. `POST /api/runs` returns **409** while
another run is active. Going over a limit returns **413** or **429**.

## Documentation

- `docs/solution-design.md` — architecture, constraints, data model
- `docs/specs/` — one spec per epic (EPIC-01 … EPIC-08)
- `CLAUDE.md` — conventions for AI-assisted epic implementation

## Status

| Epic | Status |
|---|---|
| 01 Foundation (config, LLM router, prompt registry, DB, API skeleton) | ✅ |
| 02 Input & Data Layer | ✅ |
| 03 Intelligence Layer | ✅ |
| 04 Engagement & Campaigns | ✅ |
| 05 Strategy Mapping & Cross-Competitor | ✅ |
| 06 AI Strategy Layer | ✅ |
| 07 API & Dashboard | ✅ |
| 08 Continuous Loop | ✅ |

## Operating the continuous loop (EPIC-08)

The system is built to run on a schedule, not just on demand.

- **Schedules** — `POST /api/schedule {cron, period_days, adapter, enabled}` (or the panel
  on the **Runs** page). `cron` is a standard 5-field expression (Sunday is 0 or 7, server
  time); `@every 3600s` is also accepted. At most one run per 15 minutes and 20 schedules. Jobs are stored in the `schedules` table and (re)loaded into an
  `AsyncIOScheduler` on server start. Default suggestion: weekly (`0 6 * * 1`).
- **Overlap guard** — a scheduled trigger is skipped (with a log line) if any run is
  already `pending`/`running`.
- **Period diff** — after a run completes, the pipeline compares it with the latest earlier
  run that has the same period, data source and competitor filter: new/ended campaigns, emerging/fading keywords, topic & format engagement
  shifts, per-competitor profile changes. Stored as `insights.kind = period_diff` and
  surfaced as the **"What changed"** card + delta bars on the Overview page.
- **Change report & notify** — a short "what changed, what to do" narrative
  (`insights.kind = change_report`) is generated and pushed through a `Notifier`
  (`LogNotifier` by default; implement `notify(diff, report)` for email/Slack).
- **Auto strategy refresh** — when the count of material changes reaches
  `loop.refresh_shift_threshold`, the EPIC-06 strategy stage re-runs for the new run and
  the report records the pre-refresh pillars. All thresholds are in `config/app.yaml: loop`.

> **Compliance note:** automated scraping of LinkedIn violates LinkedIn's User
> Agreement. The Playwright adapter is disabled by default; the demo path uses
> synthetic/imported data. See `docs/solution-design.md` §7.
