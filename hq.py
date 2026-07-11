#!/usr/bin/env python3
"""Claude HQ — local mission control for Claude Code.

One stdlib-only file. Your data never leaves your machine.

Commands:
  hq usage [--days N]        token/cost burn vs your 5h + weekly limit windows
  hq dashboard [--days N]    generate + open the HTML admin panel
  hq sessions [N]            list recent sessions across ALL projects & modes
  hq search "query" [-n N]   full-text search every past conversation
  hq show <session-id>       replay a past session as readable text
  hq compile                 compile all sessions into dense digest cards
  hq brief [--days N]        compiled briefing of recent work (for hooks/humans)
  hq install                 install agents, recall skill, and token policy
  hq serve [--port N]        launch the web control panel (http://127.0.0.1:8765)
  hq desktop                 create "Claude HQ.app" on the Desktop (macOS)
  hq autopilot [off]         auto-recompile digests every 10 min + daily self-update (launchd)
  hq update                  pull the latest Claude HQ from GitHub
"""
import json, glob, os, re, sys, html, subprocess
from datetime import datetime, timedelta, timezone
from collections import defaultdict

HOME = os.path.expanduser("~")
CLAUDE_DIR = os.path.join(HOME, ".claude")
PROJECTS_DIR = os.path.join(CLAUDE_DIR, "projects")
HQ_DIR = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- transcript IO

def iter_transcripts(days=None):
    cutoff = None
    if days:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    for path in glob.glob(os.path.join(PROJECTS_DIR, "**", "*.jsonl"), recursive=True):
        try:
            mtime = datetime.fromtimestamp(os.path.getmtime(path), timezone.utc)
        except OSError:
            continue
        if cutoff and mtime < cutoff:
            continue
        yield path, mtime

def parse_ts(ts):
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None

def project_of(path):
    name = os.path.basename(os.path.dirname(path))
    return re.sub(r"^-Users-[^-]+", "~", name).lstrip("-") or "~"

