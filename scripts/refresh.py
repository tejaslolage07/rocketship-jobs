"""Daily incremental refresh of Rocketship Jobs data from Crustdata.

Only fetches what changed since the last run, to save credits:
  1. New job listings added since the last run (job search, 0.03 credits/result).
  2. Companies that raised since the last run, found with a free aggregation query,
     then refreshed with company search (about 0.43 credits/company).
  3. Brand-new companies from step 1: company search for details, and company
     enrich (2 credits) for a growth chart only if they raised in the last 90 days.
Then it drops old roles and companies outside the funding window, checks job links
(free, no Crustdata), and rebuilds index.html.

Environment:
  CRUSTDATA_API_KEY  required (store as a GitHub secret, never commit it)
  MAX_CREDITS        optional spend cap per run, default 25
  DRY_RUN=1          optional: print what would be fetched, spend nothing, write nothing
"""
from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "companies.json"
STATE = ROOT / "data" / "state.json"
API = "https://api.crustdata.com"

FUNDING_WINDOW_DAYS = 183      # companies whose latest round is within ~6 months
JOB_MAX_AGE_DAYS = 56          # keep roles posted in the last 8 weeks
CHART_WINDOW_DAYS = 90         # enrich (growth chart) only for very recent raises
ROUNDS = ["pre_seed", "seed", "series_a", "series_b", "series_c", "series_d", "series_e"]
EXCLUDE_DOMAINS = ["mercor.com"]
MAX_HEADCOUNT = 5000

COST = {"job": 0.03, "company_search": 0.43, "enrich": 2.0}
ROUND_LABEL = {"pre_seed": "Pre-seed", "seed": "Seed", "series_a": "Series A", "series_b": "Series B",
               "series_c": "Series C", "series_d": "Series D", "series_e": "Series E"}


# ---------------------------------------------------------------- API helpers
class Budget:
    def __init__(self, cap: float):
        self.cap, self.spent = cap, 0.0

    def can(self, credits: float) -> bool:
        return self.spent + credits <= self.cap

    def add(self, credits: float) -> None:
        self.spent += credits


def call(path: str, body: dict, key: str, tries: int = 4) -> dict | list:
    req = urllib.request.Request(
        API + path, data=json.dumps(body).encode(), method="POST",
        headers={"Authorization": f"Bearer {key}", "x-api-version": "2025-11-01",
                 "Content-Type": "application/json", "Accept": "application/json"})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < tries - 1:
                wait = int(e.headers.get("Retry-After") or 20)
                print(f"  rate limited, waiting {wait}s")
                time.sleep(wait)
                continue
            raise SystemExit(f"Crustdata {path} failed: HTTP {e.code} {e.read()[:300]!r}")
    raise SystemExit(f"Crustdata {path} failed after {tries} tries")


def g(obj, path, default=None):
    for k in path.split("."):
        if not isinstance(obj, dict):
            return default
        obj = obj.get(k)
    return default if obj is None else obj


# ---------------------------------------------------------------- normalising
def norm_city(city: str | None, raw: str | None, workplace: str | None) -> str:
    s = f"{city or ''} {raw or ''}".lower()
    if re.search(r"bengal|bangal", s): return "Bengaluru"
    if re.search(r"noida|gurug|gurgaon|delhi|gautam budh|faridabad|ghaziabad", s): return "Delhi NCR"
    if re.search(r"mumbai|thane", s): return "Mumbai"
    if "hyderabad" in s: return "Hyderabad"
    if "pune" in s: return "Pune"
    if "chennai" in s: return "Chennai"
    if "remote" in s or (workplace or "").lower() == "remote": return "Remote"
    if s.strip() in ("", "india", "india india"): return "India (city not listed)"
    return "Other cities"


def role_family(title: str, category: str | None) -> str:
    c, t = (category or "").lower(), title.lower()
    if re.search(r"engineer|security|platform|devel|\bai\b|vision|data|^it$|tech", c): return "Engineering & Data"
    if "product" in c: return "Product"
    if "design" in c: return "Design"
    if re.search(r"sales|market|growth|go to|business|gtm|partner", c): return "Sales, Marketing & Growth"
    if re.search(r"operat|supply|scm|manufact|finance|people|hr|legal|project", c): return "Operations & Business"
    if re.search(r"engineer|developer|sde|scientist|machine learning|\bml\b|data|devops|sre|architect|backend|frontend|full.?stack|\bqa\b|test|firmware|embedded|software|\bai\b|tech lead", t): return "Engineering & Data"
    if "product" in t: return "Product"
    if re.search(r"design|\bux\b|\bui\b", t): return "Design"
    if re.search(r"sales|account exec|marketing|growth|business develop|\bbdr\b|\bsdr\b|partnership|copy|creative|content|video", t): return "Sales, Marketing & Growth"
    if re.search(r"operat|finance|account|\bhr\b|human resources|people|talent|recruit|legal|supply|procure|admin|manager|customer|supervisor|analys", t): return "Operations & Business"
    return "Other"


