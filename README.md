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
| C | a checkable statement | confirmed / contested / running / hint / untested | **derived**, never written |
| E | one experiment, test, proof or review | open / running / done / stopped; explore or confirm level | its result and the rules |
| T | a unit of work | open / claimed / done / failed / dropped | whoever does it |

Two rules hold everywhere:

1. **Tiers flow up only through evidence.** Finishing tasks never makes a claim stronger.
2. **A failed task can only stop its evidence.** It never counts as evidence against anything.

### Tiers

- **confirmed**: at least one confirm-level verdict *support* for the current wording, and no unexplained confirm-level *against*.
- **contested**: a confirm-level verdict *against* that has not been explained (`c resolve`) or narrowed away (`c edit`).
- **running**: evidence in progress, nothing finished yet.
- **hint**: only explore-level, demoted or weakened verdicts.
- **untested**: nothing.

A claim that relies on (`--uses`) a claim that is not confirmed cannot be confirmed itself.

### Explore and confirm

Exploration is free: change cases, measures and direction at will. Pulling many candidates and keeping the hits is
fine there. To confirm, the criteria (cases not looked at, the measure, what counts as support and against) go into
`## Criteria`, get committed, and `e start` records them. At close the tool compares: changed criteria make the
evidence count as explore level. Data that suggested a claim cannot be its evidence (`c add --from E1`).

Weakening is one-way: a confirm-level *support* can always be downgraded to a hint (`c weaken`), but a verdict
*against* can only be explained in the open (`c resolve`), never hidden.

## What the tool refuses

- closing evidence as done while a task serving it failed (close it as `stopped` instead);
- giving verdicts for stopped evidence;
- closing without a verdict for every claim the evidence serves;
- closing while `result.md` is still the template;
- starting confirm-level evidence whose criteria are empty or not committed;
- closing confirm-level evidence without a `## Sources` section of existing files;
- linking new claims to confirm-level evidence after it started;
- claiming a task whose dependencies are not done;
- hand edits to `.qcet/events.jsonl` (sequence gaps) or `STATE.md` (`check` fails, and the git hook blocks the commit).

## Quick start

```sh
cp path/to/qcet.py .            # standard library only, Python 3.8+
python3 qcet.py init            # --mode dev for engineering vocabulary
cp path/to/templates/AGENTS.md .   # Claude Code: put "@AGENTS.md" in CLAUDE.md
python3 qcet.py hooks install git
python3 qcet.py q add "For which n does n divide 2^n + 1?"
python3 qcet.py e new small_survey
python3 qcet.py brief
```

Run `python3 qcet.py --help` or read the docstring at the top of `qcet.py` for every command.

## Files in a project

```
AGENTS.md              rules for agents (template in templates/)
qcet.py                this tool, copied in
.qcet/events.jsonl     append-only event stream; the only state, written only by qcet.py
.qcet/config.json      mode
STATE.md               generated overview
evidence/E<n>_<slug>/  design.md, log.md, result.md
```

## Status

Version 0.1, tried on one small number-theory pilot. See `docs/DESIGN.md` for decisions and open questions.

## Tests

```sh
python3 -m unittest discover -s tests
```