def text_of(content):
    """Extract plain text from a message content field."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content
                         if isinstance(b, dict) and b.get("type") == "text")
    return ""

def iter_messages(path):
    try:
        with open(path, "r", errors="replace") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except json.JSONDecodeError:
                    continue
                msg = d.get("message")
                if not isinstance(msg, dict):
                    continue
                role = msg.get("role")
                if role not in ("user", "assistant"):
                    continue
                txt = text_of(msg.get("content"))
                if not txt.strip():
                    continue
                yield {"role": role, "text": txt, "ts": d.get("timestamp"),
                       "model": msg.get("model"), "usage": msg.get("usage"),
                       "uuid": d.get("uuid"), "requestId": d.get("requestId")}
    except OSError:
        return

# ---------------------------------------------------------------- usage / cost

MODEL_RATES = {  # $/Mtok: input, cache write, cache read, output
    "opus":   (15.0, 18.75, 1.50, 75.0),
    "fable":  (15.0, 18.75, 1.50, 75.0),
    "mythos": (15.0, 18.75, 1.50, 75.0),
    "sonnet": (3.0,  3.75,  0.30, 15.0),
    "haiku":  (1.0,  1.25,  0.10, 5.0),
}
DEFAULT_RATE = (3.0, 3.75, 0.30, 15.0)
COLORS = {"fable": "#c084fc", "mythos": "#c084fc", "opus": "#f472b6",
          "sonnet": "#60a5fa", "haiku": "#34d399"}

def short_model(model):
    m = (model or "unknown").lower()
    for key in ("fable", "mythos", "opus", "sonnet", "haiku"):
        if key in m:
            return key
    return model or "unknown"

def entry_cost(model, u):
    r = DEFAULT_RATE
    m = (model or "").lower()
    for key, rr in MODEL_RATES.items():
        if key in m:
            r = rr
            break
    return (u.get("input_tokens", 0) * r[0] +
            u.get("cache_creation_input_tokens", 0) * r[1] +
            u.get("cache_read_input_tokens", 0) * r[2] +
            u.get("output_tokens", 0) * r[3]) / 1_000_000

def collect_usage(days):
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)
    seen = set()
    agg = {"by_model": defaultdict(lambda: defaultdict(float)),
           "by_project": defaultdict(float),
           "by_day": defaultdict(float),
           "by_day_model": defaultdict(lambda: defaultdict(float)),
           "win5h": defaultdict(float), "win7d": defaultdict(float),
           "total": 0.0, "msgs": 0, "now": now}
    for path, _ in iter_transcripts(days):
        proj = project_of(path)
        for m in iter_messages(path):
            if m["role"] != "assistant" or not m["usage"]:
                continue
            t = parse_ts(m["ts"])
            if not t or t < cutoff:
                continue
            key = m["requestId"] or m["uuid"]
            if key:
                if key in seen:
                    continue
                seen.add(key)
            c = entry_cost(m["model"], m["usage"])
            sm = short_model(m["model"])
            b = agg["by_model"][sm]
            u = m["usage"]
            b["in"] += u.get("input_tokens", 0); b["cw"] += u.get("cache_creation_input_tokens", 0)
            b["cr"] += u.get("cache_read_input_tokens", 0); b["out"] += u.get("output_tokens", 0)
            b["cost"] += c; b["msgs"] += 1
            agg["by_project"][proj] += c
            day = t.astimezone().strftime("%Y-%m-%d")
            agg["by_day"][day] += c
            agg["by_day_model"][day][sm] += c
            if t >= now - timedelta(hours=5):
                agg["win5h"][sm] += c
            if t >= now - timedelta(days=7):
                agg["win7d"][sm] += c
            agg["total"] += c; agg["msgs"] += 1
    return agg

def cmd_usage(days, quiet=False):
    a = collect_usage(days)
    w5, w7 = sum(a["win5h"].values()), sum(a["win7d"].values())
    print(f"Claude HQ · usage, last {days} days ({a['msgs']} assistant turns)")
    print(f"  last 5 hours : ${w5:8.2f}   " + " ".join(f"{m}=${v:.1f}" for m, v in sorted(a['win5h'].items(), key=lambda x: -x[1])))
    print(f"  last 7 days  : ${w7:8.2f}   " + " ".join(f"{m}=${v:.1f}" for m, v in sorted(a['win7d'].items(), key=lambda x: -x[1])))
    print(f"  total {days:>2}d    : ${a['total']:8.2f}")
    if not quiet:
        print("\n  by model:")
        for m, b in sorted(a["by_model"].items(), key=lambda x: -x[1]["cost"]):
            print(f"    {m:<8} ${b['cost']:9.2f}  out={b['out']/1e6:.1f}M  cacheR={b['cr']/1e6:.0f}M  turns={int(b['msgs'])}")
        print("\n  top projects:")
        for p, c in sorted(a["by_project"].items(), key=lambda x: -x[1])[:8]:
            print(f"    {p:<50} ${c:8.2f}")
    return a

def cmd_dashboard(days, do_open=True):
    a = collect_usage(days)
    out = os.path.join(HQ_DIR, "dashboard.html")
    with open(out, "w") as f:
        f.write(render_dashboard(a, days))
    print(f"Dashboard: {out}")
    if do_open and sys.platform == "darwin":
        os.system(f'open "{out}"')

def render_dashboard(a, days):
    esc = html.escape
    def fmt(n):
        return f"{n/1e6:.1f}M" if n >= 1e6 else (f"{n/1e3:.1f}k" if n >= 1e3 else str(int(n)))
    day_keys = sorted(a["by_day"])[-days:]
    maxday = max([a["by_day"][d] for d in day_keys] or [1])
    models = sorted(a["by_model"], key=lambda m: -a["by_model"][m]["cost"])
    bars = ""
    for d in day_keys:
        segs = "".join(
            f'<div title="{esc(m)}: ${a["by_day_model"][d][m]:.2f}" style="height:{max(2, a["by_day_model"][d][m]/maxday*160):.0f}px;background:{COLORS.get(m, "#888")}"></div>'
            for m in models if a["by_day_model"][d].get(m, 0) > 0)
        bars += (f'<div class="bar"><div class="stack">{segs}</div>'
                 f'<span class="lbl">{d[5:]}</span><span class="val">${a["by_day"][d]:.0f}</span></div>')
    mrows = "".join(
        f'<tr><td><span class="dot" style="background:{COLORS.get(m, "#888")}"></span>{esc(m)}</td>'
        f'<td>{int(b["msgs"])}</td><td>{fmt(b["in"])}</td><td>{fmt(b["cw"])}</td>'
        f'<td>{fmt(b["cr"])}</td><td>{fmt(b["out"])}</td><td class="c">${b["cost"]:.2f}</td></tr>'
        for m, b in ((m, a["by_model"][m]) for m in models))
    prows = "".join(f'<tr><td>{esc(p)}</td><td class="c">${c:.2f}</td></tr>'
                    for p, c in sorted(a["by_project"].items(), key=lambda x: -x[1])[:12])
    w5, w7 = sum(a["win5h"].values()), sum(a["win7d"].values())
    w5d = " · ".join(f"{m}: ${v:.1f}" for m, v in sorted(a["win5h"].items(), key=lambda x: -x[1]))
    w7d = " · ".join(f"{m}: ${v:.1f}" for m, v in sorted(a["win7d"].items(), key=lambda x: -x[1]))
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Claude HQ</title>
<style>
body{{font-family:-apple-system,Segoe UI,sans-serif;background:#0d1117;color:#e6edf3;margin:0 auto;padding:24px;max-width:1100px}}
h1{{font-size:20px}} h2{{font-size:14px;color:#8b949e;text-transform:uppercase;letter-spacing:.08em;margin-top:28px}}
.cards{{display:flex;gap:12px;flex-wrap:wrap}}
.card{{background:#161b22;border:1px solid #30363d;border-radius:10px;padding:14px 18px;flex:1;min-width:200px}}
.card .big{{font-size:26px;font-weight:700}} .card .sub{{font-size:11px;color:#8b949e;margin-top:4px}}
.chart{{display:flex;align-items:flex-end;gap:6px;background:#161b22;border:1px solid #30363d;border-radius:10px;padding:16px;overflow-x:auto}}
.bar{{display:flex;flex-direction:column;align-items:center;min-width:34px}}
.stack{{display:flex;flex-direction:column-reverse;width:24px;border-radius:3px;overflow:hidden}}
.lbl{{font-size:9px;color:#8b949e;margin-top:4px}} .val{{font-size:9px;color:#6e7681}}
table{{width:100%;border-collapse:collapse;background:#161b22;border:1px solid #30363d;border-radius:10px;overflow:hidden}}
td,th{{padding:8px 12px;font-size:13px;text-align:left;border-top:1px solid #21262d}}
th{{color:#8b949e;font-size:11px;text-transform:uppercase}} .c{{text-align:right;font-variant-numeric:tabular-nums}}
.dot{{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:7px}}
.note{{font-size:11px;color:#6e7681;margin-top:24px;line-height:1.5}}
</style></head><body>
<h1>⚡ Claude HQ <span style="font-size:12px;color:#8b949e">last {days} days · {a["now"].astimezone().strftime("%Y-%m-%d %H:%M")}</span></h1>
<div class="cards">
<div class="card"><div class="big">${w5:.1f}</div><div class="sub">API-equivalent burn, LAST 5 HOURS<br>{esc(w5d) or "—"}</div></div>
<div class="card"><div class="big">${w7:.1f}</div><div class="sub">API-equivalent burn, LAST 7 DAYS<br>{esc(w7d) or "—"}</div></div>
<div class="card"><div class="big">${a["total"]:.0f}</div><div class="sub">total ({days}d) · {a["msgs"]} assistant turns</div></div>
</div>
<h2>Daily burn (stacked by model)</h2><div class="chart">{bars}</div>
<h2>By model</h2><table><tr><th>Model</th><th>Turns</th><th>Input</th><th>Cache write</th><th>Cache read</th><th>Output</th><th class="c">Est. $</th></tr>{mrows}</table>
<h2>By project (top 12)</h2><table><tr><th>Project</th><th class="c">Est. $</th></tr>{prows}</table>
<div class="note">$ figures are API-equivalent estimates from your local transcripts — a proxy for how fast you consume plan rate limits. Cache reads are ~10× cheaper than fresh input; Opus-tier output is 5× Sonnet and 15× Haiku. Orchestrate expensive, execute cheap.</div>
</body></html>"""

