#!/usr/bin/env python3
"""qcet: keep an agent-run project honest with four record types.

  Q  question  what we want to know or achieve
  C  claim     a checkable statement; its tier is derived from evidence, never written by hand
  E  evidence  one experiment, computation or proof, at explore or confirm level
  T  task      a unit of work; serves E, C or Q, or nothing

Two rules hold everywhere:
  1. Tiers flow up only through evidence. Finishing tasks never raises a claim.
  2. A failed task suspends its evidence until the work is redone. It never counts as evidence against.

Evidence kinds (all checked the same way: the criteria say what is run and what counts as passing):
  experiment   empirical; confirm level = criteria fixed before the run, cases not looked at
  computation  exhaustive computation; confirms only claims marked --bounded, a hint for unbounded ones
  proof        e.g. a Lean file; the criteria name the check command and the output that counts as a proof
A project can require a review before confirm-level support counts (`review` in .qcet/config.json).

Usage (from anywhere inside the project):
  qcet.py init [--mode research|dev]
  qcet.py install [folder] [--mode research|dev]   copy this file into a project and set it up there; also upgrades
  qcet.py brief                           what to read first in a session
  qcet.py check [--quiet]                 consistency check, exit 1 on errors (the git hook runs it)
  qcet.py render                          rewrite the generated STATE.md
  qcet.py q add "text" | q park Q1 | q open Q1
  qcet.py c add Q1 "text" [--uses C2,C3] [--from E1] [--bounded]
  qcet.py c edit C1 "new text" [--bounded|--unbounded]   verdicts for the old wording stop counting
  qcet.py c depend C1 C2                  C1 relies on C2
  qcet.py c accept C1 E3                  count E3's verdict, given for older wording, for the current one
  qcet.py c dismiss C1 E3 "why"           E3's verdict, given for older wording, does not apply now
  qcet.py c weaken C1 E3 "why"            count E3's confirm-level support as a hint only (never the reverse)
  qcet.py c resolve C1 E4 "why"           explain a confirm-level verdict against, so it stops contesting
  qcet.py c review C1 E3 ok|reject "notes" [--who name]   when the config asks for review: does E3 show C1?
  qcet.py e new slug [--claims C1,C2] [--level explore|confirm] [--kind experiment|computation|proof]
  qcet.py e link E1 C3 | e promote E1 | e demote E1 "why"
  qcet.py e start E1                      confirm level: Criteria committed; frozen
  qcet.py e log E1 "text"
  qcet.py e close E1 --status done --verdict C1=support,C2=none [--who name]
  qcet.py e close E1 --status stopped --reason "why"      give up on it
  qcet.py e refresh E1 "why"              its inputs changed in a way that does not matter: record them as they are now
  qcet.py t add "text" [--serves E1,C2] [--deps T1] [--done-when "..."] [--doc path]
  qcet.py t claim T1 [--who name] | t note T1 "..." | t park T1 "why" | t done T1 [--fail] [--note "..."] | t drop T1 "why" | t ready
  qcet.py t open T1                       back to open: a parked task, or a failed one to redo (resumes its evidence)
  qcet.py m [list]                        memory files, what they are for, which sections are pushed when
  qcet.py m show <moment> [--for E3|T2] [--full]   what that moment prints (with --for: filtered as it would be)
  qcet.py agents                          write or update the qcet block in AGENTS.md (and seed .qcet-memory/)
  qcet.py hooks install git
  qcet.py merge [--prefer ours|theirs]    after `git merge` stops on .qcet/events.jsonl: join both branches' records

A result may list its inputs (code, scripts, data) under `## Depends on`; when they change after the close, `brief`
and `check` show the claims resting on it as stale, until new evidence closes or `e refresh` says why it does not
matter. A confirm attempt stopped after its start stays listed under its claims.

Memory (M): .qcet-memory/*.md, hand-edited notes on how to work here. A section whose heading ends with
`<!-- when: <moments> | if: <words> -->` is pushed: the commands at those moments print its entry titles.
Moments: brief, e.new, e.start, t.claim, fail, e.close, t.done.

State lives in .qcet/events.jsonl (append-only, written only by this tool); STATE.md is generated.
.qcet/config.json sets the mode, who reviews, and the memory limits. Python 3.8+, standard library only.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

__version__ = '0.5.0'

STATE_DIR = '.qcet'
EVENTS = 'events.jsonl'
CONFIG = 'config.json'
VIEW = 'STATE.md'
LOCK = 'lock'
LOCK_WAIT = 120      # seconds a command waits for another one to finish
EVIDENCE = 'evidence'
DRAFT_MARK = '<!-- qcet:draft'
CRITERIA = 'Criteria'
SOURCES = 'Sources'
DEPENDS = 'Depends on'
TIERS = ('confirmed', 'unreviewed', 'contested', 'running', 'hint', 'untested')
MODES = {
    'research': {'confirmed': 'confirmed', 'unreviewed': 'confirmed, awaiting review', 'contested': 'contested',
                 'running': 'running', 'hint': 'hint', 'untested': 'untested'},
    'dev': {'confirmed': 'accepted', 'unreviewed': 'accepted, awaiting review', 'contested': 'disputed',
            'running': 'in progress', 'hint': 'indicated', 'untested': 'unverified'},
}
VERDICTS = ('support', 'against', 'none')
LEVELS = ('explore', 'confirm')
KINDS = ('experiment', 'computation', 'proof')
REVIEWERS = ('none', 'human', 'other')   # who must accept confirm-level support before it counts
DEFAULT_CONFIG = {
    'mode': 'research',
    'review': {k: 'none' for k in KINDS},
    'memory_max_entries': 12,     # per pushed section; more are not printed
    'memory_max_chars': 500,      # per entry, title included
    'memory_max_title': 80,       # titles are what the commands print
    'agents_max_lines': 60,       # non-blank lines of AGENTS.md outside the qcet block
    'brief_max_items': 20,        # claims, evidence, tasks and warnings `brief` prints in full; the rest are counted
}
SLUG = re.compile(r'^[a-z0-9][a-z0-9_-]{1,39}$')

DESIGN_TEMPLATE = """# {id} {slug}

Level: {level}
Kind: {kind}
Serves: {claims}

## Question
<!-- What should this evidence tell us? -->

## Method
<!-- How it is measured; explore level can stay a few lines and change freely. -->

## {criteria}
<!-- Confirm level: fill before `qcet.py e start {id}` and commit. Which cases (not looked at before),
     which measure, what counts as support and as against for each claim. For a proof or a test suite:
     the statement or tests, the command that checks them, and the output that counts as passing (for Lean:
     exit code 0 and `#print axioms` listing only standard axioms). Changing this after start demotes the
     evidence to explore level. -->
"""

RESULT_TEMPLATE = """# {id} result

{draft} - delete this line once the result is written -->

## Result
<!-- What was found, with numbers, denominators and what was NOT RUN. -->

## {sources}
<!-- Backticked paths of the files that hold the numbers, the proof or the check output, e.g. `out/run.json`.
     Required at confirm level. -->

## {depends}
<!-- Optional: backticked paths, folders or globs of the inputs this result holds for (code, scripts, data), e.g.
     `src/model.py` or `data/*.csv`. When they change after the close, `brief` shows the claims as stale. -->
"""

LOG_TEMPLATE = '# {id} log\n\n'

GITATTRIBUTES = '# qcet state files keep LF line endings on every platform\n.qcet/** text eol=lf\nSTATE.md text eol=lf\n'
GITIGNORE = '# qcet: persistent file used for advisory command locking\n.qcet/lock\n'

# ---------- AGENTS.md and memory (M) ----------

AGENTS = 'AGENTS.md'
MEMORY = '.qcet-memory'
TUTORIAL = 'qcet-tutorial.md'
MOMENTS = ('brief', 'e.new', 'e.start', 't.claim', 'fail', 'e.close', 't.done')
RECENT_HOURS = 48
BLOCK_BEGIN = '<!-- qcet:begin'
BLOCK_END = '<!-- qcet:end -->'
BLOCK = re.compile(r'^<!-- qcet:begin (\d+(?:\.\d+)*).*?-->[ \t]*\n(.*?)^<!-- qcet:end -->[ \t]*(?:\n|\Z)', re.M | re.S)

AGENTS_HEAD = """# {name}

<!-- Must-read for anyone working here: the goal, hard limits, where things are. Keep it short (`qcet.py check`
     warns when it grows long). Lessons, commands and paths go in .qcet-memory/. -->

"""

AGENTS_RULES = """## Working rules (qcet)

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
"""

TUTORIAL_TEXT = """# How memory works here: an example to read once, then rewrite or delete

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

