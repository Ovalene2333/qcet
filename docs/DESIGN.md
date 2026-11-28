# Design notes

## Why

Agent harnesses already share AGENTS.md, a shell and git. Open-source agent tools on GitHub constrain either single
commands (PreToolUse guards such as ptuf, AgentLint) or task workflow (Beads, Backlog.md, OpenSpec); research
workspaces such as OpenResearch freeze runs after the fact. qcet constrains what a result *means*: whether a claim
may be stated, at what strength, given its evidence. Several 2026 papers work on the same question, each for one kind
of claim (see Related work). qcet covers experiments, exhaustive computations and proofs in one model, checked the
same way, and needs no service, key or package beyond Python's standard library. Everything else stays small or is left to other tools.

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
7. Dependencies cap tiers: a *confirmed* claim cannot rely on claims that are not confirmed (see 13).
8. Post-hoc analysis needs no label of its own: inside confirm-level evidence only the pre-registered criteria count;
   anything else is a hint, as is all exploration.
9. Lowering is one-way: support can be weakened at any time; against can only be resolved with a visible reason.
10. Small chores need only a task. Open a claim only for results someone will rely on as fact.
11. Evidence carries a kind (experiment, computation, proof); the paradigm is chosen per evidence, not per project.
    Kinds differ in what they can confirm (14), not in how they are checked (12).
12. A proof is checked like a test (0.4). Its criteria name the check and the output that passes (for Lean: exit
    code 0 and `#print axioms` listing only standard axioms); the agent runs it and lists the output under Sources.
    0.2-0.3 ran Lean at close and parsed its output: a second mechanism for what criteria already do, so it went.
    Whether a formal statement says what the claim says is what review is for (23).
13. Composition: every kind is capped by its dependencies the same way. Where review is configured, it is needed only
    at registered claims, not at helper lemmas.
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
21. A hard rule (a refusal) sits only at a fork in the work where the wrong branch looks fine to an honest agent,
    would quietly corrupt a result others rely on, and costs nothing on the right path: criteria fixed after the
    results, a crash read as a negative result, claims attached after the run, a verdict skipped for an inconvenient
    claim. Format and bookkeeping get a warning, or a hint at the moment they matter, never a refusal: constraints
    steer the agent's path, they do not add steps. So memory format is warned about and never blocks a command or a
    commit, and a pushed section past its limit is cut when printed instead of refused.
22. A failed task suspends its evidence instead of ending it: the evidence shows as suspended, its criteria stay
    frozen, and redoing the task (`t open`) resumes it. Closing as done stays refused while a task is failed (a crash
    is not a result); `stopped` is for giving up. Retrying a crash inside the same evidence also keeps the retry from
    becoming a new, unseen attempt.
23. Review is set per evidence kind in `.qcet/config.json` (`"review": {"proof": "human"}`; `none`, `human` or
    `other`; default `none`). It gates only confirm-level support, since lowering never waits (9). `human` needs an
    interactive terminal or `QCET_HUMAN=1`; `other` needs `--who` at close and a different `--who` at review.
    `reject` keeps the support from counting, with the notes shown. It replaces the Lean-only review of 0.3, whose
    reviews still count.
24. `brief` is bounded (0.5). It is read at the start of every session, so its length is a cost paid again and again;
    printing every claim made it grow with the project (60 claims, 69 lines). Past `brief_max_items` per list it
    shows what needs attention (contested, awaiting review, flagged, stale, running), then what changed last, and
    counts the rest. Errors are never cut. STATE.md stays complete; it is read on demand.