# ---------------------------------------------------------------- sessions / search

def session_meta(path):
    """First user message + last activity for a session file."""
    first_user = None
    for m in iter_messages(path):
        if m["role"] == "user" and not m["text"].startswith(("<", "Caveat:")):
            first_user = m["text"]
            break
    return first_user

def cmd_sessions(limit=20):
    items = sorted(iter_transcripts(), key=lambda x: -x[1].timestamp())[:limit]
    print(f"Claude HQ · {len(items)} most recent sessions (all projects & modes)\n")
    for path, mtime in items:
        sid = os.path.splitext(os.path.basename(path))[0]
        first = (session_meta(path) or "(no user text)").replace("\n", " ")[:90]
        print(f"  {mtime.astimezone().strftime('%m-%d %H:%M')}  {project_of(path):<32.32} {sid[:8]}  {first}")
    print("\n  replay: hq show <session-id-prefix>   resume in CLI: claude --resume <session-id>")

STOPWORDS = set("the a an and or of to in for on with is are was be this that it as at by from i you we".split())

def cmd_search(query, limit=8, days=None):
    terms = [t for t in re.findall(r"\w+", query.lower()) if t not in STOPWORDS]
    if not terms:
        print("Query too generic.")
        return
    hits = []
    for path, mtime in iter_transcripts(days):
        sid = os.path.splitext(os.path.basename(path))[0]
        proj = project_of(path)
        for m in iter_messages(path):
            low = m["text"].lower()
            score = sum(low.count(t) for t in terms)
            if score == 0 or not all(t in low for t in terms[:1]):
                continue
            # snippet around first matching term
            idx = min((low.find(t) for t in terms if t in low), default=0)
            snippet = re.sub(r"\s+", " ", m["text"][max(0, idx - 80):idx + 200]).strip()
            hits.append((score, mtime, sid, proj, m["role"], snippet))
    hits.sort(key=lambda h: (-h[0], -h[1].timestamp()))
    if not hits:
        print(f"No matches for: {query}")
        return
    print(f'Claude HQ · top {min(limit, len(hits))} of {len(hits)} matches for "{query}"\n')
    shown_sessions = set()
    shown = 0
    for score, mtime, sid, proj, role, snippet in hits:
        if shown >= limit:
            break
        if (sid, snippet[:40]) in shown_sessions:
            continue
        shown_sessions.add((sid, snippet[:40]))
        shown += 1
        print(f"  [{mtime.astimezone().strftime('%m-%d')}] {proj} · {sid[:8]} · {role}")
        print(f"     …{snippet}…\n")
    print("  replay full session: hq show <session-id-prefix>")