- **Say why earlier confirm attempts for this claim were stopped**: qcet lists them under the claim, but only the result can say which were stopped after their numbers were seen, and why. Source: qcet docs/DESIGN.md, decision 25.
"""

MEMORY_RULES = """Format: a section is pushed when its heading ends with `<!-- when: <moments> | if: <words> -->`.
Moments: brief, e.new, e.start, t.claim, fail, e.close, t.done; `e.new:proof` limits one to an evidence kind.
`if` (optional) needs one of the words in the evidence or task at hand. In a pushed section every bullet is one
entry on one line: `- **title**: what happens, the fix, source` (a T/E id, a date, a path or a link)."""

HEADING = re.compile(r'^(#{1,6})[ \t]+(.*?)[ \t]*$')
WHEN = re.compile(r'<!--[ \t]*when:(.*?)-->')
ENTRY = re.compile(r'^- \*\*(.+?)\*\*')
BULLET = re.compile(r'^[ \t]*(?:[-*+]|\d+\.)[ \t]')
SOURCE = re.compile(r'\b[TE]\d+\b|\b\d{4}-\d{2}-\d{2}\b|https?://|\S/\S|\bsource\b|出处|来源', re.I)
ID = re.compile(r'\b([TE]\d+)\b')


class QcetError(Exception):
    pass


def fail(msg):
    raise QcetError(msg)


def now():
    return datetime.datetime.now().strftime('%Y-%m-%d %H:%M')


def split_ids(text):
    return [x.strip() for x in (text or '').split(',') if x.strip()]


def read(path):
    return Path(path).read_text(encoding='utf-8')


def write(path, text):
    with open(path, 'w', encoding='utf-8', newline='\n') as fh:   # Path.write_text has no newline= before 3.10
        fh.write(text)


def write_atomic(path, text):
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def section(text, title):
    """Body of a `## title` section with HTML comments removed; None if the section is absent."""
    pattern = rf'^##[ \t]+{re.escape(title)}[ \t]*$(.*?)(?=^##[ \t]|\Z)'
    found = list(re.finditer(pattern, text, re.M | re.S))
    if len(found) > 1:
        fail(f'two `## {title}` sections: keep one')
    if not found:
        return None
    m = found[0]
    return re.sub(r'<!--.*?-->', '', m.group(1), flags=re.S).strip()


def backticked(text, title):
    return re.findall(r'`([^`]+)`', section(text, title) or '')


def source_paths(result_text):
    return backticked(result_text, SOURCES)


def human_at_terminal():
    """Review is a human step: an interactive terminal, or QCET_HUMAN=1 set by the human."""
    if os.environ.get('QCET_HUMAN') == '1':
        return 'env'
    return 'tty' if sys.stdin is not None and sys.stdin.isatty() else None


# ---------- state ----------

def find_root(start=None):
    here = Path(start or os.getcwd()).resolve()
    for d in (here, *here.parents):
        if (d / STATE_DIR / EVENTS).is_file():
            return d
    fail('not inside a qcet project (no .qcet/events.jsonl here or above); run `qcet.py init`')


def load_events(root):
    path = root / STATE_DIR / EVENTS
    return parse_events(read(path), path)


def parse_events(text, where):
    events = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        if line.startswith(('<<<<<<<', '=======', '>>>>>>>', '|||||||')):
            fail(f'{where} line {n}: a git merge conflict. Run `qcet.py merge` to join both branches\' records; '
                 f'never resolve this file by hand')
        try:
            ev = json.loads(line)
        except json.JSONDecodeError as exc:
            fail(f'{where} line {n}: not JSON ({exc.msg})')
        if ev.get('seq') != len(events) + 1:
            fail(f'{where} line {n}: seq {ev.get("seq")} where {len(events) + 1} was expected '
                 '(events were removed, reordered or written by hand)')
        events.append(ev)
    return events


REF_FIELDS = ('id', 'q', 'on', 'e', 'c', 'origin')     # event fields holding one id
LIST_FIELDS = ('uses', 'claims', 'serves', 'deps')     # event fields holding a list of ids
TEXT_FIELDS = ('text', 'reason', 'note', 'notes', 'done_when', 'criteria')


def event_ids(ev):
    """Every id an event refers to, its own included."""
    out = [ev[f] for f in REF_FIELDS if isinstance(ev.get(f), str)]
    for f in LIST_FIELDS:
        out += ev.get(f) or []
    return out + list(ev.get('verdicts') or {})


class State:
    """Replays the event stream. Commands validate before appending; replay only checks references."""

    def __init__(self, events=()):
        self.mode = 'research'
        self.seq = 0
        self.Q, self.C, self.E, self.T = {}, {}, {}, {}
        self.touched = {}     # id -> seq of the last event that referred to it
        for ev in events:
            self.apply(ev)

    def table(self, key):
        kind = key[:1]
        if kind not in 'QCET' or not key[1:].isdigit():
            fail(f'{key!r} is not an id like Q1, C2, E3 or T4')
        return getattr(self, kind)

    def get(self, key):
        table = self.table(key)
        if key not in table:
            fail(f'no {key}')
        return table[key]

    def next_id(self, kind):
        return f'{kind}{len(getattr(self, kind)) + 1}'

    def apply(self, ev):
        handler = getattr(self, 'op_' + ev.get('op', '').replace('.', '_'), None)
        if handler is None:
            fail(f'event {ev.get("seq")}: unknown op {ev.get("op")!r}')
        handler(ev)
        self.seq = ev['seq']
        for k in event_ids(ev):
            self.touched[k] = ev['seq']

    def op_init(self, ev):
        self.mode = ev['mode']

    def op_merge(self, ev):
        pass      # history only: which branch was joined, the ids renumbered and any events dropped

    def op_q_add(self, ev):
        self.Q[ev['id']] = {'id': ev['id'], 'text': ev['text'], 'status': 'open'}

    def op_q_status(self, ev):
        self.get(ev['id'])['status'] = ev['status']

    def op_c_add(self, ev):
        self.get(ev['q'])
        for k in ev.get('uses', []):
            self.get(k)
        self.C[ev['id']] = {'id': ev['id'], 'q': ev['q'], 'text': ev['text'], 'version': 1, 'texts': [ev['text']],
                            'uses': list(ev.get('uses', [])), 'origin': ev.get('origin'),
                            'bounded': bool(ev.get('bounded')), 'accepted': [], 'dismissed': {},
                            'resolved': {}, 'weakened': {}, 'reviewed': {}}

    def op_c_edit(self, ev):
        c = self.get(ev['id'])
        c['text'] = ev['text']
        c['texts'].append(ev['text'])
        c['version'] += 1
        if 'bounded' in ev:
            c['bounded'] = ev['bounded']

    def op_c_depend(self, ev):
        self.get(ev['on'])
        uses = self.get(ev['id'])['uses']
        if ev['on'] not in uses:      # two merged branches may both have added it
            uses.append(ev['on'])

    def _mark(self, ev, field, value):
        c = self.get(ev['id'])
        self.get(ev['e'])
        key = f"{ev['e']}@{ev.get('v', c['version'])}"     # `v` since 0.5, so a merge keeps the wording it was for
        if field == 'accepted':
            c['accepted'].append(key)
        else:
            c[field][key] = value

    def op_c_accept(self, ev):
        self._mark(ev, 'accepted', None)

    def op_c_dismiss(self, ev):
        self._mark(ev, 'dismissed', ev['reason'])

    def op_c_weaken(self, ev):
        self._mark(ev, 'weakened', ev['reason'])

    def op_c_resolve(self, ev):
        self._mark(ev, 'resolved', ev['reason'])

    def op_c_review(self, ev):     # 0.3 wrote `match` (a Lean statement review); it means the same as `ok`
        self._mark(ev, 'reviewed', {'ok': ev.get('ok', ev.get('match')), 'notes': ev['notes'],
                                    'via': ev.get('via'), 'who': ev.get('who')})

    def op_e_new(self, ev):
        for k in ev['claims']:
            self.get(k)
        self.E[ev['id']] = {'id': ev['id'], 'slug': ev['slug'], 'level': ev['level'],
                            'kind': ev.get('kind', 'experiment'), 'claims': list(ev['claims']),
                            'status': 'open', 'criteria': None, 'commit': None, 'demoted': None,
                            'verdicts': {}, 'reason': None, 'who': None, 'closed': None, 'depends': None,
                            'inputs': None, 'refreshed': None}

    def op_e_link(self, ev):
        self.get(ev['c'])
        claims = self.get(ev['id'])['claims']
        if ev['c'] not in claims:
            claims.append(ev['c'])

    def op_e_level(self, ev):
        self.get(ev['id'])['level'] = ev['level']

    def op_e_start(self, ev):
        e = self.get(ev['id'])
        e['status'] = 'running'
        e['criteria'] = ev.get('criteria')
        e['commit'] = ev.get('commit')

    def op_e_demote(self, ev):
        self.get(ev['id'])['demoted'] = ev['reason']

    def op_e_close(self, ev):
        e = self.get(ev['id'])
        e['status'] = ev['status']
        e['reason'] = ev.get('reason')
        versions = ev.get('versions') or {}      # since 0.5, so a merge keeps the wording each verdict was for
        e['verdicts'] = {k: {'verdict': v, 'version': versions.get(k, self.get(k)['version'])}
                         for k, v in ev.get('verdicts', {}).items()}
        e['who'] = ev.get('who')
        e['closed'] = ev['seq']
        e['depends'] = ev.get('depends')
        e['inputs'] = ev.get('inputs')
        if ev.get('demoted'):
            e['demoted'] = ev['demoted']

    def op_e_refresh(self, ev):
        e = self.get(ev['id'])
        e['inputs'] = ev['inputs']
        e['refreshed'] = ev['reason']

    def op_t_add(self, ev):
        for k in ev.get('serves', []) + ev.get('deps', []):
            self.get(k)
        self.T[ev['id']] = {'id': ev['id'], 'text': ev['text'], 'serves': list(ev.get('serves', [])),
                            'deps': list(ev.get('deps', [])), 'status': 'open', 'who': None, 'note': None,
                            'done_when': ev.get('done_when'), 'doc': ev.get('doc')}

    def op_t_park(self, ev):
        t = self.get(ev['id'])
        t['status'] = 'parked'
        t['note'] = ev['reason']

    def op_t_open(self, ev):
        self.get(ev['id'])['status'] = 'open'

    def op_t_note(self, ev):
        self.get(ev['id'])['note'] = ev['note']

    def op_t_claim(self, ev):
        t = self.get(ev['id'])
        t['status'] = 'claimed'
        t['who'] = ev.get('who')

    def op_t_done(self, ev):
        t = self.get(ev['id'])
        t['status'] = 'done' if ev.get('ok', True) else 'failed'
        t['note'] = ev.get('note') or t['note']

    def op_t_drop(self, ev):
        t = self.get(ev['id'])
        t['status'] = 'dropped'
        t['note'] = ev['reason']


def load(root):
    return State(load_events(root))


@contextlib.contextmanager
def locked(root):
    """One writer at a time, using an OS lock released automatically if a process exits."""
    path = root / STATE_DIR / LOCK
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(path, 'a+b')
    if os.name == 'nt':
        import msvcrt
        fh.seek(0, os.SEEK_END)
        if fh.tell() == 0:
            fh.write(b'\0')
            fh.flush()
        def acquire():
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        def release():
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        def acquire():
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        def release():
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    start = time.monotonic()
    while True:
        try:
            acquire()
            break
        except OSError:
            if time.monotonic() - start > LOCK_WAIT:
                fh.close()
                fail(f'another qcet command is still running; timed out waiting for {path}')
            time.sleep(0.05)
    try:
        yield
    finally:
        try:
            release()
        finally:
            fh.close()


def _read_config(root):
    path = root / STATE_DIR / CONFIG
    try:
        raw = json.loads(read(path)) if path.is_file() else {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        fail(f'{STATE_DIR}/{CONFIG}: cannot read valid JSON ({exc})')
    if not isinstance(raw, dict):
        fail(f'{STATE_DIR}/{CONFIG}: expected a JSON object')
    return {**DEFAULT_CONFIG, **raw}


def config_value_problems(cfg):
    out = []
    if not isinstance(cfg['mode'], str) or cfg['mode'] not in MODES:
        out.append(('error', f'{STATE_DIR}/{CONFIG}: mode is {cfg["mode"]!r}; use one of {", ".join(MODES)}'))
    rules = cfg['review']
    if not isinstance(rules, dict):
        out.append(('error', f'{STATE_DIR}/{CONFIG}: "review" maps evidence kinds to one of {", ".join(REVIEWERS)}'))
    else:
        out += [('error', f'{STATE_DIR}/{CONFIG}: review.{k} is {v!r}; use one of {", ".join(REVIEWERS)}')
                for k, v in rules.items() if v not in REVIEWERS]
        out += [('error', f'{STATE_DIR}/{CONFIG}: review.{k}: no such evidence kind ({", ".join(KINDS)})')
                for k in rules if k not in KINDS]
    for key in ('memory_max_entries', 'memory_max_chars', 'memory_max_title', 'agents_max_lines', 'brief_max_items'):
        value = cfg[key]
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            out.append(('error', f'{STATE_DIR}/{CONFIG}: {key} must be a non-negative integer'))
    return out


def config(root):
    cfg = _read_config(root)
    problems = config_value_problems(cfg)
    if problems:
        fail(problems[0][1])
    return cfg


def review_rules(root):
    """Evidence kind -> who must accept confirm-level support before it counts ('none', 'human', 'other')."""
    rules = config(root).get('review') or {}
    return {k: rules.get(k, 'none') if isinstance(rules, dict) else 'none' for k in KINDS}


def config_problems(root):
    try:
        return config_value_problems(_read_config(root))
    except QcetError as exc:
        return [('error', str(exc))]


def edir(root, e):
    return root / EVIDENCE / f"{e['id']}_{e['slug']}"


def failed_tasks(st, e):
    """Failed tasks serving open or running evidence: they suspend it until the work is redone."""
    if e['status'] not in ('open', 'running'):
        return []
    return [t['id'] for t in st.T.values() if e['id'] in t['serves'] and t['status'] == 'failed']


def e_status(st, e):
    failed = failed_tasks(st, e)
    return f"suspended ({', '.join(failed)} failed)" if failed else e['status']


# ---------- derived tiers ----------

def claim_view(st, cid, review=None):
    """One claim's tier from its evidence. `review`: evidence kind -> who must accept support first."""
    review = review or {}
    c = st.C[cid]
    view = {k: [] for k in ('support', 'unreviewed', 'against', 'hint_for', 'hint_against', 'old', 'running',
                            'stopped', 'flags')}
    for e in st.E.values():
        if cid not in e['claims']:
            continue
        if e['status'] in ('open', 'running'):
            view['running'].append(e['id'])
            continue
        if e['status'] == 'stopped' and e['level'] == 'confirm' and e['criteria'] is not None:
            view['stopped'].append(e['id'])      # given up after its start: its results may have been seen
            continue
        if e['status'] != 'done':
            continue
        v = e['verdicts'].get(cid)
        if not v or v['verdict'] == 'none':
            continue
        key = f"{e['id']}@{c['version']}"
        if v['version'] != c['version'] and key not in c['accepted']:
            if key not in c['dismissed']:
                view['old'].append(e['id'])
            continue
        confirm = e['level'] == 'confirm' and not e['demoted']
        if e['kind'] == 'computation' and not c['bounded'] and confirm and v['verdict'] == 'support':
            confirm = False    # finitely many cases cannot confirm an unbounded claim; one counterexample refutes it
            view['flags'].append(f"computation {e['id']} cannot confirm an unbounded claim")
        if v['verdict'] == 'support':
            reviewed = c['reviewed'].get(key)
            if not confirm or key in c['weakened']:
                view['hint_for'].append(e['id'])
            elif reviewed and not reviewed['ok']:
                view['flags'].append(f"review rejected {e['id']}: {reviewed['notes']}")
            elif review.get(e['kind'], 'none') != 'none' and not reviewed:
                view['unreviewed'].append(e['id'])
            else:
                view['support'].append(e['id'])
        elif confirm and key not in c['resolved']:
            view['against'].append(e['id'])      # lowering needs no review
        else:
            view['hint_against'].append(e['id'])
    if view['against']:
        tier = 'contested'
    elif view['support']:
        tier = 'confirmed'
    elif view['unreviewed']:
        tier = 'unreviewed'
    elif view['running']:
        tier = 'running'
    elif view['hint_for'] or view['hint_against']:
        tier = 'hint'
    else:
        tier = 'untested'
    if view['hint_for'] and view['hint_against']:
        view['flags'].append('hints both ways')
    if view['old']:
        view['flags'].append('verdicts for older wording: ' + ', '.join(view['old']))
    if view['stopped']:
        n = len(view['stopped'])
        view['flags'].append(f"{n} stopped confirm attempt{'s' if n > 1 else ''}: {', '.join(view['stopped'])}")
    view['tier'] = tier
    return view


