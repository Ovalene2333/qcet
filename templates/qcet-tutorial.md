# How memory works here: an example to read once, then rewrite or delete

`.qcet-memory/` holds what agents learn about working in this project: pitfalls, commands, paths, machines,
conventions. Use one file per topic, named as you like, with its purpose on the first line (`qcet.py brief` lists
it). Search with `rg <word> .qcet-memory`.

## How a section gets pushed

A heading that ends with a `when` comment is pushed, e.g. `## Before training <!-- when: e.start t.claim | if: GPU -->`:

- `when` lists the moments: `brief` (session start), `e.new` (designing evidence), `e.start` and `t.claim`
  (about to run or work), `fail` (a task failed or evidence was stopped), `e.close` and `t.done` (wrapping up).
  `e.close:experiment` limits a moment to one evidence kind.
- `if` (optional) prints the section only when one of its words appears in the evidence or task at hand.
- At those moments the command prints the entry titles; `qcet.py m show <moment> --for <id> --full` prints the text.

In a pushed section every bullet is one entry on one line: `- **a title that reads on its own**: what happens,
the fix, source`. The source is a task or evidence id, a date, a path or a link. `qcet.py check` warns when an
entry breaks this or a section grows past its limits (in `.qcet/config.json`); commands print only the first
entries of a long section, so merge similar ones or delete those a tool now handles. Git keeps the old text.
Sections without `when` are ordinary notes, read when needed.

## Before starting a confirm run <!-- when: e.start:experiment e.start:computation -->

- **Count the cases in the criteria that nobody has looked at yet**: criteria that reuse cases seen while exploring leave few real tests; in the qcet pilot only one of the held-out cases was new. Source: qcet docs/DESIGN.md, "Found by the pilot".

## Writing up an experiment <!-- when: e.close:experiment -->

- **Report every confirm attempt for this claim, stopped ones included**: a claim confirmed on the third try reads like one that passed at once; say in the result which attempts were stopped after their numbers were seen, and why. Source: qcet docs/DESIGN.md, open questions.