def cmd_show(sid_prefix, max_chars=40000):
    for path, _ in iter_transcripts():
        if os.path.basename(path).startswith(sid_prefix):
            total = 0
            for m in iter_messages(path):
                t = parse_ts(m["ts"])
                stamp = t.astimezone().strftime("%H:%M") if t else "--:--"
                block = f"\n[{stamp}] {m['role'].upper()}:\n{m['text'].strip()}\n"
                total += len(block)
                if total > max_chars:
                    print("\n… (truncated)")
                    return
                print(block, end="")
            return
    print(f"No session starting with '{sid_prefix}'. Try: hq sessions")

# ---------------------------------------------------------------- compile / brief

DIGEST_DIR = os.path.join(CLAUDE_DIR, "hq", "digests")

def compile_session(path):
    """Deterministically compress one transcript into a dense digest card."""
    sid = os.path.splitext(os.path.basename(path))[0]
    proj = project_of(path)
    first_user, last_asst = None, None
    files, cmds, models = [], [], set()
    start_ts = end_ts = None
    cost = 0.0
    try:
        with open(path, "r", errors="replace") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except json.JSONDecodeError:
                    continue
                ts = parse_ts(d.get("timestamp", ""))
                if ts:
                    start_ts = start_ts or ts
                    end_ts = ts
                msg = d.get("message")
                if not isinstance(msg, dict):
                    continue
                role = msg.get("role")
                content = msg.get("content")
                if role == "user" and first_user is None:
                    t = text_of(content).strip()
                    if t and not t.startswith(("<", "Caveat:")):
                        first_user = t
                if role == "assistant":
                    if msg.get("model"):
                        models.add(short_model(msg["model"]))
                    if msg.get("usage"):
                        cost += entry_cost(msg.get("model"), msg["usage"])
                    t = text_of(content).strip()
                    if len(t) > 80:
                        last_asst = t
                    if isinstance(content, list):
                        for b in content:
                            if not (isinstance(b, dict) and b.get("type") == "tool_use"):
                                continue
                            name, inp = b.get("name", ""), b.get("input") or {}
                            if name in ("Edit", "Write", "MultiEdit", "NotebookEdit") and inp.get("file_path"):
                                files.append(inp["file_path"].replace(HOME, "~"))
                            elif name == "Bash" and inp.get("command"):
                                cmds.append(re.sub(r"\s+", " ", inp["command"])[:80])
    except OSError:
        return None
    if not first_user:
        return None
    files = list(dict.fromkeys(files))
    cmds = list(dict.fromkeys(cmds))
    day = (start_ts or datetime.now(timezone.utc)).astimezone().strftime("%Y-%m-%d")
    card = [f"# {sid}",
            f"date: {day} · project: {proj} · models: {','.join(sorted(models)) or '-'} · est ${cost:.2f}",
            f"\n## request\n{re.sub(r'(?s)<system-reminder>.*?</system-reminder>', '', first_user)[:500].strip()}"]
    if files:
        card.append("\n## files touched\n" + "\n".join(f"- {p}" for p in files[:25]) +
                    (f"\n- …+{len(files)-25} more" if len(files) > 25 else ""))
    if cmds:
        card.append("\n## key commands\n" + "\n".join(f"- `{c}`" for c in cmds[:10]))
    if last_asst:
        card.append(f"\n## outcome (final assistant message)\n{last_asst[:900].strip()}")
    return sid, day, proj, first_user, "\n".join(card) + "\n"