VERB = re.compile(r"\b(is an?|is the|are an?|builds?|provides?|offers?|helps?|enables?|develops?|makes?|platform|creates?|delivers?|designs?|manufactur\w*|powers?)\b", re.I)


def one_liner(desc: str | None) -> str:
    if not desc:
        return ""
    d = re.sub(r"\s+", " ", desc).strip()
    sents = re.split(r"(?<=[.!?])\s+(?=[A-Z])|(?<=[a-z][.!?])(?=[A-Z])", d)
    pick = next((s for s in sents[:6] if VERB.search(s) and 40 < len(s) < 320), sents[0]).strip()
    return pick if len(pick) <= 170 else pick[:167].rsplit(" ", 1)[0] + "…"


def job_record(j: dict) -> dict:
    title = g(j, "job_details.title", "")
    wp = g(j, "job_details.workplace_type", "")
    raw = g(j, "location.raw", "")
    return {"t": title, "f": role_family(title, g(j, "job_details.category")),
            "city": norm_city(g(j, "location.city"), raw, wp), "loc": raw, "wp": wp,
            "url": g(j, "job_details.url", ""), "d": str(g(j, "metadata.date_added", ""))[:10],
            "id": j.get("crustdata_job_id")}


def apply_company_search(c: dict, s: dict) -> None:
    bi, f, h = s.get("basic_info") or {}, s.get("funding") or {}, s.get("headcount") or {}
    c["desc"] = re.sub(r"\s+", " ", bi.get("description") or "").strip()[:900]
    c["one"] = one_liner(bi.get("description"))
    c["founded"] = bi.get("year_founded")
    if f.get("last_round_type"):
        c["round"] = ROUND_LABEL.get(f["last_round_type"], f["last_round_type"].replace("_", " ").title())
    c["lastAmt"] = f.get("last_round_amount_usd")
    c["lastDate"] = f.get("last_fundraise_date")
    c["investors"] = (f.get("investors") or [])[:6]
    if f.get("total_investment_usd"):
        c["raised"] = f["total_investment_usd"]
    gp = h.get("growth_percent") or {}
    g6 = gp.get("6m", gp.get("six_months"))
    c["g6"] = round(g6) if g6 is not None else None
    if h.get("total"):
        c["headcount"] = h["total"]


def apply_enrich(c: dict, cd: dict) -> None:
    months = {}
    for p in g(cd, "headcount.timeseries", []) or []:
        if p.get("employee_count") is not None:
            months[str(p["date"])[:7]] = p["employee_count"]
    rounds = []
    for m in g(cd, "funding.milestones", []) or []:
        if m.get("is_fund"):
            continue
        lead = m.get("lead_investors") or m.get("investors")
        rounds.append({"d": str(m.get("funding_date") or m.get("date") or "")[:10], "a": m.get("amount_usd"),
                       "r": m.get("round_type"), "l": lead if isinstance(lead, str) else None})
    c["hist"] = {"ts": sorted(months.items()), "fr": sorted(rounds, key=lambda r: r["d"])}


# ---------------------------------------------------------------- link check
CLOSED_MARKERS = ("no longer accepting applications", "job is no longer available", "this job has expired",
                  "position has been filled", "job not found", "posting is closed")


