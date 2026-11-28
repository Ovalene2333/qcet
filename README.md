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
| C | a checkable statement | proved / refuted / confirmed / contested / running / hint / untested | **derived**, never written |
| E | one experiment, computation or Lean proof | open / running / done / stopped; explore or confirm level | its result and the rules |
| T | a unit of work | open / claimed / done / failed / dropped | whoever does it |

Two rules hold everywhere:

1. **Tiers flow up only through evidence.** Finishing tasks never makes a claim stronger.
2. **A failed task can only stop its evidence.** It never counts as evidence against anything.

### Evidence kinds

| kind | confirm level means | can reach |
| --- | --- | --- |
| `experiment` | criteria committed before the run; cases not looked at | confirmed |
| `computation` | exhaustive check of a `--bounded` claim | confirmed for bounded claims; for unbounded ones a hint (but one counterexample still contests) |
| `proof` | Lean 4 theorem statement committed before start; at close Lean accepts the file, the statement is verbatim, `#print axioms` shows only `propext`, `Classical.choice`, `Quot.sound` | proved / refuted, after a human `c review` |

The kind belongs to each piece of evidence, not to the project: one question often mixes all three
(compute, conjecture, test on new cases, prove).

### Tiers

- **proved** / **refuted**: a Lean proof of the claim / of its negation, reviewed by a human as saying what the claim says.
- **proved, statement unreviewed**: Lean accepted the proof; nobody has yet checked the statement against the wording.
- **confirmed**: a confirm-level empirical *support* for the current wording, and no unexplained confirm-level *against*.
- **contested**: an unexplained confirm-level *against* (including an unreviewed refutation), or an inconsistency.
- **running**: evidence in progress, nothing finished yet.
- **hint**: only explore-level, demoted, weakened or unbounded-computation support.
- **untested**: nothing.

Dependencies (`--uses`, `c depend`): an empirically *confirmed* claim cannot rest on claims that are not at least
confirmed. A Lean-proved claim is not capped: the kernel checked the whole chain it uses. Its proof must declare
which other claims' theorems it cites (`c depend`), or the close is refused.

Contradictions are errors, not tiers: *proved* together with a confirm-level *against*, or *refuted* together with a
*support*, means a proof, a refutation or a Lean statement is wrong.

Only the top of the chain needs human eyes: the Lean statement of each registered claim and the definitions it uses.
Helper lemmas inside a proof are not claims and need no review.

### Explore and confirm

Exploration is free: change cases, measures and direction at will. Pulling many candidates and keeping the hits is
fine there. To confirm, the criteria (cases not looked at, the measure, what counts as support and against) go into
`## Criteria`, get committed, and `e start` records them. At close the tool compares: changed criteria make the
evidence count as explore level. Data that suggested a claim cannot be its evidence (`c add --from E1`).

Weakening is one-way: a confirm-level *support* can always be downgraded to a hint (`c weaken`), but a verdict
*against* can only be explained in the open (`c resolve`), never hidden.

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
lists the files. Pushed sections enter the agent's context, so `check` holds them to one-line entries with a source
and to limits (12 entries, 500 characters, 80-character titles; set in `.qcet/config.json`). Everything else in the
folder is free. `brief` also lists the commits of the last 48 hours that touched AGENTS.md or memory.

AGENTS.md holds the project's must-read text and a block that qcet writes (`init`) and upgrades (`qcet.py agents`).
`check` warns when the block is out of date or edited by hand, and when the must-read grows past 60 non-blank lines.
`templates/` shows both generated files.

## Typical projects

`tests/test_scenarios.py` walks through each of these end to end; read it as worked examples.

| project | E (what counts as evidence) | T (the work) |
| --- | --- | --- |
| math | derivation and computation at explore level; computation confirms only `--bounded` claims; a Lean proof proves | run Lean locally or on a server |
| ML / CS experiments | experiment design, criteria committed before the run | get GPUs and compute; a crashed job stops the evidence, it is not a negative result |
| bug fix (`--mode dev`) | reproduce, then a regression test that fails before and passes after | the fix itself |
| "nobody has done X" | a declared search, as a bounded claim ("in these venues, before this date") | the searching and reading |
| setup, chores, reviews | none needed | a task with `--done-when` and, if it needs a page, `--doc` linking an ordinary document |

## What the tool refuses

- closing evidence as done while a task serving it failed (close it as `stopped` instead);
- giving verdicts for stopped evidence;
- closing without a verdict for every claim the evidence serves;
- closing while `result.md` is still the template;
- starting confirm-level evidence whose criteria are empty or not committed;
- closing confirm-level evidence without a `## Sources` section of existing files;
- closing a proof whose statement changed, is not verbatim in the Lean file, lacks `#print axioms`, fails to check,
  depends on `sorryAx` or other non-standard axioms, or cites other claims' theorems without `c depend`;
- `c review` from a non-interactive shell (agents), unless the human sets `QCET_HUMAN=1`;
- linking new claims to confirm-level evidence after it started;
- claiming a task whose dependencies are not done;
- two commands writing at once: a lock in `.qcet/` serialises them (found by the many-agents scenario);
- a design with two `## Criteria` (or `## Statement`) sections;
- a pushed memory section with bullets that are not one-line entries with a bold title and a source, or over its
  limits, and an unknown moment or evidence kind in a `when` comment (`check` errors, so the hook blocks the commit);
- `init` where AGENTS.md has a broken qcet block;
- hand edits to `.qcet/events.jsonl` (sequence gaps) or `STATE.md` (`check` fails, and the git hook blocks the commit).

## Quick start

```sh
cp path/to/qcet.py .            # standard library only, Python 3.8+
python3 qcet.py init            # writes AGENTS.md and .qcet-memory/; --mode dev for engineering vocabulary
                                # Claude Code: put "@AGENTS.md" in CLAUDE.md
python3 qcet.py hooks install git
python3 qcet.py q add "For which n does n divide 2^n + 1?"
python3 qcet.py e new small_survey
python3 qcet.py brief
```

Run `python3 qcet.py --help` or read the docstring at the top of `qcet.py` for every command. After copying in a
newer `qcet.py`, run `python3 qcet.py agents` to update the block in AGENTS.md.

## Files in a project

```
AGENTS.md              the project's must-read, then the qcet block (generated; see templates/)
.qcet-memory/          how to work here: hand-edited notes, some sections pushed at moments
qcet.py                this tool, copied in
.qcet/events.jsonl     append-only event stream; the only state, written only by qcet.py
.qcet/config.json      mode, Lean check, memory limits
STATE.md               generated overview
evidence/E<n>_<slug>/  design.md, log.md, result.md
```

## Status

Version 0.3 (memory). Version 0.1 was tried on one small number-theory pilot; the Lean path is so far tested only against a stand-in for Lean. See `docs/DESIGN.md` for decisions and open questions.

## Tests

```sh
python3 -m unittest discover -s tests
QCET_REGEN=1 python3 -m unittest tests.test_memory   # after changing the generated texts: rewrite templates/
```