def cmd_compile(force=False, quiet=False):
    os.makedirs(DIGEST_DIR, exist_ok=True)
    done = skipped = 0
    index = []
    for path, mtime in sorted(iter_transcripts(), key=lambda x: x[1].timestamp()):
        sid = os.path.splitext(os.path.basename(path))[0]
        out = os.path.join(DIGEST_DIR, sid + ".md")
        fresh = os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(path)
        if fresh and not force:
            skipped += 1
        else:
            r = compile_session(path)
            if not r:
                continue
            with open(out, "w") as f:
                f.write(r[4])
            done += 1
        # index line from digest header
        try:
            with open(out) as f:
                head = f.read(400).splitlines()
            req = next((l for l in head if l and not l.startswith(("#", "date:"))), "")[:80]
            meta = next((l for l in head if l.startswith("date:")), "")
            index.append((meta[6:16], f"- {meta[6:16]} · {sid[:8]} · {meta.split('project: ')[-1].split(' ·')[0]:<28.28} {req}"))
        except (OSError, StopIteration):
            continue
    index.sort(reverse=True)
    with open(os.path.join(DIGEST_DIR, "..", "INDEX.md"), "w") as f:
        f.write("# Claude HQ · compiled session index (newest first)\n\n" + "\n".join(l for _, l in index) + "\n")
    if not quiet:
        print(f"Compiled {done} sessions ({skipped} already fresh) → {DIGEST_DIR}")
        print(f"Index: {os.path.join(os.path.dirname(DIGEST_DIR), 'INDEX.md')}")

