# Working rules

This project records its work with qcet (`python3 qcet.py`): questions (Q) → claims (C) → evidence (E) → tasks (T).
Start every session with `python3 qcet.py brief`. `STATE.md` is the generated overview.

## Enforced by the tool (do not work around it)

- Change project state only through `qcet.py`; never edit `.qcet/` or `STATE.md` by hand.
- A claim's tier is derived from its evidence. Never describe a claim as stronger than its tier.
- A failed task stops its evidence (`--status stopped`); it is not a negative result.
- Confirm-level evidence: fill `## Criteria` (for a proof: the Lean `## Statement`) in its `design.md`, commit, then `e start`. Changing it afterwards demotes an experiment and blocks a proof.
- Every confirm-level result lists the files holding its numbers or proof under `## Sources`.
- Data that suggested a claim cannot be its evidence (`c add --from E1` records where it came from).
- Pick the evidence kind honestly: `experiment` (empirical), `computation` (exhaustive; confirms only `--bounded` claims), `proof` (Lean 4, checked at close, no `sorry`, standard axioms only).

## Human only

- `c review`: whether a Lean statement says what the claim says, including the definitions it uses. Agents never run it and never set `QCET_HUMAN`.
- Adding or parking questions, irreversible actions, large compute: ask first.

## Not checkable by the tool (your responsibility)

- Do not fabricate or hide results. Report evidence against a claim as readily as evidence for it. Mark what you did not run as NOT RUN.
- Exploration is free: change cases, measures and direction as often as you like, at explore level.
- To confirm a claim empirically, test it on cases you have not looked at, against criteria written before the run.
- Small chores need only a task. Open a claim only for results someone will rely on as fact; Lean helper lemmas are not claims.

## Project specifics

<!-- Paths, how to run things, environment limits. Keep it short; put lessons where the command that needs them can print them. -->
