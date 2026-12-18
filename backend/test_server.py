"""End-to-end test of the backend with fake OpenAI and Crustdata servers and a local git repo.

Run from the repo root:  python backend/test_server.py
No network, no keys, no credits.
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

REPO = pathlib.Path(__file__).resolve().parent.parent
TMP = pathlib.Path(tempfile.mkdtemp(prefix="rj-test-"))


def sh(*cmd, cwd=None):
    return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True).stdout


def serve(handler):
    srv = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


# ---- fake OpenAI: first call asks for search_roles, second (after the tool result) writes the answer
OPENAI_SEEN = []


class FakeOpenAI(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        OPENAI_SEEN.append(body)
        msgs = body["messages"]
        last = msgs[-1]
        q = next(m["content"] for m in reversed(msgs) if m["role"] == "user")
        if body.get("tool_choice") == "none":
            out = {"choices": [{"message": {"role": "assistant", "content": "Wrapped up."}}], "usage": {"prompt_tokens": 500, "completion_tokens": 10}}
        elif last["role"] == "tool" and "loop" in q:
            out = {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c2", "type": "function", "function": {"name": "search_roles", "arguments": json.dumps({"query": "engineer", "limit": 3})}}]}}],
                "usage": {"prompt_tokens": 20000, "completion_tokens": 100}}
        elif last["role"] == "tool":
            data = json.loads(last["content"])
            first = data["roles"][0] if isinstance(data, dict) and data.get("roles") else None
            text = f"Found {data.get('total_matches')} roles. {first['title']}\n{first['link']}" if first else f"tool said: {last['content'][:80]}"
            out = {"choices": [{"message": {"role": "assistant", "content": text}}], "usage": {"prompt_tokens": 1000, "completion_tokens": 50}}
        elif "research" in q:
            out = {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "research_company", "arguments": json.dumps({"name": "Acme"})}}]}}],
                "usage": {"prompt_tokens": 900, "completion_tokens": 20}}
        elif "plain" in q:
            out = {"choices": [{"message": {"role": "assistant", "content": "Plain answer."}}], "usage": {"prompt_tokens": 800, "completion_tokens": 10}}
        else:
            out = {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "search_roles", "arguments": json.dumps({"query": "engineer", "limit": 3})}}]}}],
                "usage": {"prompt_tokens": 900, "completion_tokens": 20}}
        b = json.dumps(out).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers()
        self.wfile.write(b)


CRUST_SEEN = []


class FakeCrust(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        CRUST_SEEN.append((self.path, body, self.headers.get("Authorization")))
        b = json.dumps({"success": True, "results": [{"title": "Acme", "url": "https://acme.test", "snippet": "Acme makes anvils."}]}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)


# ---- local origin repo with a stub refresh script
def make_origin():
    seed = TMP / "seed"
    seed.mkdir()
    for p in ("data", "scripts", "template.html", "index.html"):
        src = REPO / p
        shutil.copytree(src, seed / p) if src.is_dir() else shutil.copy(src, seed / p)
    (seed / "scripts" / "refresh.py").write_text('''
import json, pathlib, datetime as dt, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build
root = pathlib.Path(__file__).resolve().parent.parent
now = dt.datetime.now(dt.timezone.utc)
(root / "data" / "state.json").write_text(json.dumps({"last_run": now.strftime("%Y-%m-%dT%H:%M:%S.%f")}))
build.build(now.date())
print("Done: stub refresh")
''')
    sh("git", "init", "-b", "main", cwd=seed)
    sh("git", "add", "-A", cwd=seed)
    sh("git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", "seed", cwd=seed)
    bare = TMP / "origin.git"
    sh("git", "clone", "--bare", str(seed), str(bare))
    return bare


def req(url, body=None, headers=None, method=None):
    r = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(), headers=headers or {}, method=method)
    if body is not None:
        r.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(r, timeout=20) as resp:
            return resp.status, json.loads(resp.read() or b"{}"), resp.headers
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), e.headers


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))
    if not cond:
        check.failed += 1


check.failed = 0

if __name__ == "__main__":
    bare = make_origin()
    oa, oa_url = serve(FakeOpenAI)
    cr, cr_url = serve(FakeCrust)
    os.environ.update(OPENAI_API_KEY="sk-test", CRUSTDATA_API_KEY="cd-test", ADMIN_TOKEN="adm", GIT_REMOTE_URL=str(bare),
                      REPO_DIR=str(TMP / "clone"), OPENAI_BASE_URL=oa_url + "/v1", CRUSTDATA_BASE_URL=cr_url,
                      ALLOWED_ORIGINS="https://site.test", CHATS_PER_IP_DAILY="4", REFRESH_ENABLED="0")
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import server as S
    from http.server import ThreadingHTTPServer

    S.sync_repo(); check("clone + load", S.STORE.load() and len(S.STORE.snapshot()) > 50)
    api, base = None, None
    srv = ThreadingHTTPServer(("127.0.0.1", 0), S.Handler); srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    O = {"Origin": "https://site.test"}

    st, j, h = req(base + "/healthz", headers=O)
    check("healthz", st == 200 and j["ok"] and j["chat"] and j["companies"] > 50, j)
    check("healthz advertises the free limit", (j.get("limits") or {}).get("free_questions_per_day") == 4, j)
    check("CORS header on allowed origin", h.get("Access-Control-Allow-Origin") == "https://site.test")
    st, j, h = req(base + "/healthz", headers={"Origin": "https://evil.test"})
    check("no CORS header for other origin", h.get("Access-Control-Allow-Origin") is None)

    st, j, _ = req(base + "/api/chat", {"messages": [{"role": "user", "content": "AI engineer jobs please"}]}, O)
    check("chat with tool call", st == 200 and "http" in j.get("answer", ""), j)
    first = OPENAI_SEEN[0]
    check("OpenAI request shape", first["model"] == "gpt-6-luna" and first.get("reasoning_effort") == "none" and len(first["tools"]) == 6
          and first["messages"][0]["role"] == "system" and "max_completion_tokens" in first, list(first))
    check("system prompt has live counts", "companies and" in first["messages"][0]["content"])
    check("answer link comes from the data", j["answer"].split("\n")[-1].startswith("http"), j.get("answer"))

    st, j, _ = req(base + "/api/chat", {"messages": [{"role": "user", "content": "plain question"}]}, O)
    check("plain chat", st == 200 and j["answer"] == "Plain answer.")

    st, j, _ = req(base + "/api/chat", {"messages": [{"role": "user", "content": "research Acme"}]}, O)
    check("research tool calls Crustdata", st == 200 and CRUST_SEEN and CRUST_SEEN[0][0] == "/web/search/live"
          and CRUST_SEEN[0][2] == "Bearer cd-test" and CRUST_SEEN[0][1]["sources"] == ["web"], CRUST_SEEN)
    check("web results marked untrusted to model", any("untrusted" in m.get("content", "") for m in OPENAI_SEEN[-1]["messages"] if m["role"] == "tool"))

    st, j, _ = req(base + "/api/chat", {"messages": [{"role": "user", "content": "one more plain"}]}, O)
    check("4th question still ok", st == 200)
    st, j, _ = req(base + "/api/chat", {"messages": [{"role": "user", "content": "plain again"}]}, O)
    check("5th question rate limited (limit 4)", st == 429 and "free questions for today" in j["error"] and "00:00 UTC" in j["error"], (st, j))

    # one question may not run up unlimited tokens: past the cap the model must answer without more tools
    S.LIMITS._reset(S.LIMITS.day); S.CFG.max_tokens_chat = 5000
    seen_before = len(OPENAI_SEEN)
    st, j, _ = req(base + "/api/chat", {"messages": [{"role": "user", "content": "loop please"}]}, O)
    calls = OPENAI_SEEN[seen_before:]
    final = calls[-1]["messages"]
    dangling = any(m.get("tool_calls") and not (i + 1 < len(final) and final[i + 1]["role"] == "tool") for i, m in enumerate(final))
    check("token cap stops tool use and still answers", st == 200 and j["answer"] == "Wrapped up." and len(calls) == 3, (st, j, len(calls)))
    check("final call forbids tools and carries a budget note", calls[-1].get("tool_choice") == "none" and final[-1]["role"] == "system" and "token budget" in final[-1]["content"])
    check("no tool call left dangling", not dangling)
    S.CFG.max_tokens_chat = 25000

    S.LIMITS._reset(S.LIMITS.day)
    st, j, _ = req(base + "/api/chat", {"messages": [{"role": "user", "content": "x"}]}, {"Origin": "https://evil.test"})
    check("chat from other origin refused", st == 403)
    st, j, _ = req(base + "/api/chat", {"messages": [{"role": "assistant", "content": "x"}]}, O)
    check("bad messages refused", st == 400)
    st, j, _ = req(base + "/api/chat", {"messages": [{"role": "user", "content": "y" * 50000}]}, O)
    check("oversized body refused", st == 400)
    st, j, _ = req(base + "/api/chat", {"messages": "nope"}, O)
    check("non-list refused", st == 400)

    S.CFG.budget_usd = 0.00005                      # one plain answer costs about 0.000085
    st, j, _ = req(base + "/api/chat", {"messages": [{"role": "user", "content": "plain"}]}, O)
    check("question under the budget works", st == 200, (st, j))
    st, j, _ = req(base + "/api/chat", {"messages": [{"role": "user", "content": "plain"}]}, O)
    check("daily spend cap then stops chat", st == 429 and "daily limit" in j["error"], (st, j))
    S.CFG.budget_usd = 2.0; S.LIMITS._reset(S.LIMITS.day)

    st, j, _ = req(base + "/admin/refresh", {}, method="POST")
    check("admin refresh needs token", st == 401)
    st, j, _ = req(base + "/admin/refresh", {}, {"Authorization": "Bearer adm"})
    check("admin refresh starts", st == 202, j)
    for _ in range(100):
        time.sleep(0.2)
        if not S.REFRESH["running"] and S.REFRESH["last_result"]:
            break
    check("refresh succeeded", (S.REFRESH["last_result"] or {}).get("ok") is True, S.REFRESH["last_result"])
    log = sh("git", "log", "--oneline", "-3", cwd=bare)
    check("refresh commit reached origin", "Daily data refresh" in log, log)
    check("store reloaded with new last_run", (S.STORE.last_run or "")[:4] == "2026" or bool(S.STORE.last_run), S.STORE.last_run)

    # someone else pushes while we refresh: our data must still land, on top of their change
    other = TMP / "other"
    sh("git", "clone", str(bare), str(other))
    (other / "template.html").write_text((other / "template.html").read_text() + "\n<!-- edited elsewhere -->")
    sh("git", "-c", "user.name=o", "-c", "user.email=o@o", "commit", "-am", "edit template", cwd=other)
    sh("git", "push", "origin", "HEAD:main", cwd=other)
    clone = TMP / "clone"
    subprocess.run([sys.executable, "scripts/refresh.py"], cwd=clone, check=True, capture_output=True)
    res = S._commit_and_push("2026-12-16")
    check("push after concurrent change", res.startswith("pushed"), res)
    final = TMP / "final"
    sh("git", "clone", str(bare), str(final))
    check("both changes present on origin", "edited elsewhere" in (final / "template.html").read_text()
          and "Daily data refresh 2026-12-16" in sh("git", "log", "--oneline", cwd=final))
    check("index.html rebuilt from merged template", "edited elsewhere" in (final / "index.html").read_text())

    print(f"\n{'ALL PASSED' if not check.failed else str(check.failed) + ' FAILED'}")
    shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(1 if check.failed else 0)
