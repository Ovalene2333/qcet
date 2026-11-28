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
  qcet.py t add "text" [--serves E1,C2] [--deps T1] [--done-when "..."] [--doc path]
  qcet.py t claim T1 [--who name] | t note T1 "..." | t park T1 "why" | t done T1 [--fail] [--note "..."] | t drop T1 "why" | t ready
  qcet.py t open T1                       back to open: a parked task, or a failed one to redo (resumes its evidence)
  qcet.py m [list]                        memory files, what they are for, which sections are pushed when
  qcet.py m show <moment> [--for E3|T2] [--full]   what that moment prints (with --for: filtered as it would be)
  qcet.py agents                          write or update the qcet block in AGENTS.md (and seed .qcet-memory/)
  qcet.py hooks install git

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
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

__version__ = '0.4.1'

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
- A failed task suspends its evidence until the work is redone (`t open T1` to retry it); it is not a negative result. Close evidence as `stopped` only to give it up.
- Confirm-level evidence: fill `## Criteria` in its `design.md`, commit, then `e start`. Changing the criteria afterwards demotes the evidence to explore level.
- Every confirm-level result lists the files holding its numbers, proof or check output under `## Sources`.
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

- **Report every confirm attempt for this claim, stopped ones included**: a claim confirmed on the third try reads like one that passed at once; say in the result which attempts were stopped after their numbers were seen, and why. Source: qcet docs/DESIGN.md, open questions.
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


def source_paths(result_text):
    return re.findall(r'`([^`]+)`', section(result_text, SOURCES) or '')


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
    events = []
    for n, line in enumerate(read(path).splitlines(), 1):
        if not line.strip():
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError as exc:
            fail(f'{path} line {n}: not JSON ({exc.msg})')
        if ev.get('seq') != len(events) + 1:
            fail(f'{path} line {n}: seq {ev.get("seq")} where {len(events) + 1} was expected '
                 '(events were removed, reordered or written by hand)')
        events.append(ev)
    return events


class State:
    """Replays the event stream. Commands validate before appending; replay only checks references."""

    def __init__(self, events=()):
        self.mode = 'research'
        self.seq = 0
        self.Q, self.C, self.E, self.T = {}, {}, {}, {}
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

    def op_init(self, ev):
        self.mode = ev['mode']

    def op_q_add(self, ev):
        self.Q[ev['id']] = {'id': ev['id'], 'text': ev['text'], 'status': 'open'}

    def op_q_status(self, ev):
        self.get(ev['id'])['status'] = ev['status']

    def op_c_add(self, ev):
        self.get(ev['q'])
        for k in ev.get('uses', []):
            self.get(k)
        self.C[ev['id']] = {'id': ev['id'], 'q': ev['q'], 'text': ev['text'], 'version': 1,
                            'uses': list(ev.get('uses', [])), 'origin': ev.get('origin'),
                            'bounded': bool(ev.get('bounded')), 'accepted': [], 'dismissed': {},
                            'resolved': {}, 'weakened': {}, 'reviewed': {}}

    def op_c_edit(self, ev):
        c = self.get(ev['id'])
        c['text'] = ev['text']
        c['version'] += 1
        if 'bounded' in ev:
            c['bounded'] = ev['bounded']

    def op_c_depend(self, ev):
        self.get(ev['on'])
        self.get(ev['id'])['uses'].append(ev['on'])

    def _mark(self, ev, field, value):
        c = self.get(ev['id'])
        self.get(ev['e'])
        key = f"{ev['e']}@{c['version']}"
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
                            'verdicts': {}, 'reason': None, 'who': None}

    def op_e_link(self, ev):
        self.get(ev['c'])
        self.get(ev['id'])['claims'].append(ev['c'])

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
        e['verdicts'] = {k: {'verdict': v, 'version': self.get(k)['version']}
                         for k, v in ev.get('verdicts', {}).items()}
        e['who'] = ev.get('who')
        if ev.get('demoted'):
            e['demoted'] = ev['demoted']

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
    for key in ('memory_max_entries', 'memory_max_chars', 'memory_max_title', 'agents_max_lines'):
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
                            'flags')}
    for e in st.E.values():
        if cid not in e['claims']:
            continue
        if e['status'] in ('open', 'running'):
            view['running'].append(e['id'])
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


def check(root, st=None):
    """List of (level, message); level is 'error' or 'warn'."""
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
    problems += agents_problems(root)
    problems += memory_problems(root, st)
    view = root / VIEW
    if not view.is_file() or read(view) != render(st, root):
        problems.append(('error', f'{VIEW} is stale or edited by hand: run `qcet.py render`'))
    return problems


