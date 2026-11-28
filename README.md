# qcet

A prompt template and a single-file project CLI that keep agent-run work honest, for any agent harness
(Claude Code, Codex, OpenCode, or a human with a shell).

Strong models need constraints more than guidance. qcet moves every rule that can be checked out of the prompt
and into a tool the agent has to go through, and leaves the prompt with only what no tool can check.

## The model

```
Q question ──< C claim ──< E evidence ──< T task
               tier derived     status set by
               from evidence    its tasks' outcome
```

| | what it holds | state | who decides |
| --- | --- | --- | --- |
| Q | what we want to know or achieve | open / parked | the human |
| C | a checkable statement | confirmed / awaiting review / contested / running / hint / untested | **derived**, never written |
| E | one experiment, computation or proof | open / running / suspended / done / stopped; explore or confirm level | its result and the rules |
| T | a unit of work | open / claimed / done / failed / dropped | whoever does it |

Two rules hold everywhere:

1. **Tiers flow up only through evidence.** Finishing tasks never makes a claim stronger.
2. **A failed task suspends its evidence until the work is redone.** It never counts as evidence against anything.

### Evidence kinds

| kind | confirm level means | can reach |
| --- | --- | --- |
| `experiment` | criteria committed before the run; cases not looked at | confirmed |
| `computation` | exhaustive check of a `--bounded` claim | confirmed for bounded claims; for unbounded ones a hint (but one counterexample still contests) |
| `proof` | the statement, the check command and the output that passes, committed before start (for Lean: exit code 0, `#print axioms` listing only `propext`, `Classical.choice`, `Quot.sound`) | confirmed |

The kind belongs to each piece of evidence, not to the project: one question often mixes all three
(compute, conjecture, test on new cases, prove). Every kind is checked the same way: the criteria say what is run
and what passes, the agent runs it, and the output goes under `## Sources`. qcet runs no checker itself.

### Tiers

- **confirmed**: a confirm-level *support* for the current wording, and no unexplained confirm-level *against*.
- **confirmed, awaiting review**: the same, for an evidence kind the project sends to review, before the review.
- **contested**: an unexplained confirm-level *against*.
- **running**: evidence in progress, nothing finished yet.
- **hint**: only explore-level, demoted, weakened or unbounded-computation support.
- **untested**: nothing.

Dependencies (`--uses`, `c depend`): a *confirmed* claim cannot rest on claims that are not confirmed.

### Review

By default the agent's verdict is what counts. A project can ask for review per evidence kind in
`.qcet/config.json`:

```json
"review": {"experiment": "none", "computation": "none", "proof": "human"}
```

`human`: support counts once a human runs `c review C1 E3 ok "notes"` (an interactive terminal, or `QCET_HUMAN=1`
set by the human). For a proof, the human checks that the formal statement says what the claim says, including its
definitions; helper lemmas are not claims and need no review. `other`: the evidence is closed with `--who`, and
someone else reviews with a different `--who` (another agent, or CI). `reject` keeps the support from counting.
Evidence *against* never waits for review.

### When a task fails

A failed task suspends the evidence it serves: `brief` and STATE.md show it as suspended, and its criteria stay
frozen. Redo the work (`t open T1`, then claim it again) and the evidence resumes; or close the evidence as
`stopped` to give it up. Closing it as done while a task is failed is refused: a crash is not a result.

### Explore and confirm

Exploration is free: change cases, measures and direction at will. Pulling many candidates and keeping the hits is
fine there. To confirm, the criteria (cases not looked at, the measure, what counts as support and against) go into
`## Criteria`, get committed, and `e start` records them. At close the tool compares: changed criteria make the
evidence count as explore level. Data that suggested a claim cannot be its evidence (`c add --from E1`).

Weakening is one-way: a confirm-level *support* can always be downgraded to a hint (`c weaken`), but a verdict
*against* can only be explained in the open (`c resolve`), never hidden.

