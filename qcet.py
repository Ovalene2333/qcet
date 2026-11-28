#!/usr/bin/env python3
"""qcet: keep an agent-run project honest with four record types.

  Q  question  what we want to know or achieve
  C  claim     a checkable statement; its tier is derived from evidence, never written by hand
  E  evidence  one experiment, test or review, at explore or confirm level
  T  task      a unit of work; serves E, C or Q, or nothing

Two rules hold everywhere:
  1. Tiers flow up only through evidence. Finishing tasks never raises a claim.
  2. A failed task can only stop its evidence. It never counts as evidence against.

Usage (from anywhere inside the project):
  qcet.py init [--mode research|dev]
  qcet.py brief                           what to read first in a session
  qcet.py check [--quiet]                 consistency check, exit 1 on errors (the git hook runs it)
  qcet.py render                          rewrite the generated STATE.md
  qcet.py q add "text" | q park Q1 | q open Q1
  qcet.py c add Q1 "text" [--uses C2,C3] [--from E1]
  qcet.py c edit C1 "new text"            new wording; verdicts given for the old wording stop counting
  qcet.py c accept C1 E3                  count E3's verdict, given for older wording, for the current one
  qcet.py c dismiss C1 E3 "why"           E3's verdict, given for older wording, does not apply now
  qcet.py c weaken C1 E3 "why"            count E3's confirm-level support as a hint only (never the reverse)
  qcet.py c resolve C1 E4 "why"           explain a confirm-level verdict against, so it stops contesting
  qcet.py e new slug [--claims C1,C2] [--level explore|confirm]
  qcet.py e link E1 C3 | e promote E1 | e demote E1 "why"
  qcet.py e start E1                      confirm level: Criteria filled and committed; records them
  qcet.py e log E1 "text"
  qcet.py e close E1 --status done --verdict C1=support,C2=none
  qcet.py e close E1 --status stopped --reason "why"
  qcet.py t add "text" [--serves E1,C2] [--deps T1]
  qcet.py t claim T1 [--who name] | t done T1 [--fail] [--note "..."] | t drop T1 "why" | t ready
  qcet.py hooks install git

State lives in .qcet/events.jsonl (append-only, written only by this tool); STATE.md is generated.
Python 3.8+, standard library only: copy this file into a project and run it.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

__version__ = '0.1.0'

STATE_DIR = '.qcet'
EVENTS = 'events.jsonl'
CONFIG = 'config.json'
VIEW = 'STATE.md'
EVIDENCE = 'evidence'
DRAFT_MARK = '<!-- qcet:draft'
CRITERIA = 'Criteria'
SOURCES = 'Sources'
TIERS = ('confirmed', 'contested', 'running', 'hint', 'untested')
MODES = {
    'research': dict(zip(TIERS, ('confirmed', 'contested', 'running', 'hint', 'untested'))),
    'dev': dict(zip(TIERS, ('accepted', 'disputed', 'in progress', 'indicated', 'unverified'))),
}
VERDICTS = ('support', 'against', 'none')
LEVELS = ('explore', 'confirm')
SLUG = re.compile(r'^[a-z0-9][a-z0-9_-]{1,39}$')

DESIGN_TEMPLATE = """# {id} {slug}

Level: {level}
Serves: {claims}

## Question
<!-- What should this evidence tell us? -->

## Method
<!-- How it is measured; explore level can stay a few lines and change freely. -->

## {criteria}
<!-- Confirm level: fill before `qcet.py e start {id}` and commit. Which cases (not looked at before),
     which measure, what counts as support and as against for each claim. Changing this after start
     demotes the evidence to explore level. -->
"""

RESULT_TEMPLATE = """# {id} result

{draft} - delete this line once the result is written -->

## Result
<!-- What was found, with numbers, denominators and what was NOT RUN. -->

