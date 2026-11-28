# Design notes

## Why

Agent harnesses already share AGENTS.md, a shell and git. Open-source agent tools on GitHub constrain either single
commands (PreToolUse guards such as ptuf, AgentLint) or task workflow (Beads, Backlog.md, OpenSpec); research
workspaces such as OpenResearch freeze runs after the fact. qcet constrains what a result *means*: whether a claim
may be stated, at what strength, given its evidence. Several 2026 papers work on the same question, each for one kind
of claim (see Related work). qcet covers experiments, exhaustive computations and Lean proofs in one model, and needs
no service, key or package beyond Python's standard library. Everything else stays small or is left to other tools.

## Related work (abstracts read 2026-11-28)

- **EvidenceTree** (Bacon, Taboga, Larouche; NeurIPS 2026 workshop on e-values). Agents explore freely, then freeze a
  claim: claim, measurement, test and error level are bound before outcomes, and the agent receives only a status and
  a cumulative e-value computed from resources the provider holds. An append-only ledger keeps every result. In an
  all-null adaptive search, discarding inconclusive results and retrying gave 53.98% false support; retaining them,
  2.28%. Has what qcet lacks: verdicts the agent does not write, and error control across attempts.
- **Assay** (Tiwari, Vass, Singh; arXiv 2609.36170). Claims about code ("tests pass") are bound to a hash of the code
  they cover and go stale when it changes. HMAC-signed append-only JSONL ledger, status derived from it,
  dependency-free Python CLI with an MCP server and git hooks. Has what qcet lacks: staleness and tamper evidence. Its
  model-in-the-loop study is not run.
- **CrossAudit** (Dong, Chen; arXiv 2608.28631). An agent from another vendor audits each increment against a
  human-written rulebook; a model may block only by citing a rule. Records are git commits.
- **Discovery Certification Protocol** (Ning et al.; arXiv 2609.09219). A registered model, information boundary and
  budget; a deterministic verifier replays the decisions from frozen records.
- **POPPER** (Huang et al.; ICML 2025, arXiv 2502.09858). Falsification experiments whose p-values become e-values, for
  Type-I error control.

## Decisions

1. Rules are sorted by how hard they can be enforced: refused by the CLI or git hook > detected by `check` > printed by
   the command that needs it > written in AGENTS.md. Only the last kind stays in the prompt.
2. Q/C/E is the core; T is deliberately minimal (id, status, serves, deps, a free-text done-when, an optional link
   to any document, a note) and could be backed by another tracker. Tasks are too varied to type: a setup brief or
   a review request is an ordinary document the task links to.
3. One append-only event stream holds all state, so claim rewording, acceptance and weakening keep their history.
   STATE.md is generated. Criteria are frozen by recording their text and commit at `e start` and comparing
   text at close; no file hashing.
4. A confirm-level verdict against, not explained, makes a claim *contested* (it is not enough to flag it).
5. Rewording a claim makes earlier verdicts stop counting until each is accepted or dismissed.
6. "Fixed in advance" means committed before `e start`; the same agent may write and run the criteria.
7. Dependencies cap empirical tiers: a *confirmed* claim cannot rely on claims that are not at least confirmed (see 13).
8. Post-hoc analysis needs no label of its own: inside confirm-level evidence only the pre-registered criteria count;
   anything else is a hint, as is all exploration.
9. Lowering is one-way: support can be weakened at any time; against can only be resolved with a visible reason.
10. Small chores need only a task. Open a claim only for results someone will rely on as fact.
11. Evidence carries a kind (experiment, computation, proof); the paradigm is chosen per evidence, not per project.
12. Lean proofs: the statement is frozen like criteria; Lean, not the agent, decides completeness (axioms list).
    The one thing Lean cannot check, whether the statement says what the claim says, is a human review.
13. Composition: empirical claims are capped by their dependencies; Lean proofs are not (the kernel checked the
    chain). Human review is needed only at registered claims, not at helper lemmas.
14. Finitely many cases never confirm an unbounded claim, but one counterexample refutes it.
15. Verdicts and acceptance are given by an agent or a human, not computed by the tool. qcet guards against careless
    and biased work, not against deliberate cheating: whoever wants to cheat can edit the files.