def derive(st, review=None):
    """Claim id -> view with final tier. A confirmed claim cannot rest on claims that are not confirmed."""
    views = {k: claim_view(st, k, review) for k in st.C}
    final, loops = {}, []

    def resolve(k, stack):
        if k in final:
            return final[k]
        if k in stack:
            loops.append(' -> '.join(stack[stack.index(k):] + [k]))
            return 'untested'
        tier = views[k]['tier']
        weak = [d for d in st.C[k]['uses'] if resolve(d, stack + [k]) != 'confirmed']
        if tier in ('confirmed', 'unreviewed') and weak:
            tier = 'hint'
            views[k]['flags'].append('relies on unconfirmed ' + ', '.join(weak))
        final[k] = tier
        return tier

    for k in st.C:
        resolve(k, [])
    for k, v in views.items():
        v['tier'] = final[k]
    return views, sorted(set(loops))


def would_loop(st, cid, on):
    seen, todo = set(), [on]
    while todo:
        k = todo.pop()
        if k == cid:
            return True
        if k not in seen:
            seen.add(k)
            todo += st.C[k]['uses']
    return False


# ---------- inputs: when a result goes stale ----------

GLOB = re.compile(r'[*?[]')


def input_files(root, patterns):
    """Root-relative files matched by `## Depends on` entries: a file, a folder (every file in it) or a glob."""
    found = set()
    for p in patterns:
        for hit in (root.glob(p) if GLOB.search(p) else [root / p]):
            if hit.is_dir():
                found.update(f for f in hit.rglob('*') if f.is_file())
            elif hit.is_file():
                found.add(hit)
    rels = (f.relative_to(root) for f in found)
    return sorted(r.as_posix() for r in rels if '.git' not in r.parts)


def file_hash(path):
    """Content hash that ignores CRLF versus LF in text files, so a checkout on another platform matches."""
    data = Path(path).read_bytes()
    if b'\0' not in data:
        data = data.replace(b'\r\n', b'\n')
    return hashlib.sha256(data).hexdigest()[:16]


def snapshot(root, patterns):
    out = {}
    for f in input_files(root, patterns):
        try:
            out[f] = file_hash(root / f)
        except OSError:
            out[f] = None
    return out


def resolve_inputs(root, folder, patterns):
    """`## Depends on` entries as root-relative patterns; an entry may also be relative to the evidence folder."""
    out = []
    for p in patterns:
        path = Path(p)
        if path.is_absolute() or '..' in path.parts:
            fail(f'## {DEPENDS}: `{p}`: give a path inside the project, relative to its root or the evidence folder')
        local = (folder.relative_to(root) / path).as_posix()
        hit = next((x for x in (path.as_posix(), local) if input_files(root, [x])), None)
        if hit is None:
            fail(f'## {DEPENDS}: `{p}` matches no file')
        out.append(hit)
    return out


def changed_inputs(root, e):
    """Files under the evidence's `## Depends on` that changed, appeared or went away since its close or refresh."""
    if e['status'] != 'done' or not e.get('depends'):
        return []
    old, now_ = e.get('inputs') or {}, snapshot(root, e['depends'])
    return sorted(f for f in set(old) | set(now_) if old.get(f) != now_.get(f))


def stale_inputs(root, st, views):
    """E id -> (changed files, claims): done evidence whose inputs changed, for each claim it still counts toward
    where no later evidence of at least its strength closed. Never changes a tier; `brief` and `check` show it."""
    changed = {e['id']: changed_inputs(root, e) for e in st.E.values()}
    changed = {k: v for k, v in changed.items() if v}
    out = {}
    for cid, v in views.items():
        strong = set(v['support'] + v['unreviewed'] + v['against'])
        counting = strong | set(v['hint_for'] + v['hint_against'])
        for eid in sorted(counting & set(changed), key=lambda k: int(k[1:])):
            pool = strong if eid in strong else counting
            if not any(st.E[x]['closed'] > st.E[eid]['closed'] for x in pool if x not in changed):
                out.setdefault(eid, (changed[eid], []))[1].append(cid)
    return out


def short_list(items, n=3):
    return ', '.join(items[:n]) + (f' and {len(items) - n} more' if len(items) > n else '')


# ---------- generated view, check, brief ----------

def render(st, root):
    names = MODES.get(config(root)['mode'], MODES['research'])
    views, _ = derive(st, review_rules(root))
    out = ['# State', '', '<!-- generated by qcet.py; do not edit -->', '']
    for q in st.Q.values():
        out.append(f"## {q['id']} [{q['status']}] {q['text']}")
        out.append('')
        claims = [c for c in st.C.values() if c['q'] == q['id']]
        for c in claims:
            v = views[c['id']]
            lines = []
            for label, key in (('confirm support', 'support'), ('support awaiting review', 'unreviewed'),
                               ('confirm against', 'against'), ('hint for', 'hint_for'),
                               ('hint against', 'hint_against'), ('running', 'running')):
                if v[key]:
                    lines.append(f"{label}: {', '.join(v[key])}")
            lines += [f"uses {', '.join(c['uses'])}"] if c['uses'] else []
            lines += [f"from {c['origin']}"] if c.get('origin') else []
            lines += v['flags']
            bounded = ' [bounded]' if c['bounded'] else ''
            out.append(f"- **{c['id']}** [{names[v['tier']]}] {c['text']} (v{c['version']}){bounded}")
            out += [f'  - {line}' for line in lines]
        if not claims:
            out.append('- no claims yet')
        out.append('')
    if st.E:
        out += ['## Evidence', '', '| id | kind | level | status | claims | verdicts | note |',
                '| --- | --- | --- | --- | --- | --- | --- |']
        for e in st.E.values():
            verdicts = ', '.join(f"{k}={v['verdict']}" for k, v in e['verdicts'].items())
            note = e['reason'] or (f"demoted: {e['demoted']}" if e['demoted'] else '')
            if e.get('refreshed'):
                note += ('; ' if note else '') + f"inputs refreshed: {e['refreshed']}"
            out.append(f"| [{e['id']}]({EVIDENCE}/{e['id']}_{e['slug']}/) {e['slug']} | {e['kind']} | {e['level']} "
                       f"| {e_status(st, e)} | {', '.join(e['claims'])} | {verdicts} | {note} |")
        out.append('')
    if st.T:
        out += ['## Tasks', '', '| id | status | serves | deps | text | done when |',
                '| --- | --- | --- | --- | --- | --- |']
        for t in st.T.values():
            status = t['status'] + (f" ({t['who']})" if t['who'] and t['status'] == 'claimed' else '')
            text = (f"[{t['text']}]({t['doc']})" if t.get('doc') else t['text']) + (f" — {t['note']}" if t['note'] else '')
            out.append(f"| {t['id']} | {status} | {', '.join(t['serves'])} | {', '.join(t['deps'])} | {text} "
                       f"| {t.get('done_when') or ''} |")
        out.append('')
    return '\n'.join(out).rstrip() + '\n'


REVIEWED_BY = {'human': 'a human', 'other': 'another agent than the one that closed it'}


def check(root, st=None, quick=False, staleness=None):
    """List of (level, message); level is 'error' or 'warn'. `quick` (the git hook) skips hashing inputs, which
    only ever gives warnings."""
    problems = []
    try:
        st = st or load(root)
    except QcetError as exc:
        return [('error', str(exc))]
    config_errors = config_problems(root)
    problems += config_errors
    if config_errors:
        return problems
    review = review_rules(root)
    views, loops = derive(st, review)
    for loop in loops:
        problems.append(('error', f'claims rely on each other in a loop: {loop}'))
    for e in st.E.values():
        if not edir(root, e).is_dir():
            problems.append(('error', f"{e['id']}: folder {EVIDENCE}/{e['id']}_{e['slug']}/ is missing"))
        failed = [t['id'] for t in st.T.values() if e['id'] in t['serves'] and t['status'] == 'failed']
        if e['status'] == 'done' and failed:
            problems.append(('error', f"{e['id']} is done although tasks {failed} serving it failed"))
        if failed_tasks(st, e):
            problems.append(('warn', f"{e['id']} is suspended: {', '.join(failed)} failed. Redo the work "
                                     f"(`t open {failed[0]}`), or close {e['id']} as stopped to give it up"))
        if e['demoted'] and e['level'] == 'confirm':
            problems.append(('warn', f"{e['id']} counts as explore level: {e['demoted']}"))
    for t in st.T.values():
        if t.get('doc') and not (root / t['doc']).exists():
            problems.append(('error', f"{t['id']}: linked document {t['doc']} is missing"))
    for k, v in views.items():
        if v['old']:
            problems.append(('warn', f"{k}: verdicts from {', '.join(v['old'])} were for older wording; "
                                     f"`c accept {k} <E>` the ones that still apply, `c dismiss` the others"))
        if v['tier'] == 'contested':
            problems.append(('warn', f"{k} is contested by {', '.join(v['against'])}: narrow the claim "
                                     f"(`c edit`) or explain (`c resolve`)"))
        for eid in v['unreviewed']:
            who = review[st.E[eid]['kind']]
            problems.append(('warn', f"{k}: support from {eid} counts once {REVIEWED_BY[who]} reviews it "
                                     f"(`c review {k} {eid} ok|reject \"notes\"`)"))
    if not quick:
        if staleness is None:
            staleness = stale_inputs(root, st, views)
        for eid, (files, claims) in sorted(staleness.items(), key=lambda kv: int(kv[0][1:])):
            problems.append(('warn', f"{eid}'s inputs changed since it closed ({short_list(files)}); "
                                     f"{', '.join(claims)} rest{'s' if len(claims) == 1 else ''} on it: rerun in new "
                                     f"evidence, or `e refresh {eid} \"why the change does not matter\"`"))
    problems += agents_problems(root)
    problems += memory_problems(root, st)
    view = root / VIEW
    if not view.is_file() or read(view) != render(st, root):
        problems.append(('error', f'{VIEW} is stale or edited by hand: run `qcet.py render`'))
    return problems


def pick(items, limit, key=None):
    """At most `limit` of `items`, kept in their order (the first by `key` when there are more); and how many are left."""
    if len(items) <= limit:
        return list(items), 0
    order = sorted(range(len(items)), key=lambda i: key(items[i])) if key else range(len(items))
    return [items[i] for i in sorted(list(order)[:limit])], len(items) - limit


