# Rocketship Jobs

Just raised, now hiring. A job board for India that lists startups which raised a round since June 2026 and are hiring now, ranked by team growth. Built on Crustdata's company, funding and job APIs.

## What's here

- `index.html`: the full single-page app, with data embedded. Open it in a browser.
- `template.html`: the same page with a `__DATA__` placeholder, for rebuilding with fresh data.
- `pricing.html`: pricing for job seekers and recruiting agencies, with monthly/yearly billing and six currencies.
- `buy.html`: checkout preview. No payment provider is connected yet; nothing is charged or sent.
- `data/companies.json`: the dataset (110 companies, 378 roles) as of 10 Dec 2026.

## Data

- Jobs: Crustdata job search API. India, added on or after 15 Oct 2026, at companies whose latest round (pre-seed to Series E) closed on or after 1 Jun 2026. Excludes companies over 5,000 people and Mercor.
- Company details: Crustdata company search API (description, latest round, investors, 6-month team growth).
- Growth charts: Crustdata company enrich API (monthly headcount and funding rounds), saved for companies that raised in the last 90 days.

## Backend (Fly.io): chat and daily refresh

`backend/server.py` is one small Python service (standard library only) that does two jobs:

- **Chat**: `POST /api/chat` answers questions about the data with an OpenAI model (`gpt-6-luna`) and tools that read the dataset (search roles, find companies, company details, project stats) and, when asked about a company the data doesn't explain, one live Crustdata web search or page read per question. The page shows the chat when the backend is up (it checks `/healthz`) and hides it otherwise. Inside Claude the page still uses Claude directly.
- **Daily refresh**: every day at 05:47 IST (00:17 UTC) it pulls the repo, runs `scripts/refresh.py`, commits `data/companies.json`, `data/state.json` and `index.html`, and pushes. Vercel redeploys on the push. If the machine was down at that time it catches up when it starts. `POST /admin/refresh` (with `ADMIN_TOKEN`) runs it on demand.

To save Crustdata credits it only fetches what changed since the last run (`data/state.json`):

1. Job listings added since the last run (about 0.03 credits each).
2. Companies that raised since the last run, found with a free count query, then refreshed (about 0.43 credits each).
3. New companies' details, and growth charts (2 credits each) only for companies that raised in the last 90 days.

It then drops roles older than 8 weeks and companies whose latest round is older than 6 months, checks job links for closed postings (free), and rebuilds `index.html`. Spending is capped per run by `MAX_CREDITS` (default 25).

**Spending guards** (reset 00:00 UTC; set in `backend/fly.toml`): 30 questions per visitor per day, 500 per day overall, 5 live research calls per visitor and 100 overall per day, and a daily OpenAI budget of $2 (estimated from token counts). The chat only accepts requests from `ALLOWED_ORIGINS` (add a custom domain there if you add one).

### Deploy

You need `flyctl` (https://fly.io/docs/flyctl/install/) and three secrets: an OpenAI key, a Crustdata key, and a GitHub fine-grained token limited to this repo with Contents: Read and write.

```
fly auth login
cd backend
fly apps create rocketship-jobs-api      # names are global: if taken, pick another, then edit app in fly.toml and API_BASE in scripts/build.py
fly secrets set OPENAI_API_KEY=... CRUSTDATA_API_KEY=... GITHUB_TOKEN=... ADMIN_TOKEN=$(openssl rand -hex 24)
fly deploy
curl https://rocketship-jobs-api.fly.dev/healthz
```

After that, add the repo secret `FLY_API_TOKEN` (`fly tokens create deploy`) to deploy automatically whenever `backend/` changes. It runs one always-on `shared-cpu-1x` 256 MB machine in Mumbai (about $2 a month, unless your Fly account still has the older free allowance).

Test everything locally with no network or keys: `python backend/test_server.py`.

`.github/workflows/refresh.yml` is a manual fallback for the same refresh (Actions tab, "Run workflow"). Don't schedule it while the backend is running.

## Rebuild by hand

`python scripts/build.py` rebuilds `index.html` from `template.html` and `data/companies.json`.

## Database (Supabase)

- `supabase/migrations/0001_init.sql`: tables for companies, funding rounds, monthly headcount and jobs, with public read-only access (Row Level Security).
- `scripts/seed.py`: loads `data/companies.json` into the database. Run with `DATABASE_URL` set to the Supabase connection string (never commit it).

## Deploy

It's a static site: `index.html` at the repo root, no build step. On Vercel, import the repo with Framework Preset "Other" and leave the build command empty.

## Notes

Inside Claude (as an artifact with the Crustdata connector) the chat and live chart loading use Claude directly. On any other host the chat uses the Fly backend when it is up; live chart loading stays hidden. The board, filters, saved growth charts and shortlist work everywhere.

Built by Tejas Lolage.