16. Memory (M) is knowledge about how to work in this project, kept as hand-edited Markdown in `.qcet-memory/`: not in
    `.qcet/`, which only the CLI changes, and not in a harness's private memory, which other agents cannot read. It
    has no tiers. A lesson someone relies on as a result becomes a claim, and so does a design decision (see 20);
    choosing which questions to pursue is adding or parking a Q.
17. qcet fixes where memory is pushed, not which documents exist: tasks vary too much for fixed roles. The push points
    are qcet's own nodes (`brief`, `e.new`, `e.start`, `t.claim`, `fail`, `e.close`, `t.done`). A section opts in
    on its heading line with `<!-- when: <nodes> | if: <words> -->` (`e.new:proof` limits a node to one evidence
    kind; `if` requires one of the words in the evidence or task text), and the node prints its entry titles. Only
    pushed sections have a format and size limit, because they enter the agent's context. `init` seeds one example,
    `qcet-tutorial.md`.
18. AGENTS.md holds the project's must-read text and a block between `qcet:begin` and `qcet:end` that qcet writes and
    upgrades. The rules must sit in AGENTS.md itself: harnesses load that file and do not all follow links.
19. No paradigm mode. Work runs from closed construction (software with goals and design set by humans) to open
    research, but projects mix both: research needs setup and tooling, engineering needs spikes. As with evidence
    kinds (11), the difference is carried by each object, not by a project switch; `--mode` only changes vocabulary.