## {sources}
<!-- Backticked paths of the files that hold the numbers, e.g. `out/run.json`. Required at confirm level. -->
"""

LOG_TEMPLATE = '# {id} log\n\n'

GITATTRIBUTES = '# qcet state files keep LF line endings on every platform\n.qcet/** text eol=lf\nSTATE.md text eol=lf\n'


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


def section(text, title):
    """Body of a `## title` section with HTML comments removed; None if the section is absent."""
    m = re.search(rf'^##[ \t]+{re.escape(title)}[ \t]*$(.*?)(?=^##[ \t]|\Z)', text, re.M | re.S)
    if not m:
        return None
    return re.sub(r'<!--.*?-->', '', m.group(1), flags=re.S).strip()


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
                            'accepted': [], 'dismissed': {}, 'resolved': {}, 'weakened': {}}

    def op_c_edit(self, ev):
        c = self.get(ev['id'])
        c['text'] = ev['text']
        c['version'] += 1

    def op_c_accept(self, ev):
        c = self.get(ev['id'])
        self.get(ev['e'])
        c['accepted'].append(f"{ev['e']}@{c['version']}")

    def op_c_dismiss(self, ev):
        c = self.get(ev['id'])
        self.get(ev['e'])
        c['dismissed'][f"{ev['e']}@{c['version']}"] = ev['reason']

    def op_c_weaken(self, ev):
        c = self.get(ev['id'])
        self.get(ev['e'])
        c['weakened'][f"{ev['e']}@{c['version']}"] = ev['reason']

    def op_c_resolve(self, ev):
        c = self.get(ev['id'])
        self.get(ev['e'])
        c['resolved'][f"{ev['e']}@{c['version']}"] = ev['reason']

    def op_e_new(self, ev):
        for k in ev['claims']:
            self.get(k)
        self.E[ev['id']] = {'id': ev['id'], 'slug': ev['slug'], 'level': ev['level'],
                            'claims': list(ev['claims']), 'status': 'open', 'criteria': None,
                            'commit': None, 'demoted': None, 'verdicts': {}, 'reason': None}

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
        if ev.get('demoted'):
            e['demoted'] = ev['demoted']

    def op_t_add(self, ev):
        for k in ev.get('serves', []) + ev.get('deps', []):
            self.get(k)
        self.T[ev['id']] = {'id': ev['id'], 'text': ev['text'], 'serves': list(ev.get('serves', [])),
                            'deps': list(ev.get('deps', [])), 'status': 'open', 'who': None, 'note': None}

    def op_t_claim(self, ev):
        t = self.get(ev['id'])
        t['status'] = 'claimed'
        t['who'] = ev.get('who')

    def op_t_done(self, ev):
        t = self.get(ev['id'])
        t['status'] = 'done' if ev.get('ok', True) else 'failed'
        t['note'] = ev.get('note')

    def op_t_drop(self, ev):
        t = self.get(ev['id'])
        t['status'] = 'dropped'
        t['note'] = ev['reason']


def load(root):
    return State(load_events(root))


def config(root):
    path = root / STATE_DIR / CONFIG
    return json.loads(read(path)) if path.is_file() else {}


def edir(root, e):
    return root / EVIDENCE / f"{e['id']}_{e['slug']}"


# ---------- derived tiers ----------

def claim_view(st, cid):
    c = st.C[cid]
    view = {'support': [], 'against': [], 'hint_for': [], 'hint_against': [], 'old': [],
            'running': [], 'flags': []}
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
        if v['verdict'] == 'support':
            view['support' if confirm and key not in c['weakened'] else 'hint_for'].append(e['id'])
        elif confirm and key not in c['resolved']:
            view['against'].append(e['id'])
        else:
            view['hint_against'].append(e['id'])
    if view['against']:
        tier = 'contested'
    elif view['support']:
        tier = 'confirmed'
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


def derive(st):
    """Claim id -> view with final tier. A claim relying on an unconfirmed claim cannot be confirmed."""
    views = {k: claim_view(st, k) for k in st.C}
    final, loops = {}, []

    def resolve(k, stack):
        if k in final:
            return final[k]
        if k in stack:
            loops.append(' -> '.join(stack[stack.index(k):] + [k]))
            return 'untested'
        tier = views[k]['tier']
        weak = [d for d in st.C[k]['uses'] if resolve(d, stack + [k]) != 'confirmed']
        if tier == 'confirmed' and weak:
            tier = 'hint'
            views[k]['flags'].append('relies on unconfirmed ' + ', '.join(weak))
        final[k] = tier
        return tier

    for k in st.C:
        resolve(k, [])
    for k, v in views.items():
        v['tier'] = final[k]
    return views, sorted(set(loops))


# ---------- generated view, check, brief ----------

def render(st, root):
    names = MODES.get(st.mode, MODES['research'])
    views, _ = derive(st)
    out = ['# State', '', '<!-- generated by qcet.py; do not edit -->', '']
    for q in st.Q.values():
        out.append(f"## {q['id']} [{q['status']}] {q['text']}")
        out.append('')
        claims = [c for c in st.C.values() if c['q'] == q['id']]
        for c in claims:
            v = views[c['id']]
            ev = []
            for label, key in (('confirm support', 'support'), ('confirm against', 'against'),
                               ('hint for', 'hint_for'), ('hint against', 'hint_against'),
                               ('running', 'running')):
                if v[key]:
                    ev.append(f"{label}: {', '.join(v[key])}")
            extra = [f"uses {', '.join(c['uses'])}"] if c['uses'] else []
            extra += [f"from {c['origin']}"] if c.get('origin') else []
            out.append(f"- **{c['id']}** [{names[v['tier']]}] {c['text']} (v{c['version']})")
            for line in ev + extra + v['flags']:
                out.append(f'  - {line}')
        if not claims:
            out.append('- no claims yet')
        out.append('')
    if st.E:
        out += ['## Evidence', '', '| id | level | status | claims | verdicts | note |', '| --- | --- | --- | --- | --- | --- |']
        for e in st.E.values():
            verdicts = ', '.join(f"{k}={v['verdict']}" for k, v in e['verdicts'].items())
            note = e['reason'] or (f"demoted: {e['demoted']}" if e['demoted'] else '')
            out.append(f"| [{e['id']}]({EVIDENCE}/{e['id']}_{e['slug']}/) {e['slug']} | {e['level']} | {e['status']} "
                       f"| {', '.join(e['claims'])} | {verdicts} | {note} |")
        out.append('')
    if st.T:
        out += ['## Tasks', '', '| id | status | serves | deps | text |', '| --- | --- | --- | --- | --- |']
        for t in st.T.values():
            status = t['status'] + (f" ({t['who']})" if t['who'] and t['status'] == 'claimed' else '')
            text = t['text'] + (f" — {t['note']}" if t['note'] else '')
            out.append(f"| {t['id']} | {status} | {', '.join(t['serves'])} | {', '.join(t['deps'])} | {text} |")
        out.append('')
    return '\n'.join(out).rstrip() + '\n'


def check(root, st=None):
    """List of (level, message); level is 'error' or 'warn'."""
    problems = []
    try:
        st = st or load(root)
    except QcetError as exc:
        return [('error', str(exc))]
    views, loops = derive(st)
    for loop in loops:
        problems.append(('error', f'claims rely on each other in a loop: {loop}'))
    for e in st.E.values():
        if not edir(root, e).is_dir():
            problems.append(('error', f"{e['id']}: folder {EVIDENCE}/{e['id']}_{e['slug']}/ is missing"))
        failed = [t['id'] for t in st.T.values() if e['id'] in t['serves'] and t['status'] == 'failed']
        if e['status'] == 'done' and failed:
            problems.append(('error', f"{e['id']} is done although tasks {failed} serving it failed"))
        if e['demoted'] and e['level'] == 'confirm':
            problems.append(('warn', f"{e['id']} counts as explore level: {e['demoted']}"))
    for k, v in views.items():
        if v['old']:
            problems.append(('warn', f"{k}: verdicts from {', '.join(v['old'])} were for older wording; "
                                     f"`c accept {k} <E>` the ones that still apply, `c dismiss` the others"))
        if v['tier'] == 'contested':
            problems.append(('warn', f"{k} is contested by {', '.join(v['against'])}: narrow the claim "
                                     f"(`c edit`) or explain (`c resolve`)"))
    view = root / VIEW
    if not view.is_file() or read(view) != render(st, root):
        problems.append(('error', f'{VIEW} is stale or edited by hand: run `qcet.py render`'))
    return problems


def brief(root):
    st = load(root)
    names = MODES.get(st.mode, MODES['research'])
    views, _ = derive(st)
    out = [f'qcet {__version__} — {root.name} (mode {st.mode})']
    for q in st.Q.values():
        out.append(f"{q['id']} [{q['status']}] {q['text']}")
        for c in (c for c in st.C.values() if c['q'] == q['id']):
            v = views[c['id']]
            flags = f"  ({'; '.join(v['flags'])})" if v['flags'] else ''
            out.append(f"  {c['id']} [{names[v['tier']]}] {c['text']}{flags}")
    live = [e for e in st.E.values() if e['status'] in ('open', 'running')]
    if live:
        out.append('Evidence in progress: ' + '; '.join(
            f"{e['id']} {e['slug']} ({e['level']}, {e['status']})" for e in live))
    claimed = [t for t in st.T.values() if t['status'] == 'claimed']
    if claimed:
        out.append('Claimed tasks: ' + '; '.join(f"{t['id']} {t['text']} ({t['who'] or '?'})" for t in claimed))
    ready = ready_tasks(st)
    if ready:
        out.append('Ready tasks: ' + '; '.join(f"{t['id']} {t['text']}" for t in ready))
    problems = check(root, st)
    out.append('Check: ' + ('ok' if not problems else f'{len(problems)} item(s)'))
    out += [f'  {lvl}: {msg}' for lvl, msg in problems]
    return '\n'.join(out)


def ready_tasks(st):
    return [t for t in st.T.values() if t['status'] == 'open'
            and all(st.T[d]['status'] == 'done' for d in t['deps'])]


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
    (root / STATE_DIR).mkdir(exist_ok=True)
    (root / EVIDENCE).mkdir(exist_ok=True)
    write(root / STATE_DIR / CONFIG, json.dumps({'mode': a.mode}, indent=2) + '\n')
    write(root / STATE_DIR / EVENTS, '')
    attrs = root / '.gitattributes'
    have = read(attrs) if attrs.is_file() else ''
    if GITATTRIBUTES.splitlines()[0] not in have:
        write(attrs, have + ('' if not have or have.endswith('\n') else '\n') + GITATTRIBUTES)
    st = State()
    append(root, st, {'op': 'init', 'mode': a.mode, 'version': __version__})
    return f'initialised {root} (mode {a.mode}); next: put AGENTS.md in place and `qcet.py q add`'


def append(root, st, ev):
    ev = {'seq': st.seq + 1, 'ts': now(), **ev}
    st.apply(ev)
    with open(root / STATE_DIR / EVENTS, 'a', encoding='utf-8', newline='\n') as fh:
        fh.write(json.dumps(ev, ensure_ascii=False) + '\n')
    write(root / VIEW, render(st, root))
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
        ev = {'op': 'c.add', 'id': st.next_id('C'), 'q': q['id'], 'text': one_line(a.args[1:], 'claim'), 'uses': uses}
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
        append(root, st, {'op': 'c.edit', 'id': c['id'], 'text': text})
        counted = before['support'] + before['against'] + before['hint_for'] + before['hint_against']
        return (f"{c['id']} is now v{c['version']}" + (f"; verdicts from {', '.join(counted)} were for the old wording "
                f"and stop counting until `c accept`" if counted else ''))
    e = st.get(need(a.args[1:], 'E id'))
    v = e['verdicts'].get(c['id'])
    if e['status'] != 'done' or not v or v['verdict'] == 'none':
        fail(f"{e['id']} gave no verdict on {c['id']}")
    key = f"{e['id']}@{c['version']}"
    if a.action in ('accept', 'dismiss'):
        if v['version'] == c['version'] or key in c['accepted']:
            fail(f"{e['id']} already counts for the current wording of {c['id']}")
        if key in c['dismissed']:
            fail(f"{e['id']} was already dismissed for {c['id']} v{c['version']}")
        if a.action == 'accept':
            append(root, st, {'op': 'c.accept', 'id': c['id'], 'e': e['id']})
            return f"{e['id']}'s {v['verdict']} now counts for {c['id']} v{c['version']}"
        reason = one_line(a.args[2:], 'reason')
        append(root, st, {'op': 'c.dismiss', 'id': c['id'], 'e': e['id'], 'reason': reason})
        return f"{e['id']} does not count for {c['id']} v{c['version']}: {reason}"
    if v['version'] != c['version'] and key not in c['accepted']:
        fail(f"{e['id']} was for older wording of {c['id']} and does not count now")
    if a.action == 'weaken':
        if v['verdict'] != 'support' or e['level'] != 'confirm' or e['demoted'] or key in c['weakened']:
            fail(f"only a confirm-level support that still counts can be weakened; {e['id']} is not one for {c['id']} "
                 "(a verdict against can only be explained with `c resolve`)")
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
        if a.level == 'confirm' and not claims:
            fail('confirm-level evidence must serve at least one claim (--claims C1)')
        key = st.next_id('E')
        e = {'id': key, 'slug': slug}
        path = edir(root, e)
        if path.exists():
            fail(f'{path} already exists')
        path.mkdir(parents=True)
        fmt = dict(id=key, slug=slug, level=a.level, claims=', '.join(claims) or '(none yet)',
                   criteria=CRITERIA, sources=SOURCES, draft=DRAFT_MARK)
        write(path / 'design.md', DESIGN_TEMPLATE.format(**fmt))
        write(path / 'result.md', RESULT_TEMPLATE.format(**fmt))
        write(path / 'log.md', LOG_TEMPLATE.format(**fmt))
        append(root, st, {'op': 'e.new', 'id': key, 'slug': slug, 'level': a.level, 'claims': claims})
        return f'{key} -> {path.relative_to(root).as_posix()}/'
    e = st.get(need(a.args, 'E id'))
    path = edir(root, e)
    if a.action == 'log':
        text = one_line(a.args[1:], 'log line')
        with open(path / 'log.md', 'a', encoding='utf-8', newline='\n') as fh:
            fh.write(f'- {now()} {text}\n')
        return f"logged to {e['id']}"
    if a.action == 'close':
        return close_evidence(root, st, e, a)
    if e['status'] not in ('open', 'running'):
        fail(f"{e['id']} is already {e['status']}")
    if a.action == 'link':
        c = st.get(need(a.args[1:], 'C id'))
        if c['id'] in e['claims']:
            fail(f"{e['id']} already serves {c['id']}")
        if e['level'] == 'confirm' and e['status'] == 'running':
            fail('a started confirm-level evidence cannot take new claims: its criteria did not cover them')
        append(root, st, {'op': 'e.link', 'id': e['id'], 'c': c['id']})
        return f"{e['id']} serves {', '.join(e['claims'])}"
    if a.action == 'promote':
        if e['level'] == 'confirm':
            fail(f"{e['id']} is already confirm level")
        if e['status'] != 'open' or not e['claims']:
            fail('promote only before start, and only evidence that serves a claim')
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
            criteria = section(read(path / 'design.md'), CRITERIA)
            if not criteria:
                fail(f"fill ## {CRITERIA} in {path.relative_to(root).as_posix()}/design.md before starting")
            ev['commit'] = committed_clean(root, path / 'design.md')
            ev['criteria'] = criteria
        append(root, st, ev)
        return f"{e['id']} running" + (f" with criteria fixed at {ev['commit'][:10]}" if 'commit' in ev else '')
    fail(f'unknown action e {a.action}')


def close_evidence(root, st, e, a):
    if e['status'] not in ('open', 'running'):
        fail(f"{e['id']} is already {e['status']}")
    path = edir(root, e)
    if a.status == 'stopped':
        if a.verdict:
            fail('stopped evidence measured nothing, so it gives no verdicts')
        if not a.reason:
            fail('--status stopped needs --reason')
        append(root, st, {'op': 'e.close', 'id': e['id'], 'status': 'stopped', 'reason': a.reason})
        return f"{e['id']} stopped (not evidence for or against anything)"
    if a.status != 'done':
        fail('--status done or --status stopped')
    if e['level'] == 'confirm' and e['status'] != 'running':
        fail(f"{e['id']} is confirm level but never started: fill ## {CRITERIA}, commit, then `e start {e['id']}`")
    tasks = [t for t in st.T.values() if e['id'] in t['serves']]
    failed = [t['id'] for t in tasks if t['status'] == 'failed']
    if failed:
        fail(f"tasks {', '.join(failed)} serving {e['id']} failed. A failed task is not a result: close with "
             f"--status stopped, or redo the work in a new task and `t drop` the failed one")
    unfinished = [t['id'] for t in tasks if t['status'] in ('open', 'claimed')]
    if unfinished:
        fail(f"tasks {', '.join(unfinished)} serving {e['id']} are not finished")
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
        paths = re.findall(r'`([^`]+)`', section(text, SOURCES) or '')
        if not paths:
            fail(f'confirm-level result needs a ## {SOURCES} section listing the files that hold the numbers, in backticks')
        lost = [p for p in paths if not ((root / p).exists() or (path / p).exists())]
        if lost:
            fail(f"sources not found: {', '.join(lost)}")
        if not e['demoted'] and section(read(path / 'design.md'), CRITERIA) != e['criteria']:
            ev['demoted'] = 'criteria changed after start'
            note = f' — CRITERIA CHANGED AFTER START, so {e["id"]} counts as explore level'
    append(root, st, ev)
    return f"{e['id']} done: {', '.join(f'{k}={v}' for k, v in verdicts.items()) or 'no claims'}{note}"


def cmd_t(root, st, a):
    if a.action == 'ready':
        return '\n'.join(f"{t['id']} {t['text']}" for t in ready_tasks(st)) or 'no ready tasks'
    if a.action == 'add':
        serves, deps = split_ids(a.serves), split_ids(a.deps)
        for k in serves + deps:
            st.get(k)
        if any(not d.startswith('T') for d in deps):
            fail('--deps takes task ids')
        key = st.next_id('T')
        append(root, st, {'op': 't.add', 'id': key, 'text': one_line(a.args, 'task'), 'serves': serves, 'deps': deps})
        return key
    t = st.get(need(a.args, 'T id'))
    if a.action == 'claim':
        if t['status'] != 'open':
            fail(f"{t['id']} is {t['status']}")
        blocked = [d for d in t['deps'] if st.T[d]['status'] != 'done']
        if blocked:
            fail(f"{t['id']} waits for {', '.join(blocked)}")
        append(root, st, {'op': 't.claim', 'id': t['id'], 'who': a.who})
        return f"{t['id']} claimed"
    if a.action == 'done':
        if t['status'] not in ('open', 'claimed'):
            fail(f"{t['id']} is {t['status']}")
        append(root, st, {'op': 't.done', 'id': t['id'], 'ok': not a.fail, 'note': a.note})
        return f"{t['id']} {'failed' if a.fail else 'done'}"
    if a.action == 'drop':
        if t['status'] in ('done', 'dropped'):
            fail(f"{t['id']} is {t['status']}")
        append(root, st, {'op': 't.drop', 'id': t['id'], 'reason': one_line(a.args[1:], 'reason')})
        return f"{t['id']} dropped"
    fail(f'unknown action t {a.action}')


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
        fail(f'missing {what}')
    return args[0]


def parser():
    p = argparse.ArgumentParser(prog='qcet.py', description=__doc__.split('\n')[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--version', action='version', version=__version__)
    sub = p.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('init')
    s.add_argument('--mode', choices=sorted(MODES), default='research')
    sub.add_parser('brief')
    s = sub.add_parser('check')
    s.add_argument('--quiet', action='store_true')
    sub.add_parser('render')
    s = sub.add_parser('q')
    s.add_argument('action', choices=['add', 'park', 'open'])
    s.add_argument('args', nargs='*')
    s = sub.add_parser('c')
    s.add_argument('action', choices=['add', 'edit', 'accept', 'dismiss', 'weaken', 'resolve'])
    s.add_argument('args', nargs='*')
    s.add_argument('--uses')
    s.add_argument('--from', dest='origin')
    s = sub.add_parser('e')
    s.add_argument('action', choices=['new', 'link', 'promote', 'demote', 'start', 'log', 'close'])
    s.add_argument('args', nargs='*')
    s.add_argument('--claims')
    s.add_argument('--level', choices=LEVELS, default='explore')
    s.add_argument('--status')
    s.add_argument('--verdict')
    s.add_argument('--reason')
    s = sub.add_parser('t')
    s.add_argument('action', choices=['add', 'claim', 'done', 'drop', 'ready'])
    s.add_argument('args', nargs='*')
    s.add_argument('--serves')
    s.add_argument('--deps')
    s.add_argument('--who')
    s.add_argument('--fail', action='store_true')
    s.add_argument('--note')
    s = sub.add_parser('hooks')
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
        if a.cmd == 'render':
            st = load(root)
            write(root / VIEW, render(st, root))
            print(f'wrote {VIEW}')
            return 0
        if a.cmd == 'hooks':
            print(cmd_hooks(root, a))
            return 0
        st = load(root)
        print({'q': cmd_q, 'c': cmd_c, 'e': cmd_e, 't': cmd_t}[a.cmd](root, st, a))
        return 0
    except QcetError as exc:
        print(f'qcet: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
