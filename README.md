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

## Daily refresh

`.github/workflows/refresh.yml` runs `scripts/refresh.py` every morning (05:47 IST) and on demand from the Actions tab. To save Crustdata credits it only fetches what changed since the last run (`data/state.json`):

1. Job listings added since the last run (about 0.03 credits each).
2. Companies that raised since the last run, found with a free count query, then refreshed (about 0.43 credits each).
3. New companies' details, and growth charts (2 credits each) only for companies that raised in the last 90 days.

It then drops roles older than 8 weeks and companies whose latest round is older than 6 months, checks job links for closed postings (free), rebuilds `index.html` and commits. Vercel redeploys on the push. Spending is capped per run by `MAX_CREDITS` (default 25).

Setup: add the repository secret `CRUSTDATA_API_KEY` (Settings > Secrets and variables > Actions). Optionally add a repository variable `MAX_CREDITS`.

## Rebuild by hand

`python scripts/build.py` rebuilds `index.html` from `template.html` and `data/companies.json`.

## Database (Supabase)

- `supabase/migrations/0001_init.sql`: tables for companies, funding rounds, monthly headcount and jobs, with public read-only access (Row Level Security).
- `scripts/seed.py`: loads `data/companies.json` into the database. Run with `DATABASE_URL` set to the Supabase connection string (never commit it).

## Deploy

It's a static site: `index.html` at the repo root, no build step. On Vercel, import the repo with Framework Preset "Other" and leave the build command empty.

## Notes

The "Ask Claude" chat and live chart loading only work when the page is opened as a Claude artifact, with the Crustdata connector connected. On any other host they're hidden automatically; the board, filters, saved growth charts and shortlist all work.

Built by Tejas Lolage.
