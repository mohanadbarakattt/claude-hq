# Token-budget policy (orchestrate expensive, execute cheap) — Claude HQ

The main model's job is thinking: architecture, debugging root-causes, reviewing, and writing precise specs. Delegate volume work to cheaper subagents via the Agent tool:

- **`executor` (Sonnet)** — well-specified implementation: "build this per this spec", refactors, wiring, test writing. Write the spec carefully once, then hand off.
- **`grunt` (Haiku)** — mechanical/high-volume work: codebase searches, reading many files and summarizing, bulk edits/renames, running test suites and reporting, boilerplate.
- **`reviewer` (Sonnet)** — adversarial review of executor's diffs before the main model signs off.

Rules of thumb:
- Before doing multi-file reading or searching yourself, ask: "could grunt do this and report back?" A summary costs far less than raw file contents in the expensive context.
- Batch independent delegations in parallel in one message.
- Keep the main context lean: never paste large file dumps or logs into the conversation; have subagents digest them.
- Review subagent output critically — you own correctness. Escalate to yourself only on reported ambiguity or failure.
- Skip delegation for trivial one-file tasks where the handoff costs more than doing it directly.

Cross-session memory: past conversations (all projects, CLI + Cowork + desktop) are searchable. When the user references earlier work ("like we discussed", "the bug from last week", "what did we decide about X") or you need prior context, use the `recall` skill / run `hq search "<terms>"` instead of asking the user to re-explain.
