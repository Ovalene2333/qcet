# Design notes

## Why

Agent harnesses already share AGENTS.md, a shell and git. Existing open-source tools constrain either single
commands (PreToolUse guards such as ptuf, AgentLint) or task workflow (Beads, Backlog.md, OpenSpec); research
workspaces such as OpenResearch freeze runs after the fact. None found (GitHub agent workflow, task-tracking,
research-workspace and guardrail projects, web search up to 2026-11-28) constrains what a result *means*: whether
a claim may be stated, at what strength, given its evidence. That is what qcet does. Everything else stays small or is
left to other tools.

## Decisions

1. Rules are sorted by how hard they can be enforced: refused by the CLI or git hook > detected by `check` > printed by
   the command that needs it > written in AGENTS.md. Only the last kind stays in the prompt.
2. Q/C/E is the core; T is deliberately minimal (id, status, serves, deps) and could be backed by another tracker.
3. One append-only event stream holds all state, so claim rewording, acceptance and weakening keep their history.
   STATE.md is generated. Criteria are frozen by recording their text and commit at `e start` and comparing
   text at close; no file hashing.
4. A confirm-level verdict against, not explained, makes a claim *contested* (it is not enough to flag it).
5. Rewording a claim makes earlier verdicts stop counting until each is accepted or dismissed.
6. "Fixed in advance" means committed before `e start`; the same agent may write and run the criteria.
7. Dependencies cap tiers: a claim cannot be stronger than *confirmed* claims it relies on.
8. Post-hoc analysis needs no label of its own: inside confirm-level evidence only the pre-registered criteria count;
   anything else is a hint, as is all exploration.
9. Lowering is one-way: support can be weakened at any time; against can only be resolved with a visible reason.
10. Small chores need only a task. Open a claim only for results someone will rely on as fact.

## Found by the pilot (number theory, n | 2^n + 1)

- A verdict for older wording that no longer applies needed a way out: added `c dismiss`.
- A pre-registered held-out test can still be thin: the E6 criteria counted primes already seen, leaving one new case.
  Added `c weaken`. Criteria quality itself (enough new cases) is not checked by the tool.
- Computation up to 10^6 marks C3-C5 *confirmed*, yet none is proved. In pure mathematics this vocabulary misleads.

## Open questions

- A math mode where confirm level means proof (or a checked proof), and computation alone tops out at hint?
- Recording sample ids per run so `check` can verify "cases not looked at" mechanically.
- Who may change Q and C when several agents work in parallel (v0: any session; the prompt asks to consult the human).
- Harness adapters beyond the git hook: SessionStart and Stop hooks for Claude Code, Codex and OpenCode.
- Checking numbers in `result.md` against the source files, not only that the files exist.