def cmd_brief(days=14, hook=False, max_sessions=15):
    cmd_compile(quiet=hook)  # incremental, cheap
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    cards = []
    for f in glob.glob(os.path.join(DIGEST_DIR, "*.md")):
        sid = os.path.basename(f)
        # skip subagent/workflow transcripts — they duplicate their parent session
        if sid.startswith(("agent-", "wf_")):
            continue
        with open(f) as fh:
            txt = fh.read()
        m = re.search(r"date: (\S+) · project: (.+?) ·", txt)
        if not m or m.group(1) < cutoff.astimezone().strftime("%Y-%m-%d"):
            continue
        req = re.search(r"## request\n(.+)", txt)
        out = re.search(r"## outcome.*?\n(.+)", txt)
        fl = re.findall(r"^- (~[^\n]+)$", txt, re.M)
        if m:
            cards.append((m.group(1), m.group(2),
                          re.sub(r"\s+", " ", req.group(1))[:110] if req else "",
                          re.sub(r"\s+", " ", out.group(1))[:130] if out else "",
                          len(fl)))
    cards.sort(reverse=True)
    lines = [f"# Compiled work briefing (last {days}d, {min(len(cards), max_sessions)} of {len(cards)} sessions)"]
    for day, proj, req, out, nfiles in cards[:max_sessions]:
        lines.append(f"\n**{day} · {proj}**{f' · {nfiles} files edited' if nfiles else ''}")
        lines.append(f"- asked: {req}")
        if out:
            lines.append(f"- outcome: {out}")
    mem = os.path.join(CLAUDE_DIR, "projects", "-Users-" + os.path.basename(HOME), "memory", "MEMORY.md")
    if os.path.exists(mem):
        with open(mem) as f:
            lines.append("\n# Long-term memory index\n" + f.read().split("# Memory Index")[-1].strip())
    lines.append("\n_Full digests: ~/.claude/hq/digests/ · deep search: `hq search \"terms\"` · replay: `hq show <id>`_")
    text = "\n".join(lines)
    if hook:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": text}}))
    else:
        print(text)

# ---------------------------------------------------------------- install

POLICY_BEGIN, POLICY_END = "<!-- claude-hq:begin -->", "<!-- claude-hq:end -->"