20. A decision enters as a human-owned claim about the work. As an order, "use Postgres" has no truth value; as a
    statement about the work, "the service keeps its data in Postgres" does. The human decides by adding that claim
    (owner human, see the plan below), and its tier says whether the work keeps to it: from evidence, often
    exhaustive ("no module imports another database driver"), and at the closed end bound to a commit. Changing the
    decision is rewording the claim, so earlier verdicts stop counting (5). A decision nothing can check stays
    untested unless someone reviews it. It is not a Q, which is about what to find out or achieve, a level above.
    C is never "a candidate design": a candidate is the subject of a claim ("design A keeps p99 under 50 ms at load
    X"); choosing it adds the decision claim.

## Closed construction and open research (2026-11-28)

What separates the two ends is who owns each layer and when it is frozen, not the Q/C/E/T shape:

| layer | open research | software with goals and design set by humans |
| --- | --- | --- |
| Q | a direction from the human, possibly loose | requirements from the human, mostly fixed |
| C | proposed, reworded and branched by agents | acceptance claims and design decisions, written by the human |
| E criteria | written by the agent, committed before the run | acceptance tests, written or approved by the human |
| E run | agent | agent or CI |
| T | serves evidence | most of the work, serving acceptance evidence |

A spike inside an engineering project is a local return to the research end. The existing rules already map onto the
closed end: criteria frozen before the run are tests frozen before the implementation (a regression test fails
before the fix and passes after); a failed task not counting against is a broken CI runner not meaning the feature
is wrong. Refuting a claim is a normal tier at both ends, not a failure. Only the criteria text is frozen, not the
test files it names: an agent that loosens a test file after start is not detected, and qcet does not try to (15).

The one structural difference is staleness. A research claim is about the world and does not change when the
project's code does; "the tests pass" holds for one commit. At the closed end, then, qcet adds only three things to a
tracker and CI: acceptance criteria are fixed before the run; on a human-owned claim, an agent's verdict can be made
to count only once a configured reviewer (a human, another agent or CI) accepts it; and acceptance evidence is bound
to a commit (planned). The project should be described that narrowly, not as covering every kind of work.

Planned, in this order:

1. Claim ownership: `c add --owner human`. Agents may not reword a human-owned claim or change the criteria of its
   confirm-level evidence; same gate as `c review` (`QCET_HUMAN=1`). Answers the open question of who may change C.
   Who must accept verdicts on such claims is configurable (`review` in `.qcet/config.json`: nobody, a human,
   another agent than the one that closed the evidence, or CI); the default stays as now. A claim may link a
   document with the reasons (`--doc`, as tasks do), which is where a decision's why goes.
2. Staleness: evidence records the commit it looked at, and a claim about code drops from *confirmed* when files in
   the evidence's declared scope change after that commit.
3. Tasks gated on claims: `t add --needs C3` refuses `t claim` until C3 is at least *confirmed*. This is the
   engineering order (proof of concept, then bulk work, then acceptance) without making tasks serve the concept.
4. Answered questions: `q add --done-when C2,C3` lets a question close once those claims reach their tier. A budget
   as a stop rule must be committed before the evidence starts, like criteria, or it becomes optional stopping (see
   EvidenceTree and the parked item below). "Information gain is near zero" cannot be checked and stays in the
   prompt.

## Found by the pilot (number theory, n | 2^n + 1)

- A verdict for older wording that no longer applies needed a way out: added `c dismiss`.
- A pre-registered held-out test can still be thin: the E6 criteria counted primes already seen, leaving one new case.
  Added `c weaken`. Criteria quality itself (enough new cases) is not checked by the tool.
- Computation up to 10^6 marked C3-C5 *confirmed*, yet none is proved. In pure mathematics this vocabulary misleads.
  0.2 answers with evidence kinds: a computation confirms only bounded claims, and a proof is a separate kind.

## Found by the scenario walk-through (tests/test_scenarios.py)

- 50 commands started at once on Linux corrupted the event stream (6 of 50 landed, seq clash, project stuck). Fixed:
  every state-changing command holds `.qcet/lock`.
- `mode` was read from the init event while `config.json` also held it; editing the config did nothing. The vocabulary
  now comes from the config only.
- Appending `## Criteria` to a template that already has one left the first, empty section in force. Two sections of
  the same name are now refused.
- Parking a task needed a status (`t park` / `t open`), as traceroute's `defer` did.

## Open questions

- Recording sample ids per run so `check` can verify "cases not looked at" mechanically.
- Who may change Q and C when several agents work in parallel (v0: any session; the prompt asks to consult the human).
  For C, planned: claim ownership (see Closed construction and open research). Q stays open.
- Harness adapters beyond the git hook: SessionStart and Stop hooks for Claude Code, Codex and OpenCode.
- Checking numbers in `result.md` against the source files, not only that the files exist.
- Conditional proofs: a theorem proved modulo `sorry`-ed registered lemmas is refused today (sorryAx). Representing
  "proved if C2 holds" would need per-declaration axiom checks.
- Dependency detection is a text search for other claims' theorem names; it can be fooled by comments and misses
  uses through notation. Reading Lean's environment would be exact.
- The Lean path is tested against a stand-in; first real run pending (needs elan, Lean and probably Mathlib).
- `computation` also fits declared literature searches and whole-codebase audits ("no endpoint skips the auth check").
  A name like `exhaustive` would say what it means: the whole declared scope was checked.
- Claims about a codebase go stale when the code changes; planned (see Closed construction and open research). Open:
  how evidence declares its scope (paths, globs), and whether a claim about the world but computed by project code
  should also go stale.
- A proof checked on a remote server: `proof_check` can be an ssh command, but it needs a path relative to the
  project (a `{rel}` placeholder) and the same checkout on both sides.
- A proof check holds the lock while Lean runs (up to `proof_timeout`); other commands wait at most two minutes.
- Agents on separate git branches each append to `events.jsonl`; merging two branches will conflict.
- Parked (2026-11-28): a confirm attempt closed as stopped shows only in the evidence table, not under its claim. A
  claim confirmed on the third try then reads like one that passed at once, and the held-out cases were already seen
  while fixing. It matters only for noisy measurements near a threshold (seeds, benchmarks, A/B tests, sampled LLM
  evals) stopped after results were seen; not for Lean, exhaustive computations, regression tests, or stops before
  any result (OOM, quota). EvidenceTree measured the extreme form (53.98% false support when an automated search
  discards and retries). Smallest fix if needed: list stopped confirm attempts with their reasons under the claim
  and count them in `brief`; no tier change.
