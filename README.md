# ⚡ Claude HQ

**Mission control for Claude Code.** One zero-dependency file that gives every Claude session on your machine three superpowers:

1. **📊 Know your burn** — a live usage dashboard showing exactly how fast you're consuming your 5-hour and weekly rate-limit windows, per model, per project, per day. Stop getting surprised by "limit reached".
2. **🧠 Total recall** — every Claude conversation you've ever had locally (Claude Code CLI, Cowork, desktop, every project) becomes searchable *by Claude itself*. Say "like we discussed last week" in any session and it actually finds the discussion.
3. **🎛️ Orchestrate expensive, execute cheap** — installs a doctrine-hardened agent trio (Sonnet `executor`, Haiku `grunt`, Sonnet `reviewer`) plus a global policy so your top model does the thinking and cheap models do the volume. Typical result: **3–5× more mileage from the same plan, same output quality.**
4. **⚡ Compiled context** — every session is deterministically compiled into a dense digest card (request → files touched → commands → outcome), and a SessionStart hook injects a ~1k-token briefing of your recent work into **every new session**. Claude wakes up already knowing what you shipped this week — across all your projects — without re-reading a single transcript.
5. **🖥️ A real control panel** — `hq serve` (or the double-clickable app from `hq desktop`) opens a local web app: usage, projects with git status, session browser/search, an editor for Claude's memory/agents/skills, a searchable **Command Center** of every skill/agent/command with click-to-copy invocations, and an **AI Council** that fans one prompt to Gemini CLI / Ollama models in parallel.
6. **🔁 Autopilot** — `hq autopilot` installs a launchd job: digests recompile every 10 minutes (your briefing is always current) and Claude HQ self-updates from GitHub daily. Set-and-forget.

No server. No API key. No telemetry. Your transcripts never leave your machine. Python 3 stdlib only.

## Install (30 seconds)

```bash
git clone https://github.com/mohanadbarakattt/claude-hq && cd claude-hq
python3 hq.py install
alias hq='python3 ~/path/to/claude-hq/hq.py'   # add to your shell rc
```

`install` writes four things, all inspectable, all reversible:
- `~/.claude/agents/{executor,grunt,reviewer}.md` — the cheap-model agent trio
- `~/.claude/skills/recall/SKILL.md` — lets Claude search past conversations
- a clearly-marked block in `~/.claude/CLAUDE.md` — the delegation policy
- a `SessionStart` hook in `~/.claude/settings.json` — injects the compiled briefing (merged safely; your existing hooks are preserved)

## Use

```bash
hq usage                 # burn vs your 5h/weekly windows, right now
hq dashboard             # full HTML admin panel (opens in browser)
hq sessions              # recent sessions across every project & mode
hq search "auth bug"     # full-text search all past conversations
hq show 017e7c9a         # replay any session as readable text
hq compile               # (re)compile all sessions into digest cards
hq brief                 # the compiled briefing new sessions receive
```

And inside any Claude session, it just works:

> **You:** fix the pagination thing like we discussed last month
> **Claude:** *(runs `hq search "pagination"`, finds the session, reads the decision, gets to work — no re-explaining)*

## Why the agent trio makes cheap models act smarter

Rate limits track **compute cost**: Opus-tier output tokens burn your budget ~15× faster than Haiku's. But raw model swaps lose quality. Claude HQ's agents close the gap with *distilled doctrine* — the system prompts encode how a top-tier model actually works (read-before-write, verify-before-done, adversarial review, honest partial reports), so Sonnet executes a good spec at near-top quality and Haiku stops guessing. Your expensive model writes the spec and arbitrates; everything else runs cheap.

## How the numbers work

`hq usage` computes **API-equivalent dollars** from your local transcripts (input / cache-write / cache-read / output tokens × per-model rates). It's a proxy, not Anthropic's exact limit accounting — but it's the same shape (cost-weighted), it's local, and it makes the two levers obvious:

- **Cache reads are ~10× cheaper than fresh input.** Reply within ~5 minutes and one long session beats five cold restarts of the same task.
- **Output + cache-write on Opus-tier is where budgets die.** Delegate volume down.

## FAQ

**Does this bypass or extend rate limits?** No, and nothing local can — limits are server-side. This makes you *consume less* for the same work, which is the only honest fix.

**Which sessions can it see?** Everything stored under `~/.claude/projects/` — Claude Code CLI, Claude Cowork, and desktop-app coding sessions, across all folders. Claude.ai *web chats* are not stored locally and are not included.

**Uninstall?** Delete the three agent files, the recall skill folder, and the `<!-- claude-hq:begin -->…<!-- claude-hq:end -->` block in `~/.claude/CLAUDE.md`.

## License

MIT


Like this? Tip $5 in crypto: https://nowpayments.io/payment/?iid=5335075414
