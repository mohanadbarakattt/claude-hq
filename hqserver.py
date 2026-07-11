#!/usr/bin/env python3
"""Claude HQ — local control-panel server (stdlib only, binds 127.0.0.1).

Run:  python3 hqserver.py [--port 8765]
"""
import json, os, re, glob, subprocess, threading, sys
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote

import hq  # sibling module

HOME = os.path.expanduser("~")
CLAUDE_DIR = os.path.join(HOME, ".claude")
MEMORY_DIR = os.path.join(CLAUDE_DIR, "projects", "-Users-" + os.path.basename(HOME), "memory")
PROJECTS_ROOT = os.path.join(HOME, "projects")
HQ_DIR = os.path.dirname(os.path.abspath(__file__))

# Only these roots are readable/writable through the file API.
ALLOWED_ROOTS = [os.path.join(CLAUDE_DIR, "agents"), os.path.join(CLAUDE_DIR, "skills"),
                 MEMORY_DIR, os.path.join(CLAUDE_DIR, "hq"), os.path.join(CLAUDE_DIR, "CLAUDE.md")]

def safe_path(p):
    rp = os.path.realpath(os.path.expanduser(p))
    return any(rp == os.path.realpath(r) or rp.startswith(os.path.realpath(r) + os.sep)
               for r in ALLOWED_ROOTS)

# ---------------------------------------------------------------- providers / council

PROVIDERS = {
    "gemini":  {"label": "Gemini CLI", "cmd": lambda p: ["gemini", "-p", p]},
    "qwen3":   {"label": "Ollama qwen3:8b (local)", "cmd": lambda p: ["ollama", "run", "qwen3:8b", p]},
    "kimi":    {"label": "Ollama kimi-k2.5 (cloud)", "cmd": lambda p: ["ollama", "run", "kimi-k2.5:cloud", p]},
    "glm":     {"label": "Ollama glm-4.7 (cloud)", "cmd": lambda p: ["ollama", "run", "glm-4.7:cloud", p]},
}

def which(binname):
    return any(os.access(os.path.join(d, binname), os.X_OK)
               for d in os.environ.get("PATH", "").split(":"))

def detect_providers():
    out = []
    for key, p in PROVIDERS.items():
        binname = p["cmd"]("x")[0]
        out.append({"id": key, "label": p["label"], "available": which(binname)})
    return out

