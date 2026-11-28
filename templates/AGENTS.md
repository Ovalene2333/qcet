# Working rules

This project records its work with qcet (`python3 qcet.py`): questions (Q) → claims (C) → evidence (E) → tasks (T).
Start every session with `python3 qcet.py brief`. `STATE.md` is the generated overview.

## Enforced by the tool (do not work around it)

- Change project state only through `qcet.py`; never edit `.qcet/` or `STATE.md` by hand.
- A claim's tier is derived from its evidence. Never describe a claim as stronger than its tier.
- A failed task stops its evidence (`--status stopped`); it is not a negative result.
- Confirm-level evidence: fill `## Criteria` in its `design.md`, commit, then `e start`. Changing the criteria afterwards makes it count as explore level.
- Every confirm-level result lists the files holding its numbers under `## Sources`.
- Data that suggested a claim cannot be its evidence (`c add --from E1` records where it came from).

## Not checkable by the tool (your responsibility)

- Do not fabricate or hide results. Report evidence against a claim as readily as evidence for it. Mark what you did not run as NOT RUN.
- Exploration is free: change cases, measures and direction as often as you like, at explore level.
- To confirm a claim, test it on cases you have not looked at, against criteria written before the run.
- Small chores need only a task. Open a claim only for results someone will rely on as fact.
- Ask the human before: adding or parking questions, irreversible actions, large compute.

## Project specifics

<!-- Paths, how to run things, environment limits. Keep it short; put lessons where the command that needs them can print them. -->