25. A confirm attempt stopped after its start is listed under its claims (0.5), with no tier change. Parked until
    0.5 as mattering only for noisy measurements near a threshold; unattended long runs are exactly where a stop and
    retry after seeing numbers repeats unseen (EvidenceTree's 53.98%). Stops before the start are not listed: nothing
    was seen.
26. Staleness (0.5): a result may list its inputs under `## Depends on` in `result.md`; the close records a hash of
    each file, with CRLF read as LF so a checkout on another platform matches. When one changes, appears or goes
    away, `brief` and `check` warn, per claim the evidence still counts toward, until newer evidence of at least its
    strength closes for that claim or `e refresh` records the files again with a reason (as `c resolve` explains an
    against in the open). No tier drop, no cascade (21). Hashing is the one file hash in qcet; criteria stay frozen
    by text (3). Staleness is not in STATE.md, which must stay a function of the event stream: otherwise every code
    change would need a `render` before the commit hook let it through. The hook (`check --quiet`) skips hashing.
27. Branches are merged by `qcet.py merge`, run when `git merge` stops on `.qcet/events.jsonl` (0.5). Both sides
    always append at the end of the file, so git always stops there when both changed it, and the conflict markers
    make every command refuse and name `merge`. Not a git merge driver: a driver sees one file and cannot move
    evidence folders, and it is not installed in a fresh clone. Events carry a uid and are matched by it (older
    events by content), so merging the same branches again in either direction adds nothing twice; matching by
    position would duplicate a long-lived branch's work on its second merge. Items only the other branch created get
    the next free ids here; references, free text in its events, and the Markdown in its new evidence folders are
    rewritten in one pass. Verdicts and claim marks carry the wording they were for, not a version number, because
    version numbers differ between branches. Two branches changing the same item (status, wording, criteria,
    verdicts, a review of one claim by one evidence) is a real conflict: `merge` lists them and a human picks a side
    (`--prefer`); the other side's events about them are dropped and kept whole in the merge record, which later
    merges honour. Rebase and cherry-pick replay commits one at a time and would renumber repeatedly, so `merge`
    refuses during them.
28. No harness adapters (SessionStart or Stop hooks). Agents follow AGENTS.md well enough in practice, so "start
    every session with `brief`" stays a rule in the generated block. The git hook stays: it guards the commit, not
    the session.
29. Distribution: each project keeps its own copy of `qcet.py`, so every agent, harness and CI job runs the version
    the project's records were written with, and nothing needs installing. `install <folder>` copies the running
    file into a project and runs `init`, or upgrades an existing one (the copy and the AGENTS.md block, never the
    records), and refuses to replace a newer copy. `pyproject.toml` is optional: it lets one installed copy
    (`pipx install git+...`) serve many projects. Found while adding it: the git hook ran `check` at the top of the
    work tree, so a project in a subfolder of a repository was never checked; the hook now changes into it first.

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
tracker and CI: acceptance criteria are fixed before the run; an agent's verdict can be made to count only once a
configured reviewer (a human, or another agent such as CI) accepts it (23; per evidence kind now, per human-owned
claim planned); and acceptance evidence shows as stale when its declared inputs change (26; binding it to a commit
is open). The project should be described that narrowly, not as covering every kind of work.

Planned, in this order:

1. Claim ownership: `c add --owner human`. Agents may not reword a human-owned claim or change the criteria of its
   confirm-level evidence; same gate as `c review` (`QCET_HUMAN=1`). Answers the open question of who may change C.
   The review setting (23), per evidence kind today, would then also apply per human-owned claim. A claim may link a
   document with the reasons (`--doc`, as tasks do), which is where a decision's why goes.
2. Staleness, shown and not enforced (21). Done in 0.5 (decision 26), with two changes from this plan: the close
   records file hashes, not a commit (a result is often computed on uncommitted code), and it shows in `brief` and
   `check` but not STATE.md. The rule is the same at both ends: a research result computed by a script goes stale
   when the script changes, so claims need no "about the code" type.
3. Tasks gated on claims: `t add --needs C3` refuses `t claim` until C3 is *confirmed*. This is the engineering
   order (proof of concept, then bulk work, then acceptance) without making tasks serve the concept. Opt-in by
   whoever adds the task.

Dropped (21): `q add --done-when` and committing a budget as a stop rule. Whether a question is answered is plain
to see, and closing it late corrupts nothing.

## Found by the pilot (number theory, n | 2^n + 1)

- A verdict for older wording that no longer applies needed a way out: added `c dismiss`.
- A pre-registered held-out test can still be thin: the E6 criteria counted primes already seen, leaving one new case.
  Added `c weaken`. Criteria quality itself (enough new cases) is not checked by the tool.
- Computation up to 10^6 marked C3-C5 *confirmed*, yet none is proved. In pure mathematics this vocabulary misleads.
  0.2 answers with evidence kinds: a computation confirms only bounded claims, and a proof is a separate kind.

## Found by the scenario walk-through (tests/test_scenarios.py)

- 50 commands started at once on Linux corrupted the event stream (6 of 50 landed, seq clash, project stuck). Fixed:
  every state-changing command holds an OS advisory lock on `.qcet/lock`; the lock file persists so stale-lock
  reclamation cannot race with a new owner, and the OS releases the lock when a process exits.
- `mode` was read from the init event while `config.json` also held it; editing the config did nothing. The vocabulary
  now comes from the config only.
- Appending `## Criteria` to a template that already has one left the first, empty section in force. Two sections of
  the same name are now refused.
- Parking a task needed a status (`t park` / `t open`), as traceroute's `defer` did.
- On Windows, a waiting command that read the lock file kept its holder from deleting it (WinError 32). The persistent
  advisory lock file avoids deletion while another process is waiting; the OS releases the byte-range lock on exit.

## Found by the pilot (Lean, Erdős 16 variant, 2026-11-28)

The agent knew the covering-congruence construction beforehand, so the run went straight from criteria to a proof
(13 minutes, one confirm-level evidence, no dead ends). It tested the straight path only; competing claims,
evidence against, suspension and piles of explore-level evidence were not exercised.

- Useful: writing the criteria before `e start` showed that C1 named a progression the theorem only asserts exists,
  so the proof gained a lemma for the named one. The pushed memory entries came up at `e new` and `e start`. The
  result template drew out a timed-out first attempt that would otherwise have gone unreported.
- `--help` listed only argument names; the agent read the docstring. 0.4.1: each command's help prints its usage
  lines from the docstring, so the usage is still written once.
- A refusal (`e close` with T1 unfinished) did not say what to run. 0.4.1: refusals about task state and
  ordering name the next command.
- One proof meant a claim, an evidence, a task and three files; T1 and E1 were the same work. 0.4.1: the rules say
  tasks are for work someone else picks up or that runs on its own, and `log.md` is created on the first `e log`.
- Checking that the statement matches, that there is no `sorry` and that only standard axioms are used was done by
  hand. That belongs in the project's check script (the pilot's `tools/lean_check.py` now reports all three), not in
  qcet (12).

## Open questions

- Recording sample ids per run so `check` can verify "cases not looked at" mechanically.
- Who may change Q and C when several agents work in parallel (v0: any session; the prompt asks to consult the human).
  For C, planned: claim ownership (see Closed construction and open research). Q stays open.
- Checking numbers in `result.md` against the source files, not only that the files exist.
- `computation` also fits declared literature searches and whole-codebase audits ("no endpoint skips the auth check").
  A name like `exhaustive` would say what it means: the whole declared scope was checked.
- Staleness (26): whether acceptance evidence at the closed end should also be bound to a commit, and whether large
  data inputs need a cheaper check than hashing at every `brief`.
- Merging (27): ids mentioned outside the moved evidence folders (memory, linked documents, evidence that existed
  before the branch) are listed, not rewritten. A long-lived branch that merges main back in may number some items
  differently from main; each branch is consistent and merges translate, but people reading both may be confused.
  If that bites, the branch could adopt main's numbering when it merges main. Not tried with real agents yet.