def brief(root):
    """What a session reads first. Bounded however long the project runs: past `brief_max_items`, a list shows what
    needs attention and what changed last, and counts the rest."""
    st = load(root)
    cfg = config(root)
    mode, limit = cfg['mode'], cfg['brief_max_items']
    names = MODES.get(mode, MODES['research'])
    views, _ = derive(st, review_rules(root))
    staleness = stale_inputs(root, st, views)
    flags = {k: list(v['flags']) for k, v in views.items()}
    for eid, (files, claims) in staleness.items():
        for k in claims:
            flags[k].append(f"stale: {eid}'s inputs changed ({short_list(files)})")

    def attention(c):
        tier, parked = views[c['id']]['tier'], st.Q[c['q']]['status'] == 'parked'
        rank = (0 if tier == 'contested' else 1 if tier == 'unreviewed' else 2 if flags[c['id']]
                else 3 if tier == 'running' else 4)
        return (parked, rank, -st.touched.get(c['id'], 0))

    keep = {c['id'] for c in pick(list(st.C.values()), limit, attention)[0]}
    out = [f'qcet {__version__} — {root.name} (mode {mode})']
    for q in st.Q.values():
        out.append(f"{q['id']} [{q['status']}] {q['text']}")
        claims = [c for c in st.C.values() if c['q'] == q['id']]
        for c in claims:
            if c['id'] in keep:
                f = flags[c['id']]
                out.append(f"  {c['id']} [{names[views[c['id']]['tier']]}] {c['text']}"
                           + (f"  ({'; '.join(f)})" if f else ''))
        rest = [views[c['id']]['tier'] for c in claims if c['id'] not in keep]
        if rest:
            counts = ', '.join(f'{rest.count(t)} {names[t]}' for t in TIERS if t in rest)
            out.append(f"  ... {len(rest)} more claim{'s' if len(rest) > 1 else ''}: {counts} ({VIEW} lists them)")
    live, more = pick([e for e in st.E.values() if e['status'] in ('open', 'running')], limit,
                      lambda e: (not failed_tasks(st, e), e['status'] != 'running', -st.touched.get(e['id'], 0)))
    if live:
        out.append('Evidence in progress: ' + '; '.join(
            f"{e['id']} {e['slug']} ({e['kind']}, {e['level']}, {e_status(st, e)})" for e in live)
            + (f'; and {more} more ({VIEW})' if more else ''))
    claimed, more = pick([t for t in st.T.values() if t['status'] == 'claimed'], limit)
    if claimed:
        out.append('Claimed tasks: ' + '; '.join(f"{t['id']} {t['text']} ({t['who'] or '?'})" for t in claimed)
                   + (f'; and {more} more ({VIEW})' if more else ''))
    ready, more = pick(ready_tasks(st), limit)
    if ready:
        out.append('Ready tasks: ' + '; '.join(f"{t['id']} {t['text']}" for t in ready)
                   + (f'; and {more} more (`qcet.py t ready`)' if more else ''))
    docs, _ = memory(root)
    if docs:
        out.append(f'Memory ({MEMORY}/; search with `rg <word> {MEMORY}`):')
        out += [f"  {d['file']} — {d['purpose'] or '(no purpose line)'}" for d in docs]
    push = lessons(root, st, 'brief')
    if push:
        out.append(push.lstrip('\n'))
    changes = recent_changes(root)
    if changes:
        out.append(f'Changed in the last {RECENT_HOURS} h, rules and memory (go by the files as they are now):')
        out += [f'  {line}' for line in changes]
    problems = check(root, st, staleness=staleness)
    out.append('Check: ' + ('ok' if not problems else f'{len(problems)} item(s)'))
    warned = 0
    for lvl, msg in problems:      # every error; warnings up to the limit
        warned += lvl == 'warn'
        if lvl == 'error' or warned <= limit:
            out.append(f'  {lvl}: {msg}')
    if warned > limit:
        out.append(f'  ... and {warned - limit} more warnings (`qcet.py check` lists them)')
    return '\n'.join(out)


def ready_tasks(st):
    return [t for t in st.T.values() if t['status'] == 'open'
            and all(st.T[d]['status'] == 'done' for d in t['deps'])]


# ---------- AGENTS.md block ----------

def agents_block():
    return (f'{BLOCK_BEGIN} {__version__}: written by qcet.py; `python3 qcet.py agents` rewrites this block, '
            f'so edit outside it -->\n{AGENTS_RULES}{BLOCK_END}\n')


def agents_text(name):
    """What `init` writes when the project has no AGENTS.md yet."""
    return AGENTS_HEAD.format(name=name) + agents_block()


def agents_blocks(text):
    blocks = list(BLOCK.finditer(text))
    if len(blocks) > 1 or text.count(BLOCK_BEGIN) != len(blocks):
        fail(f'{AGENTS} must hold exactly one qcet block, from a `{BLOCK_BEGIN}` line to a `{BLOCK_END}` line: '
             f'fix it by hand, then run `qcet.py agents`')
    return blocks


def write_agents(root):
    """Create AGENTS.md, add the qcet block to it, or bring the block up to date; say which."""
    path = root / AGENTS
    if not path.is_file():
        write(path, agents_text(root.name))
        return f'wrote {AGENTS}'
    text = read(path).replace('\r\n', '\n')
    blocks = agents_blocks(text)
    if not blocks:
        sep = '' if not text else '\n' if text.endswith('\n') else '\n\n'
        write(path, text + sep + agents_block())
        return f'added the qcet block at the end of {AGENTS}'
    m = blocks[0]
    new = text[:m.start()] + agents_block() + text[m.end():]
    if new == text:
        return f'{AGENTS} is up to date'
    write(path, new)
    return f'updated the qcet block in {AGENTS} (it was from qcet {m.group(1)})'


def agents_problems(root):
    path = root / AGENTS
    if not path.is_file():
        return [('warn', f'no {AGENTS}: `qcet.py agents` writes one with the rules agents need')]
    text = read(path).replace('\r\n', '\n')
    try:
        blocks = agents_blocks(text)
    except QcetError as exc:
        return [('error', str(exc))]
    out = []
    outside = text
    if not blocks:
        out.append(('warn', f'{AGENTS} has no qcet block: `qcet.py agents` adds the rules agents need'))
    else:
        m = blocks[0]
        if m.group(1) != __version__:
            out.append(('warn', f'the qcet block in {AGENTS} is from qcet {m.group(1)}: `qcet.py agents` updates it'))
        elif m.group(0).rstrip('\n') + '\n' != agents_block():
            out.append(('warn', f'the qcet block in {AGENTS} was edited by hand, and `qcet.py agents` would undo that: '
                                f'put project text outside the block'))
        outside = text[:m.start()] + text[m.end():]
    limit = config(root)['agents_max_lines']
    n = sum(1 for line in outside.splitlines() if line.strip())
    if n > limit:
        out.append(('warn', f'{AGENTS} has {n} non-blank lines outside the qcet block (limit {limit}): keep the '
                            f'must-read short and move lessons, commands and paths to {MEMORY}/'))
    return out


# ---------- memory (M) ----------

def parse_when(spec):
    """`e.start t.claim:proof | if: GPU CUDA` -> ([(moment, kind or None)], [words], [problems])."""
    parts = [p.strip() for p in spec.split('|')]
    moments, words, problems = [], [], []
    for tok in re.split(r'[\s,]+', parts[0]):
        if not tok:
            continue
        moment, _, kind = tok.partition(':')
        if moment not in MOMENTS:
            problems.append(f"unknown moment {moment!r} (moments: {', '.join(MOMENTS)})")
        elif kind and kind not in KINDS:
            problems.append(f"unknown evidence kind in {tok!r} (kinds: {', '.join(KINDS)})")
        elif kind and moment == 'brief':
            problems.append('`brief` takes no evidence kind')
        else:
            moments.append((moment, kind or None))
    for p in parts[1:]:
        if p.startswith('if:'):
            words += [w for w in re.split(r'[\s,]+', p[3:]) if w]
        else:
            problems.append(f'{p!r}: write `when: <moments> | if: <words>`')
    if not moments and not problems:
        problems.append('`when:` names no moment')
    return moments, words, problems


def memory(root):
    """Memory files: [{file, purpose, sections}] where sections are the pushed ones; and format problems."""
    base = root / MEMORY
    docs, problems = [], []
    if not base.is_dir():
        return docs, problems
    for path in sorted(base.rglob('*.md')):
        rel = path.relative_to(root).as_posix()
        try:
            lines = read(path).splitlines()
        except (OSError, UnicodeDecodeError) as exc:
            problems.append(('warn', f'{rel}: cannot be read as UTF-8 text ({exc})'))
            continue
        first = next((line for line in lines if line.strip()), '')
        doc = {'file': path.relative_to(base).as_posix(), 'sections': [],
               'purpose': re.sub(r'<!--.*?-->', '', first.lstrip('#')).strip()}
        docs.append(doc)
        if not doc['purpose']:
            problems.append(('warn', f'{rel}: say on the first line what the file is for'))
        stack, fence, last_entry = [], False, -1     # stack: (heading level, pushed section or None)
        for n, line in enumerate(lines, 1):
            if line.lstrip().startswith(('```', '~~~')):
                fence = not fence
                continue
            h = None if fence else HEADING.match(line)
            if h:
                level = len(h.group(1))
                while stack and stack[-1][0] >= level:
                    stack.pop()
                sec = None
                w = WHEN.search(h.group(2))
                if w:
                    moments, words, errs = parse_when(w.group(1))
                    problems += [('warn', f'{rel}:{n}: {e}') for e in errs]
                    sec = {'file': doc['file'], 'title': WHEN.sub('', h.group(2)).strip(), 'line': n,
                           'moments': moments, 'words': words, 'entries': []}
                    doc['sections'].append(sec)
                stack.append((level, sec))
                continue
            sec = next((s for _, s in reversed(stack) if s), None)
            if fence or sec is None or not line.strip() or line.lstrip().startswith('<!--'):
                continue
            if ENTRY.match(line):
                sec['entries'].append({'title': ENTRY.match(line).group(1).strip(), 'text': line.strip(), 'line': n})
                last_entry = n
            elif BULLET.match(line):
                problems.append(('warn', f'{rel}:{n}: in a pushed section every bullet is an entry on one line: '
                                          f'`- **title**: what happens, the fix, source`'))
            elif last_entry == n - 1:
                problems.append(('warn', f'{rel}:{n}: an entry is one line: join this to the line above'))
                last_entry = n
    return docs, problems


def memory_problems(root, st):
    """Format and size problems in memory. All are warnings: notes never block a command or a commit."""
    docs, problems = memory(root)
    cfg = config(root)
    for doc in docs:
        for sec in doc['sections']:
            where = f"{MEMORY}/{doc['file']}"
            if len(sec['entries']) > cfg['memory_max_entries']:
                problems.append(('warn', f"{where}:{sec['line']}: \"{sec['title']}\" has {len(sec['entries'])} "
                                         f"entries and only the first {cfg['memory_max_entries']} are printed: merge "
                                         f"similar ones or delete those a tool now handles; git keeps the old text"))
            for x in sec['entries']:
                at = f"{where}:{x['line']}"
                if len(x['text']) > cfg['memory_max_chars']:
                    problems.append(('warn', f"{at}: entry is {len(x['text'])} characters (limit "
                                             f"{cfg['memory_max_chars']}): keep the story in its source"))
                if len(x['title']) > cfg['memory_max_title']:
                    problems.append(('warn', f"{at}: title is {len(x['title'])} characters (limit "
                                             f"{cfg['memory_max_title']}): the title is what commands print"))
                if not SOURCE.search(x['text'][len(x['title']) + 6:]):
                    problems.append(('warn', f'{at}: give the source (a task or evidence id, a date, a path or a link)'))
                unknown = sorted({k for k in ID.findall(x['text']) if k not in st.table(k)})
                if unknown:
                    problems.append(('warn', f"{at}: {', '.join(unknown)} not found in this project"))
    return problems


def context(root, st, e=None, t=None):
    """Text the `if` words are looked for in (casefolded), and the evidence kinds in play."""
    parts, kinds, evidence = [], set(), [e] if e else []
    if t:
        parts += [t['text'], t.get('done_when') or '', t.get('note') or '']
        if t.get('doc') and (root / t['doc']).is_file():
            parts.append(read(root / t['doc']))
        for k in t['serves']:
            x = st.get(k)
            if k.startswith('E'):
                evidence.append(x)
            else:
                parts.append(x['text'])
    for x in evidence:
        kinds.add(x['kind'])
        parts.append(x['slug'])
        design = edir(root, x) / 'design.md'
        if design.is_file():
            parts.append(read(design))
        parts += [st.C[c]['text'] for c in x['claims']]
    return '\n'.join(parts).casefold(), kinds


def brief_context(root, st):
    parts = [q['text'] for q in st.Q.values() if q['status'] == 'open']
    parts += [context(root, st, e=e)[0] for e in st.E.values() if e['status'] in ('open', 'running')]
    parts += [context(root, st, t=t)[0] for t in st.T.values() if t['status'] in ('open', 'claimed')]
    return '\n'.join(parts).casefold()


def pushed(root, st, moment, e=None, t=None, everything=False):
    """Sections pushed at `moment`; filtered by evidence kind and `if` words unless `everything`."""
    docs, problems = memory(root)
    if everything:
        text, kinds = '', set()
    elif moment == 'brief':
        text, kinds = brief_context(root, st), set()
    else:
        text, kinds = context(root, st, e, t)
    out = []
    for doc in docs:
        for sec in doc['sections']:
            hits = [k for m, k in sec['moments'] if m == moment]
            if not sec['entries'] or not hits:
                continue
            if not everything and not (any(k is None or k in kinds for k in hits)
                                       and (not sec['words'] or any(w.casefold() in text for w in sec['words']))):
                continue
            out.append(sec)
    return out, problems


def describe_when(sec):
    when = ' '.join(m + (f':{k}' if k else '') for m, k in sec['moments'])
    return f"when: {when}" + (f" | if: {' '.join(sec['words'])}" if sec['words'] else '')