def run_provider(key, prompt, timeout=120):
    try:
        r = subprocess.run(PROVIDERS[key]["cmd"](prompt), capture_output=True,
                           text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        txt = (r.stdout or "").strip() or (r.stderr or "").strip()[:2000]
        txt = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", txt)  # strip ANSI control codes (ollama)
        return {"id": key, "ok": r.returncode == 0, "answer": txt[:8000]}
    except subprocess.TimeoutExpired:
        return {"id": key, "ok": False, "answer": f"(timed out after {timeout}s)"}
    except FileNotFoundError:
        return {"id": key, "ok": False, "answer": "(CLI not installed)"}

def council(prompt, keys):
    results, threads = [], []
    for k in keys:
        if k not in PROVIDERS:
            continue
        t = threading.Thread(target=lambda k=k: results.append(run_provider(k, prompt)))
        t.start(); threads.append(t)
    for t in threads:
        t.join()
    return results

# ---------------------------------------------------------------- data endpoints

def api_overview(days):
    a = hq.collect_usage(days)
    return {
        "win5h": sum(a["win5h"].values()), "win7d": sum(a["win7d"].values()),
        "total": a["total"], "msgs": a["msgs"], "days": days,
        "win5h_detail": dict(a["win5h"]), "win7d_detail": dict(a["win7d"]),
        "by_model": {m: dict(b) for m, b in a["by_model"].items()},
        "by_day": [{"day": d, "models": dict(a["by_day_model"][d])} for d in sorted(a["by_day"])],
        "by_project": sorted(a["by_project"].items(), key=lambda x: -x[1])[:15],
    }

def api_projects():
    a = hq.collect_usage(30)
    costs = {p.split("-")[-1].lower(): c for p, c in a["by_project"].items()}
    out = []
    for d in sorted(glob.glob(os.path.join(PROJECTS_ROOT, "*"))):
        if not os.path.isdir(d):
            continue
        name = os.path.basename(d)
        info = {"name": name, "path": d.replace(HOME, "~"), "git": None, "cost30d": 0.0}
        for key, c in costs.items():
            if key and key in name.lower().replace("-", ""):
                info["cost30d"] = round(c, 2)
        try:
            br = subprocess.run(["git", "-C", d, "branch", "--show-current"],
                                capture_output=True, text=True, timeout=5).stdout.strip()
            last = subprocess.run(["git", "-C", d, "log", "-1", "--format=%cr · %s"],
                                  capture_output=True, text=True, timeout=5).stdout.strip()
            dirty = subprocess.run(["git", "-C", d, "status", "--porcelain"],
                                   capture_output=True, text=True, timeout=5).stdout.strip()
            if br or last:
                info["git"] = {"branch": br, "last": last[:90], "dirty": bool(dirty)}
        except (subprocess.TimeoutExpired, OSError):
            pass
        out.append(info)
    return out

def api_sessions(n):
    items = sorted(hq.iter_transcripts(), key=lambda x: -x[1].timestamp())[:n]
    out = []
    for path, mtime in items:
        sid = os.path.splitext(os.path.basename(path))[0]
        if sid.startswith(("agent-", "wf_")):
            continue
        out.append({"sid": sid, "project": hq.project_of(path),
                    "mtime": mtime.astimezone().strftime("%Y-%m-%d %H:%M"),
                    "first": (hq.session_meta(path) or "")[:140]})
    return out

def api_search(q, n=12):
    """Reuse hq search logic but return JSON."""
    terms = [t for t in re.findall(r"\w+", q.lower()) if t not in hq.STOPWORDS]
    hits = []
    for path, mtime in hq.iter_transcripts():
        sid = os.path.splitext(os.path.basename(path))[0]
        for m in hq.iter_messages(path):
            low = m["text"].lower()
            score = sum(low.count(t) for t in terms)
            if score == 0 or not terms or terms[0] not in low:
                continue
            idx = min((low.find(t) for t in terms if t in low), default=0)
            hits.append({"score": score, "sid": sid, "project": hq.project_of(path),
                         "date": mtime.astimezone().strftime("%m-%d"), "role": m["role"],
                         "snippet": re.sub(r"\s+", " ", m["text"][max(0, idx-80):idx+220]).strip()})
    hits.sort(key=lambda h: -h["score"])
    seen, out = set(), []
    for h in hits:
        k = (h["sid"], h["snippet"][:40])
        if k in seen:
            continue
        seen.add(k); out.append(h)
        if len(out) >= n:
            break
    return out

def api_tree():
    def ls(root, kind):
        return [{"name": os.path.relpath(f, root), "path": f.replace(HOME, "~"), "kind": kind}
                for f in sorted(glob.glob(os.path.join(root, "**", "*.md"), recursive=True))]
    tree = {"agents": ls(os.path.join(CLAUDE_DIR, "agents"), "agent"),
            "skills": ls(os.path.join(CLAUDE_DIR, "skills"), "skill"),
            "memory": ls(MEMORY_DIR, "memory"),
            "policy": [{"name": "CLAUDE.md (global policy)", "path": "~/.claude/CLAUDE.md", "kind": "policy"}]}
    return tree

def api_session_text(sid):
    for path, _ in hq.iter_transcripts():
        if os.path.basename(path).startswith(sid):
            blocks = []
            total = 0
            for m in hq.iter_messages(path):
                blocks.append({"role": m["role"], "text": m["text"][:4000]})
                total += len(m["text"])
                if total > 150000:
                    break
            return blocks
    return []

def parse_frontmatter(path):
    """Return (name, description) from a markdown file's YAML frontmatter."""
    try:
        with open(path, errors="replace") as f:
            txt = f.read(4000)
    except OSError:
        return None, None
    m = re.match(r"(?s)^---\n(.*?)\n---", txt)
    if not m:
        return None, None
    fm = m.group(1)
    name = re.search(r"^name:\s*(.+)$", fm, re.M)
    desc = re.search(r"^description:\s*(.+?)(?:\n[a-z_]+:|\Z)", fm, re.M | re.S)
    return (name.group(1).strip() if name else None,
            re.sub(r"\s+", " ", desc.group(1)).strip()[:220] if desc else None)

def api_catalog():
    cat = {"skills": [], "agents": [], "commands": [], "plugins": [],
           "autopilot": hq.autopilot_status()}
    for f in sorted(glob.glob(os.path.join(CLAUDE_DIR, "skills", "*", "SKILL.md"))):
        name, desc = parse_frontmatter(f)
        name = name or os.path.basename(os.path.dirname(f))
        cat["skills"].append({"name": name, "desc": desc or "", "invoke": f"/{name}",
                              "path": f.replace(HOME, "~")})
    for f in sorted(glob.glob(os.path.join(CLAUDE_DIR, "agents", "*.md"))):
        name, desc = parse_frontmatter(f)
        name = name or os.path.splitext(os.path.basename(f))[0]
        model = ""
        try:
            mm = re.search(r"^model:\s*(\S+)", open(f).read(2000), re.M)
            model = mm.group(1) if mm else ""
        except OSError:
            pass
        cat["agents"].append({"name": name, "desc": desc or "", "model": model,
                              "invoke": f'ask Claude: "use the {name} agent to …"',
                              "path": f.replace(HOME, "~")})
    for f in sorted(glob.glob(os.path.join(CLAUDE_DIR, "commands", "**", "*.md"), recursive=True)):
        name = os.path.splitext(os.path.relpath(f, os.path.join(CLAUDE_DIR, "commands")))[0].replace(os.sep, ":")
        _, desc = parse_frontmatter(f)
        cat["commands"].append({"name": name, "desc": desc or "", "invoke": f"/{name}",
                                "path": f.replace(HOME, "~")})
    for d in sorted(glob.glob(os.path.join(CLAUDE_DIR, "plugins", "data", "*"))):
        cat["plugins"].append(os.path.basename(d).replace("-inline", ""))
    return cat

# ---------------------------------------------------------------- http

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # quiet
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        p = u.path
        try:
            if p == "/":
                with open(os.path.join(HQ_DIR, "app.html"), "rb") as f:
                    body = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif p == "/api/overview":
                self.send_json(api_overview(int(q.get("days", ["14"])[0])))
            elif p == "/api/projects":
                self.send_json(api_projects())
            elif p == "/api/sessions":
                self.send_json(api_sessions(int(q.get("n", ["30"])[0])))
            elif p == "/api/search":
                self.send_json(api_search(q.get("q", [""])[0]))
            elif p == "/api/session":
                self.send_json(api_session_text(q.get("id", [""])[0]))
            elif p == "/api/tree":
                self.send_json(api_tree())
            elif p == "/api/brief":
                import io, contextlib
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    hq.cmd_brief(14, hook=False)
                self.send_json({"brief": buf.getvalue()})
            elif p == "/api/catalog":
                self.send_json(api_catalog())
            elif p == "/api/providers":
                self.send_json(detect_providers())
            elif p == "/api/file":
                path = os.path.expanduser(unquote(q.get("path", [""])[0]))
                if not safe_path(path):
                    return self.send_json({"error": "path not allowed"}, 403)
                with open(path) as f:
                    self.send_json({"content": f.read()})
            else:
                self.send_json({"error": "not found"}, 404)
        except Exception as e:  # surface errors to UI
            self.send_json({"error": str(e)}, 500)

    def do_POST(self):
        u = urlparse(self.path)
        try:
            n = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(n) or b"{}")
            if u.path == "/api/file":
                path = os.path.expanduser(data.get("path", ""))
                if not safe_path(path):
                    return self.send_json({"error": "path not allowed"}, 403)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as f:
                    f.write(data.get("content", ""))
                self.send_json({"ok": True})
            elif u.path == "/api/council":
                res = council(data.get("prompt", ""), data.get("providers", []))
                self.send_json(res)
            else:
                self.send_json({"error": "not found"}, 404)
        except Exception as e:
            self.send_json({"error": str(e)}, 500)

def main():
    port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8765
    srv = HTTPServer(("127.0.0.1", port), Handler)
    print(f"Claude HQ control panel → http://127.0.0.1:{port}")
    srv.serve_forever()

if __name__ == "__main__":
    main()