def link_open(url: str) -> bool | None:
    """True = looks open, False = closed, None = couldn't tell (keep it)."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (RocketshipJobs link checker)"})
        with urllib.request.urlopen(req, timeout=15) as r:
            body = r.read(400_000).decode("utf-8", "ignore").lower()
        return not any(m in body for m in CLOSED_MARKERS)
    except urllib.error.HTTPError as e:
        return False if e.code in (404, 410) else None
    except Exception:
        return None


# ---------------------------------------------------------------- main
def main() -> None:
    key = os.environ.get("CRUSTDATA_API_KEY", "")
    dry = os.environ.get("DRY_RUN") == "1"
    if not key and not dry:
        sys.exit("Set CRUSTDATA_API_KEY")
    budget = Budget(float(os.environ.get("MAX_CREDITS", "25")))
    now = dt.datetime.now(dt.timezone.utc)
    today = now.date()
    state = json.loads(STATE.read_text()) if STATE.exists() else {"last_run": "2026-12-10T00:00:00"}
    since = state["last_run"]
    fund_from = (today - dt.timedelta(days=FUNDING_WINDOW_DAYS)).isoformat()
    companies = json.loads(DATA.read_text())
    by_domain = {c["domain"]: c for c in companies if c.get("domain")}
    print(f"Refreshing since {since}; funding window from {fund_from}; cap {budget.cap} credits")

    base_filters = [
        {"field": "location.country", "type": "in", "value": ["India", "IND"]},
        {"field": "company.funding.last_fundraise_date", "type": "=>", "value": fund_from},
        {"field": "company.funding.last_round_type", "type": "in", "value": ROUNDS},
        {"field": "company.basic_info.primary_domain", "type": "not_in", "value": EXCLUDE_DOMAINS},
    ]
    if dry:
        print("DRY_RUN: would fetch jobs added since", since, "and companies funded since", since)
        return

    # 1) new job listings since the last run (free count first, then paid pages)
    jfilter = {"op": "and", "conditions": base_filters + [
        {"field": "metadata.date_added", "type": "=>", "value": since}]}
    total = call("/job/search", {"filters": jfilter, "limit": 0, "aggregations": [{"type": "count"}]}, key)
    print(f"New listings since last run: {total.get('total_count')}")
    fields = ["crustdata_job_id", "job_details.title", "job_details.url", "job_details.category",
              "job_details.workplace_type", "location.city", "location.raw", "metadata.date_added",
              "company.basic_info.name", "company.basic_info.primary_domain", "company.basic_info.industries",
              "company.headcount.total", "company.funding.last_round_type", "company.funding.total_investment_usd"]
    new_jobs, cursor = [], None
    while True:
        page = 200
        if not budget.can(page * COST["job"]):
            page = int((budget.cap - budget.spent) / COST["job"])
            if page < 1:
                print("  credit cap reached while fetching jobs")
                break
        body = {"filters": jfilter, "limit": page, "fields": fields,
                "sorts": [{"field": "metadata.date_added", "order": "desc"}]}
        if cursor:
            body["cursor"] = cursor
        res = call("/job/search", body, key)
        rows = res.get("job_listings") or []
        budget.add(len(rows) * COST["job"])
        new_jobs += rows
        cursor = res.get("next_cursor")
        if not cursor or not rows:
            break
    print(f"Fetched {len(new_jobs)} new listings")

    # 2) attach jobs to known companies; collect unknown companies
    unknown: dict[str, dict] = {}
    for j in new_jobs:
        dom = g(j, "company.basic_info.primary_domain")
        if not dom or (g(j, "company.headcount.total") or 0) > MAX_HEADCOUNT:
            continue
        rec = job_record(j)
        if not rec["url"]:
            continue
        if dom in by_domain:
            by_domain[dom]["jobs"].append(rec)
        else:
            u = unknown.setdefault(dom, {"name": g(j, "company.basic_info.name", dom), "domain": dom,
                                         "industries": g(j, "company.basic_info.industries", []) or [],
                                         "round": ROUND_LABEL.get(g(j, "company.funding.last_round_type"), "Round"),
                                         "raised": g(j, "company.funding.total_investment_usd"),
                                         "headcount": g(j, "company.headcount.total"), "jobs": []})
            u["jobs"].append(rec)

    # 3) companies that raised since the last run (free aggregation), plus new companies
    agg = call("/job/search", {"filters": {"op": "and", "conditions": base_filters[:1] + [
        {"field": "company.funding.last_fundraise_date", "type": "=>", "value": since[:10]},
        {"field": "company.funding.last_round_type", "type": "in", "value": ROUNDS}]},
        "limit": 0, "aggregations": [{"type": "group_by", "field": "company.basic_info.primary_domain",
                                      "agg": "count", "size": 500}]}, key)
    raised_now = set()
    for a in agg.get("aggregations") or []:
        for b in a.get("buckets") or a.get("values") or []:
            k = b.get("key") or b.get("value")
            if k:
                raised_now.add(k)
    to_search = list(unknown) + [d for d in raised_now if d in by_domain]
    print(f"Companies to look up: {len(unknown)} new, {len(to_search) - len(unknown)} with new funding")

    found = {}
    for i in range(0, len(to_search), 50):
        chunk = to_search[i:i + 50]
        if not budget.can(len(chunk) * 1.5 * COST["company_search"]):
            print("  credit cap reached before company lookups")
            break
        res = call("/company/search", {
            "filters": {"field": "basic_info.primary_domain", "type": "in", "value": chunk},
            "fields": ["basic_info.primary_domain", "basic_info.name", "basic_info.description",
                       "basic_info.year_founded", "funding", "headcount"], "limit": len(chunk) * 2}, key)
        rows = res.get("companies") or []
        budget.add(len(rows) * COST["company_search"])
        for s in rows:
            dom = g(s, "basic_info.primary_domain")
            prev = found.get(dom)
            if not prev or (g(s, "headcount.total") or 0) > (g(prev, "headcount.total") or 0):
                found[dom] = s

    for dom, s in found.items():
        if dom in unknown:
            apply_company_search(unknown[dom], s)
            companies.append(unknown.pop(dom))
            by_domain[dom] = companies[-1]
        elif dom in by_domain:
            apply_company_search(by_domain[dom], s)
            by_domain[dom].pop("hist", None)      # funding changed: chart needs a refresh
    if unknown:
        print(f"  {len(unknown)} new companies skipped (budget or no match); their jobs come next run")

    # growth charts: enrich recent raises that have no chart, newest first, within budget
    chart_from = (today - dt.timedelta(days=CHART_WINDOW_DAYS)).isoformat()
    need = sorted([c for c in companies if c.get("domain") and not c.get("hist")
                   and (c.get("lastDate") or "") >= chart_from], key=lambda c: c.get("lastDate") or "", reverse=True)
    for i in range(0, len(need), 10):
        chunk = need[i:i + 10]
        if not budget.can(len(chunk) * COST["enrich"]):
            print(f"  {len(need) - i} growth charts left for a later run (credit cap)")
            break
        res = call("/company/enrich", {"domains": [c["domain"] for c in chunk], "fields": ["headcount", "funding"]}, key)
        budget.add(len(chunk) * COST["enrich"])
        for row in res if isinstance(res, list) else []:
            m = (row.get("matches") or [None])[0]
            c = by_domain.get(row.get("matched_on"))
            if m and c:
                apply_enrich(c, m.get("company_data") or {})

    # 4) prune: old roles, duplicate roles, companies outside the funding window or with no roles
    job_from = (today - dt.timedelta(days=JOB_MAX_AGE_DAYS)).isoformat()
    for c in companies:
        seen, keep = set(), []
        for j in sorted(c["jobs"], key=lambda j: j.get("d") or "", reverse=True):
            k = (j["t"].strip().lower(), j["city"])
            if k in seen or (j.get("d") or "") < job_from:
                continue
            seen.add(k)
            keep.append(j)
        c["jobs"] = keep
    companies = [c for c in companies if c["jobs"] and (c.get("lastDate") or fund_from) >= fund_from]

    # 5) link check (free): drop roles whose page says closed or returns 404/410
    checked = closed = 0
    deadline = time.time() + float(os.environ.get("LINK_CHECK_SECONDS", "600"))
    for c in companies:
        keep = []
        for j in c["jobs"]:
            if j.get("chk") == today.isoformat() or time.time() > deadline:
                keep.append(j)
                continue
            ok = link_open(j["url"])
            checked += 1
            if ok is False:
                closed += 1
                continue
            if ok:
                j["chk"] = today.isoformat()
            keep.append(j)
            time.sleep(0.3)
        c["jobs"] = keep
    companies = [c for c in companies if c["jobs"]]
    print(f"Link check: {checked} checked, {closed} closed and removed")

    # 6) save and rebuild
    DATA.write_text(json.dumps(companies, separators=(",", ":"), ensure_ascii=False))
    STATE.write_text(json.dumps({"last_run": now.strftime("%Y-%m-%dT%H:%M:%S"),
                                 "credits_spent_last_run": round(budget.spent, 2)}, indent=1))
    build.build(today)
    print(f"Done: {len(companies)} companies, {sum(len(c['jobs']) for c in companies)} roles, "
          f"about {budget.spent:.2f} credits spent")


if __name__ == "__main__":
    main()