def lessons(root, st, moment, e=None, t=None):
    """Memory titles appended to a command's output at a moment. Reading memory never fails the command."""
    try:
        secs, _ = pushed(root, st, moment, e, t)
        limit = config(root)['memory_max_entries']
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return f'\nmemory: could not read {MEMORY}/ ({exc})'
    out = []
    ref = (e or t or {}).get('id')
    show = f"`qcet.py m show {moment}{f' --for {ref}' if ref else ''} --full`"
    if secs:
        out.append(f"memory for {moment} (titles; {show} prints the entries):")
        for sec in secs:
            out.append(f"  {sec['file']} › {sec['title']}")
            out += [f"    - {x['title']}" for x in sec['entries'][:limit]]
            if len(sec['entries']) > limit:
                out.append(f"    ... and {len(sec['entries']) - limit} more ({show})")
    return '\n' + '\n'.join(out) if out else ''


FAIL_HINT = (f'If others would hit this, add an entry to {MEMORY}/ under a section pushed where it would have helped '
             f'(say `when: t.claim | if: <word>`), with source {{id}}.')


def recent_changes(root, hours=RECENT_HOURS):
    """Commits of the last `hours` that touched AGENTS.md or memory, and uncommitted changes to them."""
    try:
        log = git(root, 'log', f'--since={hours} hours ago', '--date=format:%Y-%m-%d %H:%M', '--format=%ad %h %s',
                  '--', AGENTS, MEMORY)
        status = git(root, 'status', '--porcelain', '--untracked-files=all', '--', AGENTS, MEMORY)
    except OSError:
        return []
    lines = [line for line in log.stdout.splitlines() if line.strip()] if log.returncode == 0 else []
    dirty = [line[3:] for line in status.stdout.splitlines() if line.strip()] if status.returncode == 0 else []
    if dirty:
        lines.append('not committed: ' + ', '.join(dirty))
    return lines


def cmd_agents(root):
    done = [write_agents(root)]
    if not (root / MEMORY).exists():
        (root / MEMORY).mkdir()
        write(root / MEMORY / TUTORIAL, TUTORIAL_TEXT)
        done.append(f'created {MEMORY}/{TUTORIAL}')
    return '; '.join(done)


def cmd_m(root, st, a):
    if a.action == 'list':
        if not (root / MEMORY).is_dir():
            return f'no {MEMORY}/ yet: `qcet.py agents` creates it with an example'
        docs, problems = memory(root)
        out = [f'{MEMORY}/ (search with `rg <word> {MEMORY}`):']
        for d in docs:
            out.append(f"  {d['file']} — {d['purpose'] or '(no purpose line)'}")
            out += [f"    pushed: {s['title']} ({len(s['entries'])} entr{'y' if len(s['entries']) == 1 else 'ies'}; "
                    f"{describe_when(s)})" for s in d['sections']]
        out += ['', MEMORY_RULES]
        if problems:
            out.append(f'{len(problems)} problem(s): `qcet.py check` lists them')
        return '\n'.join(out)
    moment = need(a.args, 'moment')
    if moment not in MOMENTS:
        fail(f"unknown moment {moment!r} (moments: {', '.join(MOMENTS)})")
    e = t = None
    if a.target:
        if moment == 'brief':
            fail('brief is about the whole project: drop --for')
        x = st.get(a.target)
        if a.target.startswith('E'):
            e = x
        elif a.target.startswith('T'):
            t = x
        else:
            fail('--for takes an evidence or task id (E3, T2)')
    secs, _ = pushed(root, st, moment, e, t, everything=not a.target)
    if not secs:
        return f'nothing is pushed at {moment}' + (f' for {a.target}' if a.target else '')
    out = []
    for s in secs:
        out.append(f"{s['file']} › {s['title']}" + ('' if a.target else f'  ({describe_when(s)})'))
        out += [f"  {x['text'] if a.full else '- ' + x['title']}" for x in s['entries']]
    return '\n'.join(out)


# ---------- git ----------

def git(root, *args):
    return subprocess.run(['git', *args], cwd=root, capture_output=True, text=True, encoding='utf-8')


def committed_clean(root, path):
    rel = path.relative_to(root).as_posix()
    if git(root, 'rev-parse', '--is-inside-work-tree').returncode != 0:
        fail('confirm level needs the project in git: criteria must be committed before the run')
    if git(root, 'ls-files', '--error-unmatch', rel).returncode != 0:
        fail(f'{rel} is not committed: commit the filled criteria, then start')
    if git(root, 'status', '--porcelain', '--', rel).stdout.strip():
        fail(f'{rel} has uncommitted changes: commit the criteria, then start')
    return git(root, 'rev-parse', 'HEAD').stdout.strip()


def git_ok(root, *args):
    r = git(root, *args)
    if r.returncode != 0:
        fail(f"git {' '.join(args[:2])} failed: {r.stderr.strip() or r.stdout.strip()}")
    return r


def git_paths(root, *args):
    return sorted({p for p in git_ok(root, *args).stdout.split('\0') if p})


# ---------- merge: joining two branches' records ----------

NEW_OPS = ('q.add', 'c.add', 'e.new', 't.add')
PER_ITEM = ('q.status', 'c.edit', 'e.link', 'e.level', 'e.start', 'e.demote', 'e.close', 'e.refresh',
            't.park', 't.open', 't.claim', 't.done', 't.drop')     # two branches cannot both do these to one item
PER_PAIR = ('c.accept', 'c.dismiss', 'c.weaken', 'c.resolve', 'c.review')     # ... or these to one claim and evidence
PATH_FIELDS = ('doc', 'depends', 'changed')     # paths, which may lead into a renamed evidence folder