A confirm attempt closed as `stopped` after its start stays listed under each claim it served ("2 stopped confirm
attempts: E3, E5"), so a claim confirmed on the third try does not read like one that passed at once. The tier does
not change.

## Long-running and parallel work

**A bounded brief.** `brief` prints everything while the project is small. Past `brief_max_items` (20) per list it
shows the claims that need attention (contested, awaiting review, flagged, stale, running), then the most recently
changed ones, and counts the rest by tier; the same for evidence in progress, tasks and warnings. Errors are always
printed. STATE.md stays complete.

**Stale results.** A result can list its inputs (code, scripts, data; files, folders or globs) under
`## Depends on` in `result.md`. The close records a hash of each file (line endings ignored, so a checkout on another
platform matches). When one changes, appears or goes away, `brief` and `check` show the claims resting on that
evidence as stale, until newer evidence for the claim closes, or `e refresh E3 "why"` records the files as they are
now with a reason in the open. The tier does not drop and nothing cascades. STATE.md does not show it, because it is
generated from the event stream alone; and the git hook does not hash files, so commits stay fast.

**Branches.** Agents on separate branches or worktrees each record their own events. When `git merge` stops on
`.qcet/events.jsonl`, `qcet.py merge` joins the two records: events are matched by a uid, so merging the same
branches again, in either direction, adds nothing twice; items only the other branch created get the next free ids
here, and its new evidence folders move with them, with ids in their Markdown files rewritten. Verdicts keep the
wording they were given for: if this branch reworded a claim, the other branch's verdicts show as given for older
wording. When both branches changed the same item (closed the same evidence, claimed the same task, reworded the
same claim), it stops and lists them; a human chooses with `--prefer ours|theirs`, and the other side's events about
them are dropped and kept in the merge record. Each branch's ids are consistent; a long-lived branch that merges
main back in may number some items differently from main, and the merge translates between them. Ids mentioned in
other files (memory, linked documents, commit messages) are not rewritten; the merge lists the files that may need
it.

## Memory (M)

Q/C/E/T record the work; `.qcet-memory/` records how to work here: pitfalls, commands, paths, machines, conventions.
It is plain Markdown that people and agents edit by hand, one topic per file with its purpose on the first line. It has
no tiers: a lesson someone relies on as a result becomes a claim. It lives in the repository, not in a harness's
private memory, so every agent and every harness reads the same notes.

Tasks vary too much for fixed documents, so qcet fixes only *when* memory is shown. A section opts in on its heading:

```markdown
## Before using a GPU <!-- when: t.claim e.start | if: GPU CUDA -->
- **Look for an old process of ours on the card first**: an OOM at load time was our own leftover job, T1
```

| moment | printed by |
| --- | --- |
| `brief` | `brief` (session start) |
| `e.new` | `e new` |
| `e.start`, `t.claim` | `e start`, `t claim` |
| `fail` | `t done --fail`, `e close --status stopped` (which also asks for the lesson) |
| `e.close`, `t.done` | `e close --status done`, `t done` |

`e.new:proof` limits a moment to one evidence kind; a task counts as the kinds of the evidence it serves. `if` needs
one of the words in the evidence or task at hand: its text, design, claims and linked document (at `brief`, the open
work). Commands print entry titles only; `qcet.py m show <moment> --for <id> --full` prints the entries, `qcet.py m`
lists the files. Pushed sections enter the agent's context, so `check` warns when they break the one-line format,
lack a source or pass the limits (12 entries, 500 characters, 80-character titles; set in `.qcet/config.json`), and
commands print only the first entries of a long section. Nothing in memory blocks a command or a commit. Everything
else in the folder is free. `brief` also lists the commits of the last 48 hours that touched AGENTS.md or memory.

AGENTS.md holds the project's must-read text and a block that qcet writes (`init`) and upgrades (`qcet.py agents`).
`check` warns when the block is out of date or edited by hand, and when the must-read grows past 60 non-blank lines.
`templates/` shows both generated files.

## Typical projects

`tests/test_scenarios.py` walks through each of these end to end; read it as worked examples.

| project | E (what counts as evidence) | T (the work) |
| --- | --- | --- |
| math | derivation and computation at explore level; computation confirms only `--bounded` claims; a proof (e.g. Lean) is checked like a test | run Lean locally or on a server |
| ML / CS experiments | experiment design, criteria committed before the run | get GPUs and compute; a crashed job suspends the evidence until redone, it is not a negative result |
| bug fix (`--mode dev`) | reproduce, then a regression test that fails before and passes after | the fix itself |
| "nobody has done X" | a declared search, as a bounded claim ("in these venues, before this date") | the searching and reading |
| setup, chores, reviews | none needed | a task with `--done-when` and, if it needs a page, `--doc` linking an ordinary document |

## What the tool refuses

Only steps where the wrong path looks fine and would quietly corrupt a result (see DESIGN.md, decision 21):

- closing evidence as done while a task serving it failed (the evidence is suspended: redo the task, or close it as
  `stopped`);
- giving verdicts for stopped evidence;
- closing without a verdict for every claim the evidence serves;
- closing while `result.md` is still the template;
- starting confirm-level evidence whose criteria are empty or not committed;
- closing confirm-level evidence without a `## Sources` section of existing files;
- `c review` from a non-interactive shell (agents) where the config asks for a human, unless the human sets
  `QCET_HUMAN=1`; and by the closer of the evidence where it asks for someone else;
- linking new claims to confirm-level evidence after it started;
- claiming a task whose dependencies are not done;
- two commands writing at once: a lock in `.qcet/` serialises them (found by the many-agents scenario);
- a design with two `## Criteria` sections;
- `init` where AGENTS.md has a broken qcet block;
- hand edits to `.qcet/events.jsonl` (sequence gaps) or `STATE.md` (`check` fails, and the git hook blocks the commit);
- a `## Depends on` entry that matches no file or lies outside the project;
- `merge` where both branches changed the same item, until `--prefer` says which side to keep; and during a rebase or
  cherry-pick, which replay commits one at a time.

Warned by `check`, never refused: memory format and size, a long must-read, an outdated qcet block in AGENTS.md,
suspended evidence, support awaiting review, stale inputs.

## Quick start

qcet is one file with no dependencies (Python 3.8+, standard library only). Each project keeps its own copy, so every
agent, harness and CI job runs the same version without installing anything.

Into one project:

```sh
curl -fsSLO https://github.com/Ovalene2333/qcet/releases/latest/download/qcet.py
python3 qcet.py init            # writes AGENTS.md and .qcet-memory/; --mode dev for engineering vocabulary
python3 qcet.py hooks install git
```

Into many projects, from one installed copy:

```sh
pipx install git+https://github.com/Ovalene2333/qcet     # or: uv tool install git+https://github.com/Ovalene2333/qcet
qcet install path/to/project    # copies qcet.py in, runs init, adds the git hook
qcet install path/to/project    # later, after `pipx upgrade qcet`: upgrades the copy and the rules in AGENTS.md
```

Any copy can do the same: `python3 qcet.py install ../other-project`. `install` never replaces a newer copy, and
never touches a project's records. Claude Code reads CLAUDE.md, not AGENTS.md: put a line `@AGENTS.md` in it.

Then, in the project:

```sh
python3 qcet.py q add "For which n does n divide 2^n + 1?"
python3 qcet.py e new small_survey
python3 qcet.py brief
```

Run `python3 qcet.py --help` for every command, or `python3 qcet.py <command> --help` for one.

## Files in a project

```
AGENTS.md              the project's must-read, then the qcet block (generated; see templates/)
.qcet-memory/          how to work here: hand-edited notes, some sections pushed at moments
qcet.py                this tool, copied in
.qcet/events.jsonl     append-only event stream; the only state, written only by qcet.py
.qcet/config.json      mode, review, memory and brief limits
STATE.md               generated overview
evidence/E<n>_<slug>/  design.md, result.md, and log.md from the first `e log`
```

## Status

Version 0.5 is for projects that run long and in parallel: a bounded `brief`, stopped confirm attempts listed under
their claims, results that show as stale when their declared inputs change, and `merge` for branches. Upgrading from
0.4: run `python3 qcet.py agents` for the new rules; old events need no change (merges match them by content), and
existing results declare no inputs until new evidence lists some.

Version 0.4: proofs are checked like tests, review is configurable per evidence kind, a failed task suspends its
evidence, and memory problems are warnings. 0.4.1 adds per-command help and refusals that name the next step,
after a Lean pilot. Version 0.1 was tried on one small number-theory pilot. See
`docs/DESIGN.md` for decisions and open questions. Upgrading from 0.3: proofs no longer wait for a human review
unless the config asks for it (`"review": {"proof": "human"}`), and `proof_check` in the config is no longer read.

## Tests

CI runs these on Linux, macOS and Windows, with Python 3.8 and 3.13.

```sh
python3 -m unittest discover -s tests               # test_long.py: brief limits, staleness, merging branches
QCET_REGEN=1 python3 -m unittest tests.test_memory   # after changing the generated texts: rewrite templates/
```
