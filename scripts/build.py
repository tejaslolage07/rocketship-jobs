"""Build index.html from template.html and data/companies.json.

Usage: python scripts/build.py [YYYY-MM-DD]
The date (default: today, UTC) is shown as "last updated" and used to work out
how old each role is and which funding window each company falls in.
"""
import datetime as dt
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
# Public URL of the backend on Fly.io (backend/fly.toml app name). Change it here if you rename the Fly app.
API_BASE = "https://rocketship-jobs-api.fly.dev"


def funding_window(last_date: str | None, today: dt.date) -> str:
    if not last_date:
        return "last6m"
    days = (today - dt.date.fromisoformat(last_date[:10])).days
    if days <= 30:
        return "last30"
    if days <= 90:
        return "last90"
    return "last6m"


def build(today: dt.date | None = None) -> None:
    today = today or dt.datetime.now(dt.timezone.utc).date()
    companies = json.loads((ROOT / "data" / "companies.json").read_text())
    for c in companies:
        c["window"] = funding_window(c.get("lastDate"), today)
    data = json.dumps(companies, separators=(",", ":"), ensure_ascii=False).replace("<", "\\u003c")
    html = (ROOT / "template.html").read_text()
    html = (html.replace("__DATA__", data)
                .replace("__UPDATED_LONG__", f"{today.day} {today.strftime('%B %Y')}")
                .replace("__UPDATED__", today.isoformat())
                .replace("__API__", API_BASE))
    (ROOT / "index.html").write_text(html)
    print(f"Built index.html: {len(companies)} companies, "
          f"{sum(len(c['jobs']) for c in companies)} roles, updated {today}")


if __name__ == "__main__":
    build(dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else None)