def identity(ev):
    """What makes an event the same on two branches: its uid (since 0.5), else its exact content."""
    return ev.get('uid') or 'h' + hashlib.sha256(
        json.dumps(ev, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()[:12]


def change_key(ev):
    if ev['op'] in PER_ITEM:
        return (ev['id'],)
    if ev['op'] in PER_PAIR:
        return (ev['id'], ev['e'])
    return None


def dropped_in(events):
    """Identities of events that earlier merges dropped, so that a later merge does not bring them back."""
    return {d['uid'] for ev in events if ev['op'] == 'merge' for d in ev.get('dropped', [])}


def renamer(names):
    """Replace whole ids and folder names in text in one pass, so that C3->C4 and C4->C5 do not chain."""
    if not names:
        return lambda s: s
    pattern = re.compile(r'\b(' + '|'.join(sorted(map(re.escape, names), key=len, reverse=True)) + r')\b')
    return lambda s: pattern.sub(lambda m: names[m.group(1)], s)


def wording(c, version):
    return c['texts'][version - 1] if 1 <= version <= len(c['texts']) else None


def with_wording(events, chosen):
    """Copies of the chosen events, each verdict and claim mark stamped with the wording it was for. Version numbers
    differ between branches; the wording does not."""
    st, out = State(), {}
    for ev in events:
        if identity(ev) in chosen:
            x = json.loads(json.dumps(ev))
            x['uid'] = identity(ev)
            if x['op'] == 'e.close' and x.get('verdicts'):
                versions = x.pop('versions', None) or {}
                x['_wording'] = {k: wording(st.C[k], versions.get(k, st.C[k]['version'])) for k in x['verdicts']}
            if x['op'] in PER_PAIR:
                c = st.C[x['id']]
                x['_text'] = wording(c, x.pop('v', c['version']))
            out[identity(ev)] = x
        st.apply(ev)
    return out


def settle(st, ev):
    """Turn wording stamps into this branch's version numbers just before the event is replayed (0: a wording this
    branch never had, so the verdict shows as one for older wording)."""
    def version(cid, text):
        return max((i + 1 for i, t in enumerate(st.C[cid]['texts']) if t == text), default=0)
    if '_wording' in ev:
        ev['versions'] = {k: version(k, t) for k, t in ev.pop('_wording').items()}
    if '_text' in ev:
        ev['v'] = version(ev['id'], ev.pop('_text'))
    return ev


def translate(ev, ids, rename, rename_path, criteria):
    """The other branch's event in this branch's ids. Criteria text is rewritten only with its design.md."""
    for f in REF_FIELDS:
        if isinstance(ev.get(f), str):
            ev[f] = ids.get(ev[f], ev[f])
    for f in LIST_FIELDS:
        if isinstance(ev.get(f), list):
            ev[f] = [ids.get(k, k) for k in ev[f]]
    for f in ('verdicts', '_wording'):
        if isinstance(ev.get(f), dict):
            ev[f] = {ids.get(k, k): v for k, v in ev[f].items()}
    for f in TEXT_FIELDS:
        if isinstance(ev.get(f), str) and (f != 'criteria' or criteria):
            ev[f] = rename(ev[f])
    for f in PATH_FIELDS:
        if isinstance(ev.get(f), str):
            ev[f] = rename_path(ev[f])
        elif isinstance(ev.get(f), list):
            ev[f] = [rename_path(p) for p in ev[f]]
    if isinstance(ev.get('inputs'), dict):
        ev['inputs'] = {rename_path(p): h for p, h in ev['inputs'].items()}
    return ev


def take_folder(root, rev, src, dst, rename):
    """Write `rev`'s files under `src` to `dst`, with ids renamed in Markdown files, and stage them."""
    for f in git_paths(root, 'ls-tree', '-r', '-z', '--name-only', rev, '--', src + '/'):
        blob = subprocess.run(['git', 'show', f'{rev}:./{f}'], cwd=root, capture_output=True).stdout
        if f.endswith('.md'):
            try:
                blob = rename(blob.decode('utf-8')).encode('utf-8')
            except UnicodeDecodeError:
                pass
        target = root / (dst + f[len(src):])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob)
    if (root / dst).exists():
        git_ok(root, 'add', '--', dst)


def restore_folder(root, folder):
    """Put `folder` back as this branch has it (nothing, if it has none), dropping what the merge brought there."""
    head = git_paths(root, 'ls-tree', '-r', '-z', '--name-only', 'HEAD', '--', folder + '/')
    extra = sorted(set(git_paths(root, 'ls-files', '-z', '--', folder + '/')) - set(head))
    if extra:
        git_ok(root, 'rm', '-q', '-f', '--', *extra)
    if head:
        git_ok(root, 'checkout', 'HEAD', '--', folder)


def cmd_merge(root, a):
    """Join the other branch's events to this one's during `git merge`. Events are matched by uid, so merging the
    same branches again, in either direction, adds nothing twice. Items the other branch created get the next free
    ids here, and its new evidence folders move with them."""
    if git(root, 'rev-parse', '-q', '--verify', 'MERGE_HEAD').returncode != 0:
        for ref, what in (('REBASE_HEAD', 'a rebase'), ('CHERRY_PICK_HEAD', 'a cherry-pick')):
            if git(root, 'rev-parse', '-q', '--verify', ref).returncode == 0:
                fail(f'{what} is in progress: it replays commits one at a time, so qcet cannot join the records. '
                     f'Abort it and `git merge` the branch instead')
        fail(f'no git merge in progress: run this after `git merge <branch>` stops on {STATE_DIR}/{EVENTS}')
    label = git(root, 'name-rev', '--name-only', 'MERGE_HEAD').stdout.strip() or 'the other branch'
    shown = git(root, 'show', f'MERGE_HEAD:./{STATE_DIR}/{EVENTS}')
    if shown.returncode != 0:
        fail(f'{label} has no {STATE_DIR}/{EVENTS}: nothing to join')
    ours = parse_events(git_ok(root, 'show', f'HEAD:./{STATE_DIR}/{EVENTS}').stdout, f'HEAD:{STATE_DIR}/{EVENTS}')
    theirs = parse_events(shown.stdout, f'{label}:{STATE_DIR}/{EVENTS}')
    if not ours or not theirs or identity(ours[0]) != identity(theirs[0]):
        fail(f"this branch and {label} were initialised separately (their first events differ): qcet cannot join "
             f"records that share no start")
    ours_seen, theirs_seen = {identity(ev) for ev in ours}, {identity(ev) for ev in theirs}
    fresh = [ev for ev in theirs if identity(ev) not in ours_seen | dropped_in(ours)]
    fresh_seen = {identity(ev) for ev in fresh}
    mine = [ev for ev in ours if identity(ev) not in theirs_seen | dropped_in(theirs)]
    st_ours = State(ours)

    # ids: items both know keep this branch's id; items only they have get the next free ones here
    here_by_identity = {identity(ev): ev for ev in ours if ev['op'] in NEW_OPS}
    ids, shared, created, folders = {}, set(), [], {}
    counts = {k: len(getattr(st_ours, k)) for k in 'QCET'}
    for ev in theirs:
        if ev['op'] not in NEW_OPS:
            continue
        known = here_by_identity.get(identity(ev))
        if known:
            new = known['id']
            shared.add(new)
        elif identity(ev) in fresh_seen:
            counts[ev['id'][0]] += 1
            new = f"{ev['id'][0]}{counts[ev['id'][0]]}"
            created.append((ev, new))
        else:
            continue
        if new != ev['id']:
            ids[ev['id']] = new
            if ev['op'] == 'e.new':
                folders[f"{ev['id']}_{ev['slug']}"] = f"{new}_{ev['slug']}"
    rename = renamer({**ids, **folders})
    paths = {f'{EVIDENCE}/{o}': f'{EVIDENCE}/{n}' for o, n in folders.items()}

    def rename_path(p):
        for old, new in paths.items():
            if p == old or p.startswith(old + '/'):
                return new + p[len(old):]
        return p

    # what both branches changed since they parted
    def changes(events, to_here):
        out = {}
        for ev in events:
            k = change_key(ev)
            if k and all(to_here(x) in shared for x in k):
                out.setdefault(tuple(to_here(x) for x in k), []).append(ev['op'])
        return out
    here, there = changes(mine, lambda x: x), changes(fresh, lambda x: ids.get(x, x))
    both = sorted(set(here) & set(there))
    drop, dropped = set(), []
    if both:
        listing = '; '.join(f"{'/'.join(k)} (here {', '.join(here[k])}; on {label} {', '.join(there[k])})"
                            for k in both)
        if not a.prefer:
            fail(f"both branches changed {listing}. qcet will not choose: ask the human which side to keep, then run "
                 f"`qcet.py merge --prefer ours` or `--prefer theirs`. The other side's events about these are "
                 f"dropped and kept in the merge record")
        losing, to_here = (fresh, lambda x: ids.get(x, x)) if a.prefer == 'ours' else (mine, lambda x: x)
        closes = set()
        for ev in losing:
            k = change_key(ev)
            if (k and tuple(map(to_here, k)) in both) or (ev['op'] in PER_PAIR and to_here(ev['e']) in closes):
                drop.add(identity(ev))
                dropped.append({'uid': identity(ev), 'side': 'theirs' if a.prefer == 'ours' else 'ours', 'event': ev})
                if ev['op'] == 'e.close':
                    closes.add(to_here(ev['id']))     # their marks on that evidence went with its close

    # replay: this branch's events as they are (renumbered only after a dropped one), then theirs, translated
    stamped = with_wording(theirs, fresh_seen - drop)
    if a.prefer == 'theirs' and drop:
        stamped.update(with_wording(ours, ours_seen - drop))
    new_evidence = {ev['id'] for ev, _ in created if ev['op'] == 'e.new'}
    merged, st = [], State()
    try:
        rewriting = False
        for ev in ours:
            if identity(ev) in drop:
                rewriting = True
                continue
            x = settle(st, stamped[identity(ev)]) if rewriting else ev
            x['seq'] = len(merged) + 1
            st.apply(x)
            merged.append(x)
        for ev in fresh:
            if identity(ev) in drop:
                continue
            criteria = ev['op'] == 'e.start' and ev['id'] in new_evidence
            x = settle(st, translate(stamped[identity(ev)], ids, rename, rename_path, criteria))
            x['seq'] = len(merged) + 1
            st.apply(x)
            merged.append(x)
    except QcetError as exc:
        fail(f'the joined records do not replay ({exc}); nothing was changed')
    record = {'seq': len(merged) + 1, 'ts': now(), 'uid': new_uid(), 'op': 'merge', 'from': label,
              'renamed': ids, 'dropped': dropped}
    if a.prefer and dropped:
        record['kept'] = a.prefer
    st.apply(record)
    merged.append(record)
    loops = sorted(set(derive(st)[1]) - set(derive(st_ours)[1]))
    if loops:
        fail(f"joined, claims would rely on each other in a loop ({'; '.join(loops)}); nothing was changed")
    view = render(st, root)

    # files: their new evidence folders under the new ids; conflicting evidence as the kept side has it
    moves = [(f"{EVIDENCE}/{ev['id']}_{ev['slug']}", f"{EVIDENCE}/{new}_{ev['slug']}")
             for ev, new in created if ev['op'] == 'e.new']
    for src, dst in moves:
        if src != dst:
            restore_folder(root, src)
    for k in both:
        if a.prefer and len(k) == 1 and k[0].startswith('E'):
            e = st_ours.E[k[0]]
            folder = f"{EVIDENCE}/{e['id']}_{e['slug']}"
            restore_folder(root, folder)
            if a.prefer == 'theirs':
                git(root, 'rm', '-r', '-q', '-f', '--ignore-unmatch', '--', folder)
                old = next(f"{EVIDENCE}/{x['id']}_{x['slug']}" for x in theirs
                           if x['op'] == 'e.new' and ids.get(x['id'], x['id']) == e['id'])
                take_folder(root, 'MERGE_HEAD', old, folder, rename)
    for src, dst in moves:
        if src != dst or ids:
            take_folder(root, 'MERGE_HEAD', src, dst, rename)
    write_atomic(root / STATE_DIR / EVENTS, ''.join(json.dumps(ev, ensure_ascii=False) + '\n' for ev in merged))
    write_atomic(root / VIEW, view)
    git_ok(root, 'add', '--', f'{STATE_DIR}/{EVENTS}', VIEW)

    out = [f"joined {len(fresh_seen - drop)} event(s) from {label} to the {len(ours_seen - drop)} here"]
    renumbered = [(ev['id'], new) for ev, new in created if ev['id'] != new]
    if renumbered:
        out.append(f"renumbered from {label}: {', '.join(f'{k} -> {v}' for k, v in renumbered)}; its new evidence "
                   f"folders and the Markdown in them follow")
    if dropped:
        out.append(f"kept {a.prefer} for {listing}; dropped the other side's "
                   + ', '.join(f"{d['event']['op']} {d['event'].get('id', '')}".strip() for d in dropped)
                   + ' (kept in the merge record)')
    if ids:
        moved = [d for pair in moves for d in pair]
        base = git(root, 'merge-base', 'HEAD', 'MERGE_HEAD').stdout.strip()
        theirs_changed = git(root, 'diff', '--name-only', '--relative', '-z', base, 'MERGE_HEAD').stdout.split('\0')
        pattern = re.compile(r'\b(' + '|'.join(map(re.escape, ids)) + r')\b')
        mentions = []
        for f in theirs_changed:
            if (f.endswith('.md') and f != VIEW and not any(f.startswith(d + '/') for d in moved)
                    and (root / f).is_file()):
                try:
                    found = sorted(set(pattern.findall(read(root / f))))
                except (OSError, UnicodeDecodeError):
                    continue
                if found:
                    mentions.append(f"{f} ({', '.join(found)})")
        if mentions:
            out.append(f"changed on {label} and mentioning renumbered ids, which qcet did not rewrite: "
                       f"{'; '.join(mentions)}. Where they mean {label}'s items, update them")
        strays = [f"{EVIDENCE}/{o}/ (here {n})" for o, n in folders.items()
                  if f"{EVIDENCE}/{o}" not in moved and (root / EVIDENCE / o).exists()]
        if strays:
            out.append(f"files from {label} under its old folder names: {', '.join(strays)}: move them by hand")
    left = git_paths(root, 'diff', '--name-only', '--diff-filter=U', '--relative', '-z')
    out.append(f"still conflicted: {', '.join(left)}; resolve them, then `git commit`" if left else 'next: `git commit`')
    return '\n'.join(out)


# ---------- commands ----------

def cmd_init(root, a):
    root = Path(root or os.getcwd()).resolve()
    if (root / STATE_DIR / EVENTS).exists():
        fail(f'{root} is already a qcet project')
    if (root / AGENTS).is_file():
        agents_blocks(read(root / AGENTS).replace('\r\n', '\n'))    # refuse before creating anything
    (root / STATE_DIR).mkdir(exist_ok=True)
    (root / EVIDENCE).mkdir(exist_ok=True)
    write(root / STATE_DIR / CONFIG, json.dumps({**DEFAULT_CONFIG, 'mode': a.mode}, indent=2) + '\n')
    write(root / STATE_DIR / EVENTS, '')
    attrs = root / '.gitattributes'
    have = read(attrs) if attrs.is_file() else ''
    if GITATTRIBUTES.splitlines()[0] not in have:
        write(attrs, have + ('' if not have or have.endswith('\n') else '\n') + GITATTRIBUTES)
    ignore = root / '.gitignore'
    have = read(ignore) if ignore.is_file() else ''
    if '.qcet/lock' not in have:
        write(ignore, have + ('' if not have or have.endswith('\n') else '\n') + GITIGNORE)
    st = State()
    append(root, st, {'op': 'init', 'mode': a.mode, 'version': __version__})
    return (f'initialised {root} (mode {a.mode}); {cmd_agents(root)}. Next: write the must-read part of {AGENTS} '
            f'(outside the qcet block), then `qcet.py q add`')


def new_uid():
    return secrets.token_hex(6)


def append(root, st, ev):
    ev = {'seq': st.seq + 1, 'ts': now(), 'uid': new_uid(), **ev}
    st.apply(ev)
    with open(root / STATE_DIR / EVENTS, 'a', encoding='utf-8', newline='\n') as fh:
        fh.write(json.dumps(ev, ensure_ascii=False) + '\n')
        fh.flush()
        os.fsync(fh.fileno())
    write_atomic(root / VIEW, render(st, root))
    return ev


def cmd_q(root, st, a):
    if a.action == 'add':
        key = st.next_id('Q')
        append(root, st, {'op': 'q.add', 'id': key, 'text': one_line(a.args, 'question')})
        return key
    q = st.get(need(a.args, 'Q id'))
    status = {'park': 'parked', 'open': 'open'}[a.action]
    append(root, st, {'op': 'q.status', 'id': q['id'], 'status': status})
    return f"{q['id']} {status}"


def cmd_c(root, st, a):
    if a.action == 'add':
        if len(a.args) != 2:
            fail('usage: c add Q1 "claim text"')
        q = st.get(a.args[0])
        uses = split_ids(a.uses)
        for k in uses:
            st.get(k)
        ev = {'op': 'c.add', 'id': st.next_id('C'), 'q': q['id'], 'text': one_line(a.args[1:], 'claim'),
              'uses': uses, 'bounded': bool(a.bounded)}
        if a.origin:
            st.get(a.origin)
            ev['origin'] = a.origin
        append(root, st, ev)
        return ev['id'] + (f' (data from {a.origin} suggested it, so {a.origin} does not count as its evidence)'
                           if a.origin else '')
    c = st.get(need(a.args, 'C id'))
    if a.action == 'edit':
        text = one_line(a.args[1:], 'claim')
        if text == c['text']:
            fail('same wording as now')
        before = claim_view(st, c['id'])
        ev = {'op': 'c.edit', 'id': c['id'], 'text': text}
        if a.bounded or a.unbounded:
            ev['bounded'] = bool(a.bounded)
        append(root, st, ev)
        counted = sorted(set(sum((before[k] for k in ('support', 'unreviewed', 'against', 'hint_for',
                                                      'hint_against')), [])))
        return (f"{c['id']} is now v{c['version']}" + (f"; verdicts from {', '.join(counted)} were for the old wording "
                f"and stop counting until `c accept`" if counted else ''))
    if a.action == 'depend':
        on = st.get(need(a.args[1:], 'C id it relies on'))
        if on['id'] == c['id'] or on['id'] in c['uses']:
            fail(f"{c['id']} already relies on {on['id']}" if on['id'] in c['uses'] else 'a claim cannot rely on itself')
        if would_loop(st, c['id'], on['id']):
            fail(f"{on['id']} already relies on {c['id']}: that would be a loop")
        append(root, st, {'op': 'c.depend', 'id': c['id'], 'on': on['id']})
        return f"{c['id']} relies on {', '.join(c['uses'])}"
    e = st.get(need(a.args[1:], 'E id'))
    v = e['verdicts'].get(c['id'])
    if e['status'] != 'done' or not v or v['verdict'] == 'none':
        fail(f"{e['id']} gave no verdict on {c['id']}")
    key = f"{e['id']}@{c['version']}"
    current = v['version'] == c['version'] or key in c['accepted']
    if a.action in ('accept', 'dismiss'):
        if current:
            fail(f"{e['id']} already counts for the current wording of {c['id']}")
        if key in c['dismissed']:
            fail(f"{e['id']} was already dismissed for {c['id']} v{c['version']}")
        if a.action == 'accept':
            append(root, st, {'op': 'c.accept', 'id': c['id'], 'e': e['id'], 'v': c['version']})
            return f"{e['id']}'s {v['verdict']} now counts for {c['id']} v{c['version']}"
        reason = one_line(a.args[2:], 'reason')
        append(root, st, {'op': 'c.dismiss', 'id': c['id'], 'e': e['id'], 'v': c['version'], 'reason': reason})
        return f"{e['id']} does not count for {c['id']} v{c['version']}: {reason}"
    if not current:
        fail(f"{e['id']} was for older wording of {c['id']} and does not count now: `c accept {c['id']} {e['id']}` "
             f"first if it still applies")
    if a.action == 'review':
        reviewer = review_rules(root)[e['kind']]
        if v['verdict'] != 'support' or e['level'] != 'confirm' or e['demoted'] or reviewer == 'none':
            fail(f"{e['id']} needs no review for {c['id']}: only confirm-level support is reviewed, and only for kinds "
                 f"the config sends to review (review.{e['kind']} is {reviewer}). To lower support use `c weaken`")
        if key in c['reviewed']:
            fail(f"{e['id']} was already reviewed for {c['id']} v{c['version']}")
        if len(a.args) < 4 or a.args[2] not in ('ok', 'reject'):
            fail('usage: c review C1 E3 ok|reject "notes" [--who name]')
        ev = {'op': 'c.review', 'id': c['id'], 'e': e['id'], 'v': c['version'], 'ok': a.args[2] == 'ok',
              'notes': one_line(a.args[3:], 'notes')}
        if reviewer == 'human':
            ev['via'] = human_at_terminal()
            if not ev['via']:
                fail(f"review.{e['kind']} is human: run it yourself in a terminal (or set QCET_HUMAN=1 for this one "
                     f"command)")
        else:
            if not a.who:
                fail(f"review.{e['kind']} is other: give --who, a name other than the one that closed {e['id']}")
            if a.who == e['who']:
                fail(f"{a.who} closed {e['id']}; the review must come from someone else")
        if a.who:
            ev['who'] = a.who
        append(root, st, ev)
        return f"{c['id']}: {e['id']} reviewed: {a.args[2]}"
    if a.action == 'weaken':
        if v['verdict'] != 'support' or e['level'] != 'confirm' or e['demoted'] or key in c['weakened']:
            fail(f"only a confirm-level support that still counts can be weakened; {e['id']} is not one for "
                 f"{c['id']} (a verdict against can only be explained with `c resolve`)")
        append(root, st, {'op': 'c.weaken', 'id': c['id'], 'e': e['id'], 'v': c['version'],
                          'reason': one_line(a.args[2:], 'reason')})
        return f"{e['id']} now counts only as a hint for {c['id']}"
    if a.action == 'resolve':
        if v['verdict'] != 'against' or e['level'] != 'confirm' or e['demoted']:
            fail(f"only a confirm-level verdict against needs resolving; {e['id']} is not one for {c['id']}")
        reason = one_line(a.args[2:], 'reason')
        append(root, st, {'op': 'c.resolve', 'id': c['id'], 'e': e['id'], 'v': c['version'], 'reason': reason})
        return f"{e['id']} now shows as an explained hint against {c['id']}"
    fail(f'unknown action c {a.action}')


def cmd_e(root, st, a):
    if a.action == 'new':
        slug = need(a.args, 'slug')
        if not SLUG.match(slug):
            fail('slug: 2-40 chars of lowercase letters, digits, _ or -')
        claims = split_ids(a.claims)
        for k in claims:
            st.get(k)
        level = a.level
        if level == 'confirm' and not claims:
            fail('confirm-level evidence must serve at least one claim (--claims C1)')
        key = st.next_id('E')
        e = {'id': key, 'slug': slug}
        path = edir(root, e)
        if path.exists():
            fail(f'{path} already exists')
        path.mkdir(parents=True)
        fmt = dict(id=key, slug=slug, level=level, kind=a.kind, claims=', '.join(claims) or '(none yet)',
                   criteria=CRITERIA, sources=SOURCES, depends=DEPENDS, draft=DRAFT_MARK)
        write(path / 'design.md', DESIGN_TEMPLATE.format(**fmt))
        write(path / 'result.md', RESULT_TEMPLATE.format(**fmt))
        append(root, st, {'op': 'e.new', 'id': key, 'slug': slug, 'level': level, 'kind': a.kind, 'claims': claims})
        return f'{key} -> {path.relative_to(root).as_posix()}/' + lessons(root, st, 'e.new', e=st.E[key])
    e = st.get(need(a.args, 'E id'))
    path = edir(root, e)
    if a.action == 'log':
        text = one_line(a.args[1:], 'log line')
        if not (path / 'log.md').is_file():
            write(path / 'log.md', LOG_TEMPLATE.format(id=e['id']))
        with open(path / 'log.md', 'a', encoding='utf-8', newline='\n') as fh:
            fh.write(f'- {now()} {text}\n')
        return f"logged to {e['id']}"
    if a.action == 'close':
        return close_evidence(root, st, e, a)
    if a.action == 'refresh':
        if e['status'] != 'done' or not e.get('depends'):
            fail(f"{e['id']} records no inputs: only done evidence whose result listed ## {DEPENDS} has any")
        changed = changed_inputs(root, e)
        if not changed:
            fail(f"{e['id']}'s inputs have not changed since it closed")
        reason = one_line(a.args[1:], 'reason')
        append(root, st, {'op': 'e.refresh', 'id': e['id'], 'inputs': snapshot(root, e['depends']),
                          'changed': changed, 'reason': reason})
        return f"{e['id']}: inputs recorded as they are now; the change to {short_list(changed)} does not matter: {reason}"
    if e['status'] not in ('open', 'running'):
        fail(f"{e['id']} is already {e['status']}: open new evidence (`e new <slug>`) for more work")
    if a.action == 'link':
        c = st.get(need(a.args[1:], 'C id'))
        if c['id'] in e['claims']:
            fail(f"{e['id']} already serves {c['id']}")
        if e['level'] == 'confirm' and e['status'] == 'running':
            fail(f"a started confirm-level evidence cannot take new claims: its criteria did not cover them. Test "
                 f"{c['id']} in new evidence (`e new <slug> --level confirm --claims {c['id']}`)")
        append(root, st, {'op': 'e.link', 'id': e['id'], 'c': c['id']})
        return f"{e['id']} serves {', '.join(e['claims'])}"
    if a.action == 'promote':
        if e['level'] == 'confirm':
            fail(f"{e['id']} is already confirm level")
        if e['status'] != 'open' or not e['claims']:
            fail(f"promote only before start, and only evidence that serves a claim (`e link {e['id']} C1` first); "
                 f"once started, confirm in new evidence (`e new <slug> --level confirm --claims C1`)")
        append(root, st, {'op': 'e.level', 'id': e['id'], 'level': 'confirm'})
        return f"{e['id']} is confirm level: fill ## {CRITERIA}, commit, then `e start {e['id']}`"
    if a.action == 'demote':
        if e['level'] != 'confirm' or e['demoted']:
            fail(f"{e['id']} already counts as explore level")
        append(root, st, {'op': 'e.demote', 'id': e['id'], 'reason': one_line(a.args[1:], 'reason')})
        return f"{e['id']} will count as explore level"
    if a.action == 'start':
        if e['status'] == 'running':
            fail(f"{e['id']} is already running")
        ev = {'op': 'e.start', 'id': e['id']}
        if e['level'] == 'confirm':
            design = path / 'design.md'
            rel = design.relative_to(root).as_posix()
            frozen = section(read(design), CRITERIA)
            if not frozen:
                fail(f'fill ## {CRITERIA} in {rel} before starting')
            ev['commit'] = committed_clean(root, design)
            ev['criteria'] = frozen
        append(root, st, ev)
        return (f"{e['id']} running" + (f" with criteria fixed at {ev['commit'][:10]}" if 'commit' in ev else '')
                + lessons(root, st, 'e.start', e=e))
    fail(f'unknown action e {a.action}')


def close_evidence(root, st, e, a):
    if e['status'] not in ('open', 'running'):
        fail(f"{e['id']} is already {e['status']}: open new evidence (`e new <slug>`) for more work")
    path = edir(root, e)
    if a.status == 'stopped':
        if a.verdict:
            fail('stopped evidence measured nothing, so it gives no verdicts')
        if not a.reason:
            fail('--status stopped needs --reason')
        append(root, st, {'op': 'e.close', 'id': e['id'], 'status': 'stopped', 'reason': a.reason})
        listed = (f"; it stays listed under {', '.join(e['claims'])} as a stopped confirm attempt"
                  if e['level'] == 'confirm' and e['criteria'] is not None and e['claims'] else '')
        return (f"{e['id']} stopped (not evidence for or against anything){listed}" + lessons(root, st, 'fail', e=e)
                + '\n' + FAIL_HINT.format(id=e['id']))
    if a.status != 'done':
        fail('--status done or --status stopped')
    if e['level'] == 'confirm' and e['status'] != 'running':
        fail(f"{e['id']} is confirm level but never started: fill ## {CRITERIA}, commit, then `e start {e['id']}`")
    tasks = [t for t in st.T.values() if e['id'] in t['serves']]
    failed = failed_tasks(st, e)
    if failed:
        fail(f"{e['id']} is suspended: {', '.join(failed)} failed, and a failed task is not a result. Redo the work "
             f"(`t open {failed[0]}`, or a new task and `t drop {failed[0]}`), or close as stopped to give it up")
    unfinished = [t['id'] for t in tasks if t['status'] in ('open', 'claimed')]
    if unfinished:
        u = unfinished[0]
        fail(f"tasks {', '.join(unfinished)} serving {e['id']} are not finished: `t done {u}` when the work is done, "
             f"`t done {u} --fail` if it failed, or `t drop {u} \"why\"` if it is not needed")
    result = path / 'result.md'
    if not result.is_file():
        fail(f'{result} is missing')
    text = read(result)
    if DRAFT_MARK in text:
        fail(f"{result.relative_to(root).as_posix()} is still the template: write the result and delete the qcet:draft line")
    verdicts = {}
    for item in split_ids(a.verdict):
        k, _, v = item.partition('=')
        if v not in VERDICTS:
            fail(f'verdict {item!r}: use C1=support, C1=against or C1=none')
        verdicts[k.strip()] = v
    missing = [k for k in e['claims'] if k not in verdicts]
    extra = [k for k in verdicts if k not in e['claims']]
    if missing:
        fail(f"give a verdict for every claim {e['id']} serves (support / against / none); missing: {', '.join(missing)}")
    if extra:
        fail(f"{', '.join(extra)} not served by {e['id']}; `e link` it before closing")
    ev = {'op': 'e.close', 'id': e['id'], 'status': 'done', 'verdicts': verdicts,
          'versions': {k: st.C[k]['version'] for k in verdicts}}
    note = ''
    depends = backticked(text, DEPENDS)
    if depends:
        ev['depends'] = resolve_inputs(root, path, depends)
        ev['inputs'] = snapshot(root, ev['depends'])
        note += f"; inputs recorded: {len(ev['inputs'])} file{'s' if len(ev['inputs']) != 1 else ''}"
    if e['level'] == 'confirm':
        paths = source_paths(text)
        if not paths:
            fail(f'confirm-level result needs a ## {SOURCES} section listing, in backticks, the files that hold the '
                 f'numbers, the proof or the check output')
        lost = [p for p in paths if not ((root / p).exists() or (path / p).exists())]
        if lost:
            fail(f"sources not found: {', '.join(lost)}")
        if not e['demoted'] and section(read(path / 'design.md'), CRITERIA) != e['criteria']:
            ev['demoted'] = 'criteria changed after start'
            note = f' — CRITERIA CHANGED AFTER START, so {e["id"]} counts as explore level'
        reviewer = review_rules(root)[e['kind']]
        if reviewer != 'none' and not (e['demoted'] or ev.get('demoted')) and 'support' in verdicts.values():
            if reviewer == 'other' and not a.who:
                fail(f"review.{e['kind']} is other: close with --who <name>, so the review can come from someone else")
            note += f" — support counts once {REVIEWED_BY[reviewer]} runs `c review`"
    if a.who:
        ev['who'] = a.who
    append(root, st, ev)
    return (f"{e['id']} done: {', '.join(f'{k}={v}' for k, v in verdicts.items()) or 'no claims'}{note}"
            + lessons(root, st, 'e.close', e=e))


def cmd_t(root, st, a):
    if a.action == 'ready':
        return '\n'.join(f"{t['id']} {t['text']}" for t in ready_tasks(st)) or 'no ready tasks'
    if a.action == 'add':
        serves, deps = split_ids(a.serves), split_ids(a.deps)
        for k in serves + deps:
            st.get(k)
        if any(not d.startswith('T') for d in deps):
            fail('--deps takes task ids')
        ev = {'op': 't.add', 'id': st.next_id('T'), 'text': one_line(a.args, 'task'), 'serves': serves, 'deps': deps}
        if a.done_when:
            ev['done_when'] = one_line([a.done_when], '--done-when')
        if a.doc:
            doc = Path(a.doc)
            doc = (Path(os.getcwd()) / doc).resolve() if not doc.is_absolute() else doc
            if not doc.exists():
                fail(f'{a.doc} does not exist: write the document first, then link it')
            ev['doc'] = os.path.relpath(doc, root).replace(os.sep, '/')
        append(root, st, ev)
        return ev['id']
    t = st.get(need(a.args, 'T id'))
    if a.action == 'claim':
        if t['status'] != 'open':
            fail(task_state(t))
        blocked = [d for d in t['deps'] if st.T[d]['status'] != 'done']
        if blocked:
            fail(f"{t['id']} waits for {', '.join(blocked)}: finish {'them' if len(blocked) > 1 else 'it'} first "
                 f"(`t done {blocked[0]}`)")
        append(root, st, {'op': 't.claim', 'id': t['id'], 'who': a.who})
        return f"{t['id']} claimed" + lessons(root, st, 't.claim', t=t)
    if a.action == 'note':
        append(root, st, {'op': 't.note', 'id': t['id'], 'note': one_line(a.args[1:], 'note')})
        return f"{t['id']}: {t['note']}"
    if a.action == 'park':
        if t['status'] not in ('open', 'claimed'):
            fail(task_state(t))
        append(root, st, {'op': 't.park', 'id': t['id'], 'reason': one_line(a.args[1:], 'reason')})
        return f"{t['id']} parked"
    if a.action == 'open':
        if t['status'] not in ('parked', 'failed'):
            fail(f"{t['id']} is {t['status']}: only a parked or a failed task opens again")
        was = t['status']
        append(root, st, {'op': 't.open', 'id': t['id']})
        resumed = [k for k in t['serves'] if k.startswith('E') and st.E[k]['status'] in ('open', 'running')
                   and not failed_tasks(st, st.E[k])] if was == 'failed' else []
        return f"{t['id']} open" + (f" to redo; {', '.join(resumed)} resumed" if resumed else '')
    if a.action == 'done':
        if t['status'] not in ('open', 'claimed'):
            fail(task_state(t))
        append(root, st, {'op': 't.done', 'id': t['id'], 'ok': not a.fail, 'note': a.note})
        if a.fail:
            held = [k for k in t['serves'] if k.startswith('E') and st.E[k]['status'] in ('open', 'running')]
            note = (f"; {', '.join(held)} suspended until the work is redone (`t open {t['id']}`) or closed as "
                    f"stopped" if held else '')
            return (f"{t['id']} failed{note}" + lessons(root, st, 'fail', t=t) + '\n'
                    + FAIL_HINT.format(id=t['id']))
        return (f"{t['id']} done" + (f" (done when: {t['done_when']})" if t.get('done_when') else '')
                + lessons(root, st, 't.done', t=t))
    if a.action == 'drop':
        if t['status'] in ('done', 'dropped'):
            fail(task_state(t))
        append(root, st, {'op': 't.drop', 'id': t['id'], 'reason': one_line(a.args[1:], 'reason')})
        return f"{t['id']} dropped"
    fail(f'unknown action t {a.action}')


def task_state(t):
    """Why a task cannot do what was asked, and what to run instead."""
    k = t['id']
    hint = {'open': f'`t claim {k}`, or `t done {k}` when the work is finished',
            'claimed': f"claimed by {t.get('who') or 'someone'}; `t done {k}` (or `--fail`) when the work ends",
            'parked': f'`t open {k}` first',
            'failed': f'`t open {k}` to redo it, or `t drop {k} "why"`',
            'done': 'nothing left to do; `t add` a new task for more work',
            'dropped': '`t add` a new task if the work is needed after all'}.get(t['status'], 'see `qcet.py brief`')
    return f"{k} is {t['status']}: {hint}"


HOOK = """#!/bin/sh
# installed by qcet.py: refuse commits while the qcet check reports errors
cd "$(git rev-parse --show-toplevel)/{root}" || exit 1
PY=$(command -v python3 || command -v python)
exec "$PY" "{script}" check --quiet
"""


def cmd_hooks(root, a, script=None):
    if a.target != 'git':
        fail('only `hooks install git` exists in this version')
    r = git(root, 'rev-parse', '--git-path', 'hooks')
    top = git(root, 'rev-parse', '--show-toplevel')
    if r.returncode != 0 or top.returncode != 0:
        fail('not a git repository')
    hooks = (root / r.stdout.strip()).resolve()
    hooks.mkdir(parents=True, exist_ok=True)
    hook = hooks / 'pre-commit'
    if hook.exists() and 'qcet.py' not in read(hook):
        fail(f'{hook} exists and is not ours; add `python3 qcet.py check --quiet` to it by hand')
    script = Path(script or __file__).resolve()
    try:
        script = script.relative_to(root)
    except ValueError:
        pass
    # git runs hooks at the top of the work tree; the project may be a folder below it
    where = Path(os.path.relpath(root, Path(top.stdout.strip()).resolve())).as_posix()
    write(hook, HOOK.format(root=where, script=script.as_posix()))
    os.chmod(hook, 0o755)
    return f'installed {hook}'


def version_key(v):
    try:
        return tuple(int(x) for x in v.split('.'))
    except ValueError:
        return (0,)


def cmd_install(a):
    """Copy this qcet.py into a project and set it up there: `init` in a new project; in an existing one, the copy
    and the qcet block in AGENTS.md are upgraded. Adds the git hook where the project is in git."""
    target = Path(a.folder).resolve()
    if not target.is_dir():
        fail(f'{a.folder} is not a folder')
    src, dst = Path(__file__).resolve(), target / 'qcet.py'
    out = []
    if dst.exists() and dst.samefile(src):
        pass
    else:
        old = None
        if dst.exists():
            m = re.search(r"^__version__ = '([^']+)'", read(dst), re.M)
            old = m.group(1) if m else 'an unknown version'
            if m and version_key(old) > version_key(__version__):
                fail(f'{dst} is qcet {old}, newer than this copy ({__version__}): install from the newer one')
        dst.write_bytes(src.read_bytes())
        out.append(f'copied qcet {__version__} to {dst}' + (f' (was {old})' if old else ''))
    if (target / STATE_DIR / EVENTS).is_file():
        out.append(cmd_agents(target))
    else:
        out.append(cmd_init(target, a))
    if git(target, 'rev-parse', '--is-inside-work-tree').returncode == 0:
        try:
            out.append(cmd_hooks(target, argparse.Namespace(target='git'), script=dst))
        except QcetError as exc:
            out.append(f'git hook not installed: {exc}')
    claude = target / 'CLAUDE.md'
    if not (claude.is_file() and '@AGENTS.md' in read(claude)):
        out.append('Claude Code reads CLAUDE.md, not AGENTS.md: put a line `@AGENTS.md` in CLAUDE.md')
    return '\n'.join(out)


def one_line(parts, what):
    text = ' '.join(parts).strip()
    if not text or '\n' in text:
        fail(f'{what}: one non-empty line')
    return text


def need(args, what):
    if not args:
        fail(f'missing {what}: `qcet.py <command> --help` shows the usage')
    return args[0]


def usage(cmd):
    """The usage lines for one command, taken from the module docstring so they are written once."""
    return '\n'.join(line.rstrip() for line in __doc__.splitlines() if re.match(rf'  qcet\.py {cmd}\b', line))


def parser():
    raw = argparse.RawDescriptionHelpFormatter
    p = argparse.ArgumentParser(prog='qcet.py', description=__doc__, formatter_class=raw)
    p.add_argument('--version', action='version', version=__version__)
    sub = p.add_subparsers(dest='cmd', required=True)

    def command(name):
        return sub.add_parser(name, description=usage(name), formatter_class=raw)

    s = command('init')
    s.add_argument('--mode', choices=sorted(MODES), default='research')
    s = command('install')
    s.add_argument('folder', nargs='?', default='.')
    s.add_argument('--mode', choices=sorted(MODES), default='research')
    command('brief')
    s = command('check')
    s.add_argument('--quiet', action='store_true')
    command('render')
    s = command('q')
    s.add_argument('action', choices=['add', 'park', 'open'])
    s.add_argument('args', nargs='*')
    s = command('c')
    s.add_argument('action', choices=['add', 'edit', 'depend', 'accept', 'dismiss', 'weaken', 'resolve', 'review'])
    s.add_argument('args', nargs='*')
    s.add_argument('--uses')
    s.add_argument('--from', dest='origin')
    s.add_argument('--bounded', action='store_true')
    s.add_argument('--unbounded', action='store_true')
    s.add_argument('--who')
    s = command('e')
    s.add_argument('action', choices=['new', 'link', 'promote', 'demote', 'start', 'log', 'close', 'refresh'])
    s.add_argument('args', nargs='*')
    s.add_argument('--claims')
    s.add_argument('--level', choices=LEVELS)
    s.add_argument('--kind', choices=KINDS, default='experiment')
    s.add_argument('--status')
    s.add_argument('--verdict')
    s.add_argument('--reason')
    s.add_argument('--who')
    s = command('t')
    s.add_argument('action', choices=['add', 'claim', 'note', 'park', 'open', 'done', 'drop', 'ready'])
    s.add_argument('--done-when', dest='done_when')
    s.add_argument('--doc')
    s.add_argument('args', nargs='*')
    s.add_argument('--serves')
    s.add_argument('--deps')
    s.add_argument('--who')
    s.add_argument('--fail', action='store_true')
    s.add_argument('--note')
    s = command('m')
    s.add_argument('action', nargs='?', choices=['list', 'show'], default='list')
    s.add_argument('args', nargs='*')
    s.add_argument('--for', dest='target')
    s.add_argument('--full', action='store_true')
    command('agents')
    s = command('hooks')
    s.add_argument('action', choices=['install'])
    s.add_argument('target')
    s = command('merge')
    s.add_argument('--prefer', choices=['ours', 'theirs'])
    return p


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:   # agents read piped output as UTF-8; Windows would otherwise use the locale code page
            if stream.isatty():
                stream.reconfigure(errors='backslashreplace')
            else:
                stream.reconfigure(encoding='utf-8', errors='backslashreplace')
        except (AttributeError, ValueError):
            pass
    a = parser().parse_args(argv)
    if a.cmd == 'e':
        a.level = a.level or 'explore'
    if a.cmd == 'c' and a.bounded and a.unbounded:
        print('qcet: --bounded or --unbounded, not both', file=sys.stderr)
        return 2
    try:
        if a.cmd == 'init':
            print(cmd_init(None, a))
            return 0
        if a.cmd == 'install':
            print(cmd_install(a))
            return 0
        root = find_root()
        if a.cmd == 'brief':
            print(brief(root))
            return 0
        if a.cmd == 'check':
            problems = check(root, quick=a.quiet)
            for lvl, msg in problems:
                if not (a.quiet and lvl == 'warn'):
                    print(f'{lvl}: {msg}', file=sys.stderr if lvl == 'error' else sys.stdout)
            if not a.quiet and not problems:
                print('check ok')
            return 1 if any(lvl == 'error' for lvl, _ in problems) else 0
        if a.cmd == 'merge':     # before reading the config, which the merge may have left conflicted too
            with locked(root):
                print(cmd_merge(root, a))
            return 0
        config(root)
        if a.cmd == 'hooks':
            print(cmd_hooks(root, a))
            return 0
        if a.cmd == 'agents':
            print(cmd_agents(root))
            return 0
        if a.cmd == 'm':
            print(cmd_m(root, load(root), a))
            return 0
        with locked(root):
            st = load(root)
            if a.cmd == 'render':
                write_atomic(root / VIEW, render(st, root))
                print(f'wrote {VIEW}')
                return 0
            print({'q': cmd_q, 'c': cmd_c, 'e': cmd_e, 't': cmd_t}[a.cmd](root, st, a))
        return 0
    except QcetError as exc:
        print(f'qcet: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
