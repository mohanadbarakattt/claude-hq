---
name: recall
description: Search and replay ALL past Claude conversations on this machine (every project, CLI + Cowork + desktop) — use when the user references earlier work ("as we discussed", "the bug from last week", "what did we decide about X"), when starting work that a previous session may have already touched, or whenever prior-session context would prevent re-doing or re-asking.
---

# Recall — cross-session memory

Every local Claude session is stored as a transcript in `~/.claude/projects/`. This skill lets you search them all and replay any session.

## Commands (run via Bash)

```bash
python3 {{HQ_PATH}} search "<query terms>" -n 8    # ranked snippets across ALL sessions
python3 {{HQ_PATH}} sessions 20                    # 20 most recent sessions, all projects/modes
python3 {{HQ_PATH}} show <session-id-prefix>       # replay one session as plain text
```

## How to use it well

1. Search with 2–4 specific nouns from the user's reference (project names, function names, error text) — not full sentences.
2. Results show date, project, session id, and a snippet. If a snippet looks right, `show` that session id to read the full context.
3. Prefer delegating big replays to the `grunt` subagent ("run `hq show <id>` and summarize the decisions made") to keep this context lean.
4. If nothing matches, broaden terms once, then tell the user what you searched so they can correct it. Never present a guess as a remembered fact.
5. Treat recalled content as historical: verify that files/decisions it mentions still hold before acting on them.