def brief(root):
    st = load(root)
    mode = config(root)['mode']
    names = MODES.get(mode, MODES['research'])
    views, _ = derive(st, review_rules(root))
    out = [f'qcet {__version__} — {root.name} (mode {mode})']
    for q in st.Q.values():
        out.append(f"{q['id']} [{q['status']}] {q['text']}")
        for c in (c for c in st.C.values() if c['q'] == q['id']):
            v = views[c['id']]
            flags = f"  ({'; '.join(v['flags'])})" if v['flags'] else ''
            out.append(f"  {c['id']} [{names[v['tier']]}] {c['text']}{flags}")
    live = [e for e in st.E.values() if e['status'] in ('open', 'running')]
    if live:
        out.append('Evidence in progress: ' + '; '.join(
            f"{e['id']} {e['slug']} ({e['kind']}, {e['level']}, {e_status(st, e)})" for e in live))
    claimed = [t for t in st.T.values() if t['status'] == 'claimed']
    if claimed:
        out.append('Claimed tasks: ' + '; '.join(f"{t['id']} {t['text']} ({t['who'] or '?'})" for t in claimed))
    ready = ready_tasks(st)
    if ready:
        out.append('Ready tasks: ' + '; '.join(f"{t['id']} {t['text']}" for t in ready))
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
    problems = check(root, st)
    out.append('Check: ' + ('ok' if not problems else f'{len(problems)} item(s)'))
    out += [f'  {lvl}: {msg}' for lvl, msg in problems]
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


# ---------- commands ----------

def cmd_init(root, a):
    root = Path(os.getcwd()).resolve()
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


def append(root, st, ev):
    ev = {'seq': st.seq + 1, 'ts': now(), **ev}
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
            append(root, st, {'op': 'c.accept', 'id': c['id'], 'e': e['id']})
            return f"{e['id']}'s {v['verdict']} now counts for {c['id']} v{c['version']}"
        reason = one_line(a.args[2:], 'reason')
        append(root, st, {'op': 'c.dismiss', 'id': c['id'], 'e': e['id'], 'reason': reason})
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
        ev = {'op': 'c.review', 'id': c['id'], 'e': e['id'], 'ok': a.args[2] == 'ok',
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
        append(root, st, {'op': 'c.weaken', 'id': c['id'], 'e': e['id'], 'reason': one_line(a.args[2:], 'reason')})
        return f"{e['id']} now counts only as a hint for {c['id']}"
    if a.action == 'resolve':
        if v['verdict'] != 'against' or e['level'] != 'confirm' or e['demoted']:
            fail(f"only a confirm-level verdict against needs resolving; {e['id']} is not one for {c['id']}")
        reason = one_line(a.args[2:], 'reason')
        append(root, st, {'op': 'c.resolve', 'id': c['id'], 'e': e['id'], 'reason': reason})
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
                   criteria=CRITERIA, sources=SOURCES, draft=DRAFT_MARK)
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
        return (f"{e['id']} stopped (not evidence for or against anything)" + lessons(root, st, 'fail', e=e)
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
    ev = {'op': 'e.close', 'id': e['id'], 'status': 'done', 'verdicts': verdicts}
    note = ''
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
PY=$(command -v python3 || command -v python)
exec "$PY" "{script}" check --quiet
"""


def cmd_hooks(root, a):
    if a.target != 'git':
        fail('only `hooks install git` exists in this version')
    r = git(root, 'rev-parse', '--git-path', 'hooks')
    if r.returncode != 0:
        fail('not a git repository')
    hooks = (root / r.stdout.strip()).resolve()
    hooks.mkdir(parents=True, exist_ok=True)
    hook = hooks / 'pre-commit'
    if hook.exists() and 'qcet.py' not in read(hook):
        fail(f'{hook} exists and is not ours; add `python3 qcet.py check --quiet` to it by hand')
    script = Path(__file__).resolve()
    try:
        script = script.relative_to(root)
    except ValueError:
        pass
    write(hook, HOOK.format(script=script.as_posix()))
    os.chmod(hook, 0o755)
    return f'installed {hook}'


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
    s.add_argument('action', choices=['new', 'link', 'promote', 'demote', 'start', 'log', 'close'])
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
        root = find_root()
        if a.cmd == 'brief':
            print(brief(root))
            return 0
        if a.cmd == 'check':
            problems = check(root)
            for lvl, msg in problems:
                if not (a.quiet and lvl == 'warn'):
                    print(f'{lvl}: {msg}', file=sys.stderr if lvl == 'error' else sys.stdout)
            if not a.quiet and not problems:
                print('check ok')
            return 1 if any(lvl == 'error' for lvl, _ in problems) else 0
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