def cmd_install():
    # 1. agents
    agents_src = os.path.join(HQ_DIR, "agents")
    agents_dst = os.path.join(CLAUDE_DIR, "agents")
    os.makedirs(agents_dst, exist_ok=True)
    for f in os.listdir(agents_src):
        if f.endswith(".md"):
            with open(os.path.join(agents_src, f)) as s, open(os.path.join(agents_dst, f), "w") as d:
                d.write(s.read())
            print(f"  agent installed: ~/.claude/agents/{f}")
    # 2. recall skill
    skill_src = os.path.join(HQ_DIR, "skills", "recall", "SKILL.md")
    skill_dst_dir = os.path.join(CLAUDE_DIR, "skills", "recall")
    os.makedirs(skill_dst_dir, exist_ok=True)
    with open(skill_src) as s:
        content = s.read().replace("{{HQ_PATH}}", os.path.join(HQ_DIR, "hq.py"))
    with open(os.path.join(skill_dst_dir, "SKILL.md"), "w") as d:
        d.write(content)
    print("  skill installed:  ~/.claude/skills/recall  (cross-session memory)")
    # 3. token policy block in ~/.claude/CLAUDE.md (idempotent)
    policy_src = os.path.join(HQ_DIR, "POLICY.md")
    with open(policy_src) as f:
        policy = f"{POLICY_BEGIN}\n{f.read().strip()}\n{POLICY_END}\n"
    claude_md = os.path.join(CLAUDE_DIR, "CLAUDE.md")
    existing = ""
    if os.path.exists(claude_md):
        with open(claude_md) as f:
            existing = f.read()
    if POLICY_BEGIN in existing:
        existing = re.sub(re.escape(POLICY_BEGIN) + r".*?" + re.escape(POLICY_END) + r"\n?",
                          policy, existing, flags=re.S)
    else:
        existing = (existing.rstrip() + "\n\n" + policy) if existing.strip() else policy
    with open(claude_md, "w") as f:
        f.write(existing)
    print("  policy installed: ~/.claude/CLAUDE.md (token-budget delegation, marked block)")
    # 4. SessionStart hook → inject compiled briefing into every new session
    settings_path = os.path.join(CLAUDE_DIR, "settings.json")
    settings = {}
    if os.path.exists(settings_path):
        try:
            with open(settings_path) as f:
                settings = json.load(f)
        except json.JSONDecodeError:
            print(f"  !! {settings_path} is malformed JSON — skipping hook install. Fix it, then rerun.")
            settings = None
    if settings is not None:
        hook_cmd = f"python3 {os.path.join(HQ_DIR, 'hq.py')} brief --hook 2>/dev/null || true"
        starts = settings.setdefault("hooks", {}).setdefault("SessionStart", [])
        already = any("hq.py brief --hook" in h.get("command", "")
                      for grp in starts for h in grp.get("hooks", []))
        if not already:
            starts.append({"hooks": [{"type": "command", "command": hook_cmd, "timeout": 30,
                                      "statusMessage": "Loading compiled work briefing (Claude HQ)"}]})
            with open(settings_path, "w") as f:
                json.dump(settings, f, indent=2)
        print("  hook installed:   SessionStart → compiled briefing (~/.claude/settings.json)")
    print("\nDone. New Claude Code / Cowork sessions now start pre-briefed on your recent work,")
    print("delegate cheap work automatically, and can recall any past conversation ('recall' skill / hq search).")

def cmd_desktop():
    if sys.platform != "darwin":
        print("hq desktop is macOS-only; run `hq serve` and bookmark http://127.0.0.1:8765")
        return
    app = os.path.join(HOME, "Desktop", "Claude HQ.app")
    macos = os.path.join(app, "Contents", "MacOS")
    os.makedirs(macos, exist_ok=True)
    with open(os.path.join(app, "Contents", "Info.plist"), "w") as f:
        f.write("""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Claude HQ</string>
<key>CFBundleIdentifier</key><string>com.claude-hq.panel</string>
<key>CFBundleExecutable</key><string>run</string>
<key>CFBundlePackageType</key><string>APPL</string>
</dict></plist>""")
    run = os.path.join(macos, "run")
    with open(run, "w") as f:
        f.write(f"""#!/bin/bash
if ! curl -s --max-time 1 http://127.0.0.1:8765/api/providers >/dev/null; then
  nohup {sys.executable} "{os.path.join(HQ_DIR, 'hqserver.py')}" --port 8765 >/tmp/claude-hq.log 2>&1 &
  for i in $(seq 1 20); do curl -s --max-time 1 http://127.0.0.1:8765/api/providers >/dev/null && break; sleep 0.3; done
fi
open "http://127.0.0.1:8765"
""")
    os.chmod(run, 0o755)
    print(f"Created {app} — double-click it to open the control panel.")

LAUNCHD_PLIST = os.path.join(HOME, "Library", "LaunchAgents", "com.claude-hq.autopilot.plist")

