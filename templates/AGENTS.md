# my-project

<!-- Must-read for anyone working here: the goal, hard limits, where things are. Keep it short (`qcet.py check`
     warns when it grows long). Lessons, commands and paths go in .qcet-memory/. -->

<!-- qcet:begin 0.5.0: written by qcet.py; `python3 qcet.py agents` rewrites this block, so edit outside it -->
## Working rules (qcet)

This project records its work with qcet (`python3 qcet.py`): questions (Q) → claims (C) → evidence (E) → tasks (T),
and keeps what agents learn about working here in `.qcet-memory/` (M). Start every session with
`python3 qcet.py brief`. `STATE.md` is the generated overview; `python3 qcet.py <command> --help` shows the usage.

### Enforced by the tool (do not work around it)

- Change project state only through `qcet.py`; never edit `.qcet/` or `STATE.md` by hand.
- A claim's tier is derived from its evidence. Never describe a claim as stronger than its tier.
- A failed task suspends its evidence until the work is redone (`t open T1` to retry it); it is not a negative result. Close evidence as `stopped` only to give it up; a confirm attempt stopped after its start stays listed under its claims.
- Confirm-level evidence: fill `## Criteria` in its `design.md`, commit, then `e start`. Changing the criteria afterwards demotes the evidence to explore level.
- Every confirm-level result lists the files holding its numbers, proof or check output under `## Sources`.
- List the inputs a result holds for (code, scripts, data) under `## Depends on` in `result.md`. When they change, `brief` shows its claims as stale: rerun in new evidence, or `e refresh E1 "why"` if the change does not matter.
- If `git merge` stops on `.qcet/events.jsonl`, run `python3 qcet.py merge`; never resolve that file by hand. If it reports items both branches changed, ask the human which side to keep (`--prefer`).
- Data that suggested a claim cannot be its evidence (`c add --from E1`).
- Pick the evidence kind honestly: `experiment` (empirical), `computation` (exhaustive; confirms only `--bounded` claims), `proof` (the criteria name the check, e.g. Lean accepting the file with no `sorry` and only standard axioms).
- Where `.qcet/config.json` asks for review, confirm-level support counts only after `c review`: by a human (`human`), or by another agent than the one that closed the evidence (`other`, both giving `--who`).

### Memory

- Knowledge about working here (pitfalls, commands, paths, machines, conventions) goes in `.qcet-memory/`, one topic per file with its purpose on the first line. Not in your harness's private memory, which other agents cannot read: keep that to how to work with this person and where files are.
- Commands print the titles of entries meant for that moment; read the ones that apply (`python3 qcet.py m show <moment> --for <id> --full`). Search with `rg <word> .qcet-memory`: a plain `rg` skips hidden directories.
- When something goes wrong in a way others would hit, add an entry at once, under a section pushed at that moment, with its source. Format: `python3 qcet.py m`.

### Human only

- `c review` where the config says `human` (for a proof: whether the statement says what the claim says, including its definitions). Agents never run it and never set `QCET_HUMAN`.
- Adding or parking questions, irreversible actions, large compute: ask first.
- Changing what a rule in AGENTS.md means. Typos, broken links and memory files you may fix yourself.

### Not checkable by the tool (your responsibility)

- Do not fabricate or hide results. Report evidence against a claim as readily as evidence for it. Mark what you did not run as NOT RUN.
- Exploration is free: change cases, measures and direction as often as you like, at explore level.
- To confirm a claim empirically, test it on cases you have not looked at, against criteria written before the run.
- Tasks are for work someone else picks up or that runs on its own (a long job, a search); evidence you work on yourself needs none, and a small chore needs only a task. Open a claim only for results someone will rely on as fact; helper lemmas are not claims.
<!-- qcet:end -->
