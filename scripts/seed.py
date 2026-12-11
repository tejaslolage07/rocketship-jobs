"""Load data/companies.json into Supabase Postgres.

Usage:
  pip install -r scripts/requirements.txt
  DATABASE_URL="postgresql://..." python scripts/seed.py

DATABASE_URL is the connection string from Supabase (Project settings > Database).
Never commit it; set it as an environment variable or a GitHub secret.
"""
import json, os, sys, pathlib
import psycopg

ROOT = pathlib.Path(__file__).resolve().parent.parent
url = os.environ.get("DATABASE_URL")
if not url:
    sys.exit("Set DATABASE_URL first")

companies = json.loads((ROOT / "data" / "companies.json").read_text())
ROUND = {"Pre-seed": "pre_seed", "Seed": "seed", "Series A": "series_a", "Series B": "series_b",
         "Series C": "series_c", "Series D": "series_d", "Series E": "series_e"}

with psycopg.connect(url) as conn, conn.cursor() as cur:
    for c in companies:
        cid = c.get("domain") or c["name"].lower().replace(" ", "-")
        cur.execute("""
            insert into companies (id, name, domain, one_liner, description, founded_year, industries,
              headcount, growth_6m_pct, latest_round, latest_round_date, latest_round_usd,
              total_raised_usd, investors, updated_at)
            values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, now())
            on conflict (id) do update set name=excluded.name, one_liner=excluded.one_liner,
              description=excluded.description, founded_year=excluded.founded_year,
              industries=excluded.industries, headcount=excluded.headcount,
              growth_6m_pct=excluded.growth_6m_pct, latest_round=excluded.latest_round,
              latest_round_date=excluded.latest_round_date, latest_round_usd=excluded.latest_round_usd,
              total_raised_usd=excluded.total_raised_usd, investors=excluded.investors, updated_at=now()
        """, (cid, c["name"], c.get("domain") or None, c.get("one"), c.get("desc"), c.get("founded"),
              c.get("industries") or [], c.get("headcount"), c.get("g6"),
              ROUND.get(c.get("round"), c.get("round")), c.get("lastDate"), c.get("lastAmt"),
              c.get("raised"), c.get("investors") or []))
        hist = c.get("hist") or {}
        for month, n in hist.get("ts", []):
            cur.execute("""insert into headcount_monthly (company_id, month, employees) values (%s,%s,%s)
                           on conflict (company_id, month) do update set employees=excluded.employees""",
                        (cid, f"{month}-01", n))
        for r in hist.get("fr", []):
            if not r.get("d"):
                continue
            cur.execute("""insert into funding_rounds (company_id, round_date, round_type, amount_usd, lead_investors)
                           values (%s,%s,%s,%s,%s) on conflict (company_id, round_date, round_type) do nothing""",
                        (cid, r["d"], r.get("r"), r.get("a"), r.get("l") if isinstance(r.get("l"), str) else None))
        for j in c["jobs"]:
            cur.execute("""insert into jobs (company_id, title, url, city, location_raw, workplace_type, role_type, posted_at)
                           values (%s,%s,%s,%s,%s,%s,%s,%s)
                           on conflict (url) do update set title=excluded.title, city=excluded.city,
                             workplace_type=excluded.workplace_type, role_type=excluded.role_type""",
                        (cid, j["t"], j["url"], j["city"], j.get("loc"), j.get("wp") or None, j["f"], j.get("d") or None))
    conn.commit()
print(f"Loaded {len(companies)} companies")