def cmd_autopilot(disable=False):
    if sys.platform != "darwin":
        print("autopilot uses launchd (macOS). On Linux, add a cron line:\n"
              f"  */10 * * * * python3 {os.path.join(HQ_DIR, 'hq.py')} tick")
        return
    if disable:
        subprocess.run(["launchctl", "unload", LAUNCHD_PLIST], capture_output=True)
        if os.path.exists(LAUNCHD_PLIST):
            os.remove(LAUNCHD_PLIST)
        print("Autopilot disabled.")
        return
    os.makedirs(os.path.dirname(LAUNCHD_PLIST), exist_ok=True)
    with open(LAUNCHD_PLIST, "w") as f:
        f.write(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>com.claude-hq.autopilot</string>
<key>ProgramArguments</key><array>
  <string>{sys.executable}</string>
  <string>{os.path.join(HQ_DIR, 'hq.py')}</string>
  <string>tick</string>
</array>
<key>StartInterval</key><integer>600</integer>
<key>RunAtLoad</key><true/>
<key>StandardOutPath</key><string>/tmp/claude-hq-autopilot.log</string>
<key>StandardErrorPath</key><string>/tmp/claude-hq-autopilot.log</string>
</dict></plist>""")
    subprocess.run(["launchctl", "unload", LAUNCHD_PLIST], capture_output=True)
    r = subprocess.run(["launchctl", "load", LAUNCHD_PLIST], capture_output=True, text=True)
    if r.returncode == 0:
        print("Autopilot ON: digests recompile every 10 min; Claude HQ self-updates daily.")
        print(f"  plist: {LAUNCHD_PLIST}  ·  log: /tmp/claude-hq-autopilot.log")
    else:
        print("launchctl load failed:", r.stderr.strip())

def autopilot_status():
    return os.path.exists(LAUNCHD_PLIST)

# ---------------------------------------------------------------- main

def main():
    args = sys.argv[1:]
    cmd = args[0] if args else "usage"
    def opt(flag, default):
        return int(args[args.index(flag) + 1]) if flag in args else default
    if cmd == "usage":
        cmd_usage(opt("--days", 14))
    elif cmd == "dashboard":
        cmd_dashboard(opt("--days", 14))
    elif cmd == "sessions":
        cmd_sessions(int(args[1]) if len(args) > 1 and args[1].isdigit() else 20)
    elif cmd == "search":
        q = " ".join(a for a in args[1:] if not a.startswith("-") and not a.isdigit())
        cmd_search(q, limit=opt("-n", 8))
    elif cmd == "show":
        if len(args) < 2:
            print("usage: hq show <session-id-prefix>")
            return
        cmd_show(args[1])
    elif cmd == "compile":
        cmd_compile(force="--force" in args)
    elif cmd == "brief":
        cmd_brief(opt("--days", 14), hook="--hook" in args)
    elif cmd == "install":
        cmd_install()
    elif cmd == "serve":
        os.execv(sys.executable, [sys.executable, os.path.join(HQ_DIR, "hqserver.py")] + args[1:])
    elif cmd == "desktop":
        cmd_desktop()
    elif cmd == "autopilot":
        cmd_autopilot(disable="off" in args)
    elif cmd == "update":
        subprocess.run(["git", "-C", HQ_DIR, "pull", "--ff-only"])
    elif cmd == "tick":  # invoked by autopilot launchd job
        cmd_compile(quiet=True)
        stamp = os.path.join(CLAUDE_DIR, "hq", ".last-update")
        try:
            age = (datetime.now(timezone.utc).timestamp() - os.path.getmtime(stamp)) if os.path.exists(stamp) else 1e9
        except OSError:
            age = 1e9
        if age > 86400:
            subprocess.run(["git", "-C", HQ_DIR, "pull", "--ff-only"],
                           capture_output=True, timeout=60)
            open(stamp, "w").close()
    else:
        print(__doc__)

if __name__ == "__main__":
    main()
