import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import qcet  # noqa: E402

GIT = ['git', '-c', 'user.name=t', '-c', 'user.email=t@example.com', '-c', 'commit.gpgsign=false']


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.old = os.getcwd()
        os.chdir(self.root)
        self.ok('init')

    def tearDown(self):
        os.chdir(self.old)
        self.tmp.cleanup()

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = qcet.main(list(args))
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def ok(self, *args):
        code, out, err = self.run_cli(*args)
        self.assertEqual(code, 0, f'{args} failed: {err}{out}')
        return out.strip()

    def refused(self, *args, contains=''):
        code, out, err = self.run_cli(*args)
        self.assertNotEqual(code, 0, f'{args} should have been refused: {out}')
        self.assertIn(contains, err)
        return err

    def tier(self, cid):
        views, _ = qcet.derive(qcet.load(self.root), qcet.review_rules(self.root))
        return views[cid]['tier']

    def set_config(self, **kw):
        cfg = self.root / '.qcet' / 'config.json'
        data = json.loads(cfg.read_text(encoding='utf-8'))
        data.update(kw)
        cfg.write_text(json.dumps(data), encoding='utf-8')
        self.ok('render')

    def edir(self, eid):
        return next((self.root / 'evidence').glob(f'{eid}_*'))

    def write_result(self, eid, sources=('out.json',)):
        for s in sources:
            (self.root / s).write_text('{}', encoding='utf-8')
        body = '# result\n\n## Result\nfound it\n\n## Sources\n' + ''.join(f'- `{s}`\n' for s in sources)
        (self.edir(eid) / 'result.md').write_text(body, encoding='utf-8')

    def git(self, *args):
        r = subprocess.run(GIT + list(args), cwd=self.root, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return r

    def git_init(self):
        self.git('init', '-q')
        self.commit()

    def commit(self):
        self.git('add', '-A')
        self.git('commit', '-q', '--allow-empty', '-m', 'm')

    def set_criteria(self, eid, text='cases 101..200, support iff all pass'):
        design = self.edir(eid) / 'design.md'
        body = design.read_text(encoding='utf-8')
        head, _, _ = body.partition('## Criteria')
        design.write_text(head + '## Criteria\n' + text + '\n', encoding='utf-8')

    def confirm(self, claims, verdict):
        eid = self.ok('e', 'new', 'conf', '--level', 'confirm', '--claims', claims).split()[0]
        self.set_criteria(eid)
        self.commit()
        self.ok('e', 'start', eid)
        self.write_result(eid)
        self.ok('e', 'close', eid, '--status', 'done', '--verdict', verdict)
        return eid

    def explore(self, claims, verdict):
        eid = self.ok('e', 'new', 'expl', '--claims', claims).split()[0]
        self.write_result(eid)
        self.ok('e', 'close', eid, '--status', 'done', '--verdict', verdict)
        return eid


class TestBasics(Base):
    def test_init_question_and_view(self):
        self.assertEqual(self.ok('q', 'add', 'Which n divide 2^n+1?'), 'Q1')
        self.assertTrue((self.root / 'STATE.md').is_file())
        self.assertEqual(self.ok('check'), 'check ok')
        self.assertIn('Q1 [open]', self.ok('brief'))

    def test_claim_without_evidence_is_untested(self):
        self.ok('q', 'add', 'q')
        self.ok('c', 'add', 'Q1', 'claim')
        self.assertEqual(self.tier('C1'), 'untested')

    def test_open_evidence_makes_claim_running(self):
        self.ok('q', 'add', 'q')
        self.ok('c', 'add', 'Q1', 'claim')
        self.ok('e', 'new', 'probe', '--claims', 'C1')
        self.assertEqual(self.tier('C1'), 'running')


class TestTiers(Base):
    def setUp(self):
        super().setUp()
        self.git_init()
        self.ok('q', 'add', 'q')
        self.ok('c', 'add', 'Q1', 'claim')

    def test_explore_support_is_only_a_hint(self):
        self.explore('C1', 'C1=support')
        self.assertEqual(self.tier('C1'), 'hint')

    def test_confirm_support_confirms(self):
        self.confirm('C1', 'C1=support')
        self.assertEqual(self.tier('C1'), 'confirmed')

    def test_confirm_against_contests_until_resolved(self):
        self.confirm('C1', 'C1=support')
        e2 = self.confirm('C1', 'C1=against')
        self.assertEqual(self.tier('C1'), 'contested')
        self.ok('c', 'resolve', 'C1', e2, 'different population')
        self.assertEqual(self.tier('C1'), 'confirmed')

    def test_resolve_only_for_confirm_against(self):
        e1 = self.explore('C1', 'C1=against')
        self.refused('c', 'resolve', 'C1', e1, 'x', contains='only a confirm-level verdict against')

    def test_edit_moves_verdicts_to_old_wording_until_accepted(self):
        e1 = self.confirm('C1', 'C1=support')
        out = self.ok('c', 'edit', 'C1', 'narrower claim')
        self.assertIn('old wording', out)
        self.assertEqual(self.tier('C1'), 'untested')
        self.assertTrue(any('older wording' in m for _, m in qcet.check(self.root)))
        self.ok('c', 'accept', 'C1', e1)
        self.assertEqual(self.tier('C1'), 'confirmed')

    def test_dismiss_old_verdict_clears_warning(self):
        e1 = self.confirm('C1', 'C1=against')
        self.ok('c', 'edit', 'C1', 'narrowed so the counterexample no longer applies')
        self.ok('c', 'dismiss', 'C1', e1, 'it refuted the dropped half')
        self.assertEqual(self.tier('C1'), 'untested')
        self.assertFalse(any('older wording' in m for _, m in qcet.check(self.root)))
        self.refused('c', 'dismiss', 'C1', e1, 'again', contains='already dismissed')
        self.refused('c', 'accept', 'C1', e1, contains='already dismissed')

    def test_weaken_only_lowers(self):
        e1 = self.confirm('C1', 'C1=support')
        self.ok('c', 'weaken', 'C1', e1, 'criteria turned out to cover one new case')
        self.assertEqual(self.tier('C1'), 'hint')
        self.refused('c', 'weaken', 'C1', e1, 'again', contains='confirm-level support that still counts')
        e2 = self.confirm('C1', 'C1=against')
        self.refused('c', 'weaken', 'C1', e2, 'hide it', contains='only be explained with `c resolve`')
        self.assertEqual(self.tier('C1'), 'contested')

    def test_dependency_caps_tier(self):
        self.ok('c', 'add', 'Q1', 'builds on C1', '--uses', 'C1')
        self.confirm('C2', 'C2=support')
        self.assertEqual(self.tier('C2'), 'hint')
        views, _ = qcet.derive(qcet.load(self.root))
        self.assertIn('relies on unconfirmed C1', views['C2']['flags'])
        self.confirm('C1', 'C1=support')
        self.assertEqual(self.tier('C2'), 'confirmed')

    def test_origin_is_not_evidence(self):
        e1 = self.ok('e', 'new', 'survey').split()[0]
        self.write_result(e1)
        self.ok('e', 'close', e1, '--status', 'done')
        self.assertIn('does not count', self.ok('c', 'add', 'Q1', 'pattern seen in survey', '--from', e1))
        self.assertEqual(self.tier('C2'), 'untested')


LEAN_CRITERIA = ('`lake env lean Proofs/Pow3.lean` exits 0 and `#print axioms pow3_dvd` lists only propext, '
                 'Classical.choice and Quot.sound')


class TestProof(Base):
    """A proof is checked like a test: the criteria name the command, the agent runs it, the output is a source."""
    def setUp(self):
        super().setUp()
        self.git_init()
        self.ok('q', 'add', 'q')
        self.ok('c', 'add', 'Q1', 'every power of 3 divides 2^(that power) + 1')

    def prove(self, verdict='C1=support', level='confirm', who=None):
        eid = self.ok('e', 'new', 'lean', '--kind', 'proof', '--level', level, '--claims', 'C1').split()[0]
        if level == 'confirm':
            self.set_criteria(eid, LEAN_CRITERIA)
            self.commit()
            self.ok('e', 'start', eid)
        self.write_result(eid, sources=('lean-output.txt',))
        return eid, self.ok('e', 'close', eid, '--status', 'done', '--verdict', verdict,
                            *(['--who', who] if who else []))

    def test_confirm_level_proof_confirms(self):
        self.prove()
        self.assertEqual(self.tier('C1'), 'confirmed')
        self.assertEqual(qcet.check(self.root), [])

    def test_a_proof_sketch_is_explore_level(self):
        self.prove(level='explore')
        self.assertEqual(self.tier('C1'), 'hint')

    def test_a_proof_of_the_negation_contests(self):
        self.prove('C1=against')
        self.assertEqual(self.tier('C1'), 'contested')

    def test_dependencies_cap_a_proof_like_any_claim(self):
        self.ok('c', 'add', 'Q1', 'helper, not yet confirmed')
        self.ok('c', 'depend', 'C1', 'C2')
        self.prove()
        self.assertEqual(self.tier('C1'), 'hint')

    def test_depend_refuses_loops(self):
        self.ok('c', 'add', 'Q1', 'other')
        self.ok('c', 'depend', 'C1', 'C2')
        self.refused('c', 'depend', 'C2', 'C1', contains='loop')
        self.refused('c', 'depend', 'C1', 'C1', contains='itself')


class TestReview(Base):
    """`review` in the config: which evidence kinds need someone to accept their support before it counts."""
    def setUp(self):
        super().setUp()
        self.git_init()
        self.ok('q', 'add', 'q')
        self.ok('c', 'add', 'Q1', 'claim')

    def as_human(self, *args):
        with mock.patch.dict(os.environ, {'QCET_HUMAN': '1'}):
            return self.ok(*args)

    def test_no_review_by_default(self):
        eid = self.confirm('C1', 'C1=support')
        self.assertEqual(self.tier('C1'), 'confirmed')
        self.refused('c', 'review', 'C1', eid, 'ok', 'fine', contains='needs no review')

    def test_human_review(self):
        self.set_config(review={'experiment': 'human'})
        eid = self.confirm('C1', 'C1=support')
        self.assertEqual(self.tier('C1'), 'unreviewed')
        self.assertIn('[confirmed, awaiting review]', self.ok('brief'))
        self.assertTrue(any('counts once a human reviews it' in m for _, m in qcet.check(self.root)))
        with mock.patch.object(qcet, 'human_at_terminal', return_value=None):
            self.refused('c', 'review', 'C1', eid, 'ok', 'x', contains='review.experiment is human')
        self.as_human('c', 'review', 'C1', eid, 'ok', 'criteria and sources checked')
        self.assertEqual(self.tier('C1'), 'confirmed')
        self.assertEqual(qcet.check(self.root), [])
        with mock.patch.dict(os.environ, {'QCET_HUMAN': '1'}):
            self.refused('c', 'review', 'C1', eid, 'ok', 'again', contains='already reviewed')

    def test_review_by_another_agent(self):
        self.set_config(review={'proof': 'other'})
        eid = self.ok('e', 'new', 'lean', '--kind', 'proof', '--level', 'confirm', '--claims', 'C1').split()[0]
        self.set_criteria(eid, LEAN_CRITERIA)
        self.commit()
        self.ok('e', 'start', eid)
        self.write_result(eid)
        self.refused('e', 'close', eid, '--status', 'done', '--verdict', 'C1=support', contains='close with --who')
        self.assertIn('counts once another agent', self.ok('e', 'close', eid, '--status', 'done',
                                                           '--verdict', 'C1=support', '--who', 'agent-a'))
        self.assertEqual(self.tier('C1'), 'unreviewed')
        self.refused('c', 'review', 'C1', eid, 'ok', 'x', contains='give --who')
        self.refused('c', 'review', 'C1', eid, 'ok', 'x', '--who', 'agent-a', contains='someone else')
        self.ok('c', 'review', 'C1', eid, 'ok', 'reran lake, same output', '--who', 'agent-b')
        self.assertEqual(self.tier('C1'), 'confirmed')
        self.ok('c', 'add', 'Q1', 'another')
        self.confirm('C2', 'C2=support')
        self.assertEqual(self.tier('C2'), 'confirmed')       # experiments need no review in this project

    def test_rejected_review_does_not_count(self):
        self.set_config(review={'experiment': 'human'})
        eid = self.confirm('C1', 'C1=support')
        self.as_human('c', 'review', 'C1', eid, 'reject', 'the sources do not show the held-out split')
        self.assertEqual(self.tier('C1'), 'untested')
        views, _ = qcet.derive(qcet.load(self.root), qcet.review_rules(self.root))
        self.assertIn('review rejected', ' '.join(views['C1']['flags']))

    def test_evidence_against_needs_no_review(self):
        self.set_config(review={'experiment': 'human'})
        eid = self.confirm('C1', 'C1=against')
        self.assertEqual(self.tier('C1'), 'contested')       # lowering never waits for anyone
        with mock.patch.dict(os.environ, {'QCET_HUMAN': '1'}):
            self.refused('c', 'review', 'C1', eid, 'ok', 'x', contains='only confirm-level support')

    def test_bad_review_config_is_an_error(self):
        cfg = self.root / '.qcet' / 'config.json'
        data = json.loads(cfg.read_text(encoding='utf-8'))
        data['review'] = {'proof': 'lean', 'poem': 'human'}
        cfg.write_text(json.dumps(data), encoding='utf-8')
        errors = [m for lvl, m in qcet.check(self.root) if lvl == 'error']
        self.assertTrue(any("review.proof is 'lean'" in m for m in errors), errors)
        self.assertTrue(any('review.poem: no such evidence kind' in m for m in errors), errors)

    def test_malformed_config_is_reported_by_check(self):
        cfg = self.root / '.qcet' / 'config.json'
        cfg.write_text('{', encoding='utf-8')
        problems = qcet.check(self.root)
        self.assertTrue(any('cannot read valid JSON' in message for _, message in problems), problems)

    def test_invalid_config_is_reported_by_check(self):
        cfg = self.root / '.qcet' / 'config.json'
        data = json.loads(cfg.read_text(encoding='utf-8'))
        data['review'] = {'proof': 'invalid'}
        cfg.write_text(json.dumps(data), encoding='utf-8')
        problems = qcet.check(self.root)
        self.assertTrue(any('review.proof is' in message for _, message in problems), problems)

    def test_invalid_config_refuses_mutation_before_appending(self):
        cfg = self.root / '.qcet' / 'config.json'
        data = json.loads(cfg.read_text(encoding='utf-8'))
        data['mode'] = []
        cfg.write_text(json.dumps(data), encoding='utf-8')
        before = len(qcet.load(self.root).Q)
        code, _, err = self.run_cli('q', 'add', 'q')
        self.assertEqual(code, 2)
        self.assertIn('mode is', err)
        self.assertEqual(len(qcet.load(self.root).Q), before)

    def test_atomic_view_write_preserves_existing_file_on_error(self):
        path = self.root / 'STATE.md'
        path.write_text('old', encoding='utf-8')
        with mock.patch.object(qcet.os, 'replace', side_effect=OSError('disk error')):
            with self.assertRaises(OSError):
                qcet.write_atomic(path, 'new')
        self.assertEqual(path.read_text(encoding='utf-8'), 'old')
        self.assertEqual(list(self.root.glob('STATE.md.*.tmp')), [])

    def test_reviews_written_by_0_3_still_count(self):
        events = [{'op': 'init', 'mode': 'research'}, {'op': 'q.add', 'id': 'Q1', 'text': 'q'},
                  {'op': 'c.add', 'id': 'C1', 'q': 'Q1', 'text': 'c'},
                  {'op': 'e.new', 'id': 'E1', 'slug': 'lean', 'level': 'confirm', 'kind': 'proof', 'claims': ['C1']},
                  {'op': 'e.start', 'id': 'E1', 'criteria': 'theorem t : True', 'commit': 'abc'},
                  {'op': 'e.close', 'id': 'E1', 'status': 'done', 'verdicts': {'C1': 'support'},
                   'proof': {'file': 'P.lean', 'theorem': 't', 'axioms': []}},
                  {'op': 'c.review', 'id': 'C1', 'e': 'E1', 'match': True, 'notes': 'ok', 'via': 'tty'}]
        st = qcet.State({**ev, 'seq': n} for n, ev in enumerate(events, 1))
        views, _ = qcet.derive(st, {'proof': 'human'})
        self.assertEqual(views['C1']['tier'], 'confirmed')


class TestComputation(Base):
    def setUp(self):
        super().setUp()
        self.git_init()
        self.ok('q', 'add', 'q')
        self.ok('c', 'add', 'Q1', 'every solution n > 1 is divisible by 3')

    def computation(self, verdict='C1=support'):
        eid = self.ok('e', 'new', 'comp', '--kind', 'computation', '--level', 'confirm', '--claims', 'C1').split()[0]
        self.set_criteria(eid)
        self.commit()
        self.ok('e', 'start', eid)
        self.write_result(eid)
        self.ok('e', 'close', eid, '--status', 'done', '--verdict', verdict)
        return eid

    def test_unbounded_claim_gets_only_a_hint(self):
        self.computation()
        self.assertEqual(self.tier('C1'), 'hint')
        views, _ = qcet.derive(qcet.load(self.root))
        self.assertTrue(any('cannot confirm an unbounded claim' in f for f in views['C1']['flags']))

    def test_bounded_claim_is_confirmed(self):
        eid = self.computation()
        self.ok('c', 'edit', 'C1', 'every solution 1 < n <= 10^6 is divisible by 3', '--bounded')
        self.ok('c', 'accept', 'C1', eid)
        self.assertEqual(self.tier('C1'), 'confirmed')

    def test_counterexample_contests_even_unbounded(self):
        self.computation('C1=against')
        self.assertEqual(self.tier('C1'), 'contested')   # one counterexample refutes a universal claim


class TestConfirmRules(Base):
    def setUp(self):
        super().setUp()
        self.git_init()
        self.ok('q', 'add', 'q')
        self.ok('c', 'add', 'Q1', 'claim')
        self.eid = self.ok('e', 'new', 'conf', '--level', 'confirm', '--claims', 'C1').split()[0]

    def test_start_needs_filled_and_committed_criteria(self):
        self.refused('e', 'start', self.eid, contains='fill ## Criteria')
        self.set_criteria(self.eid)
        self.refused('e', 'start', self.eid, contains='not committed')
        self.commit()
        self.assertIn('criteria fixed at', self.ok('e', 'start', self.eid))

    def test_close_needs_start(self):
        self.write_result(self.eid)
        self.refused('e', 'close', self.eid, '--status', 'done', '--verdict', 'C1=support', contains='never started')

    def test_close_needs_sources_that_exist(self):
        self.set_criteria(self.eid)
        self.commit()
        self.ok('e', 'start', self.eid)
        (self.edir(self.eid) / 'result.md').write_text('## Result\nx\n', encoding='utf-8')
        self.refused('e', 'close', self.eid, '--status', 'done', '--verdict', 'C1=support', contains='## Sources')
        (self.edir(self.eid) / 'result.md').write_text('## Result\nx\n\n## Sources\n- `nope.json`\n', encoding='utf-8')
        self.refused('e', 'close', self.eid, '--status', 'done', '--verdict', 'C1=support', contains='not found')

    def test_changed_criteria_demote(self):
        self.set_criteria(self.eid)
        self.commit()
        self.ok('e', 'start', self.eid)
        self.set_criteria(self.eid, 'a different, easier criterion')
        self.write_result(self.eid)
        out = self.ok('e', 'close', self.eid, '--status', 'done', '--verdict', 'C1=support')
        self.assertIn('CRITERIA CHANGED', out)
        self.assertEqual(self.tier('C1'), 'hint')
        self.assertTrue(any('counts as explore level' in m for _, m in qcet.check(self.root)))

    def test_started_confirm_takes_no_new_claims(self):
        self.ok('c', 'add', 'Q1', 'another')
        self.set_criteria(self.eid)
        self.commit()
        self.ok('e', 'start', self.eid)
        self.refused('e', 'link', self.eid, 'C2', contains='cannot take new claims')

    def test_explicit_demote(self):
        self.ok('e', 'demote', self.eid, 'peeked at the held-out cases')
        self.refused('e', 'demote', self.eid, 'again', contains='already counts as explore')


class TestCloseRules(Base):
    def setUp(self):
        super().setUp()
        self.ok('q', 'add', 'q')
        self.ok('c', 'add', 'Q1', 'claim')
        self.eid = self.ok('e', 'new', 'probe', '--claims', 'C1').split()[0]

    def test_template_result_refused(self):
        self.refused('e', 'close', self.eid, '--status', 'done', '--verdict', 'C1=support', contains='still the template')

    def test_every_served_claim_needs_a_verdict(self):
        self.write_result(self.eid)
        self.refused('e', 'close', self.eid, '--status', 'done', contains='missing: C1')
        self.refused('e', 'close', self.eid, '--status', 'done', '--verdict', 'C1=maybe', contains='use C1=support')

    def test_failed_task_suspends_its_evidence_until_redone(self):
        self.ok('t', 'add', 'run it', '--serves', self.eid)
        self.ok('t', 'claim', 'T1', '--who', 'gpu-0')
        self.assertIn(f'{self.eid} suspended', self.ok('t', 'done', 'T1', '--fail', '--note', 'OOM'))
        self.assertIn('suspended (T1 failed)', self.ok('brief'))
        self.assertIn('suspended (T1 failed)', (self.root / 'STATE.md').read_text(encoding='utf-8'))
        self.assertTrue(any('is suspended' in m for _, m in qcet.check(self.root)))
        self.assertEqual(self.tier('C1'), 'running')
        self.assertIn(f'{self.eid} resumed', self.ok('t', 'open', 'T1'))
        self.ok('t', 'claim', 'T1', '--who', 'gpu-1')
        self.ok('t', 'done', 'T1')
        self.write_result(self.eid)
        self.ok('e', 'close', self.eid, '--status', 'done', '--verdict', 'C1=support')
        self.assertEqual(qcet.check(self.root), [])
        self.refused('t', 'open', 'T1', contains='only a parked or a failed task')

    def test_failed_task_cannot_become_a_result(self):
        self.ok('t', 'add', 'run it', '--serves', self.eid)
        self.ok('t', 'done', 'T1', '--fail', '--note', 'OOM')
        self.write_result(self.eid)
        self.refused('e', 'close', self.eid, '--status', 'done', '--verdict', 'C1=against', contains='not a result')
        self.refused('e', 'close', self.eid, '--status', 'stopped', '--verdict', 'C1=against', contains='no verdicts')
        self.refused('e', 'close', self.eid, '--status', 'stopped', contains='needs --reason')
        self.ok('e', 'close', self.eid, '--status', 'stopped', '--reason', 'OOM')
        self.assertEqual(self.tier('C1'), 'untested')

    def test_redo_after_failure(self):
        self.ok('t', 'add', 'run it', '--serves', self.eid)
        self.ok('t', 'done', 'T1', '--fail')
        self.ok('t', 'add', 'run it again', '--serves', self.eid)
        self.ok('t', 'done', 'T2')
        self.ok('t', 'drop', 'T1', 'redone as T2')
        self.write_result(self.eid)
        self.ok('e', 'close', self.eid, '--status', 'done', '--verdict', 'C1=support')

    def test_unfinished_task_blocks(self):
        self.ok('t', 'add', 'run it', '--serves', self.eid)
        self.write_result(self.eid)
        self.refused('e', 'close', self.eid, '--status', 'done', '--verdict', 'C1=support', contains='`t done T1`')

    def test_log_file_appears_on_first_log(self):
        log = self.edir(self.eid) / 'log.md'
        self.assertFalse(log.exists())
        self.ok('e', 'log', self.eid, 'tried the small case')
        self.assertIn('tried the small case', log.read_text(encoding='utf-8'))


class TestHelp(Base):
    def test_command_help_shows_the_usage_lines(self):
        code, out, _ = self.run_cli('e', '--help')
        self.assertEqual(code, 0)
        self.assertIn('qcet.py e close E1 --status stopped --reason', out)
        self.assertNotIn('qcet.py t add', out)

    def test_refusal_names_the_next_step(self):
        self.ok('t', 'add', 'chore')
        self.ok('t', 'done', 'T1', '--fail')
        self.refused('t', 'claim', 'T1', contains='`t open T1`')


class TestTasks(Base):
    def test_deps_and_ready(self):
        self.ok('t', 'add', 'first')
        self.ok('t', 'add', 'second', '--deps', 'T1')
        self.assertEqual(self.ok('t', 'ready'), 'T1 first')
        self.refused('t', 'claim', 'T2', contains='waits for T1')
        self.ok('t', 'claim', 'T1', '--who', 'agent-a')
        self.ok('t', 'done', 'T1')
        self.assertEqual(self.ok('t', 'ready'), 'T2 second')

    def test_bad_ids(self):
        self.refused('t', 'add', 'x', '--serves', 'E9', contains='no E9')
        self.refused('t', 'claim', 'X1', contains='not an id')

    def test_done_when_doc_and_note(self):
        self.refused('t', 'add', 'set up', '--doc', 'notes/setup.md', contains='does not exist')
        (self.root / 'notes').mkdir()
        (self.root / 'notes' / 'setup.md').write_text('# setup', encoding='utf-8')
        self.ok('t', 'add', 'set up', '--doc', 'notes/setup.md', '--done-when', 'smoke file checks')
        self.ok('t', 'note', 'T1', 'waiting for the human to arrange the download')
        state = (self.root / 'STATE.md').read_text(encoding='utf-8')
        self.assertIn('[set up](notes/setup.md) — waiting for the human', state)
        self.assertIn('| smoke file checks |', state)
        self.assertIn('done when: smoke file checks', self.ok('t', 'done', 'T1'))
        self.assertIn('waiting for the human', (self.root / 'STATE.md').read_text(encoding='utf-8'))
        (self.root / 'notes' / 'setup.md').unlink()
        self.assertTrue(any('setup.md is missing' in m for _, m in qcet.check(self.root)))


class TestIntegrity(Base):
    def test_hand_edited_view_detected(self):
        self.ok('q', 'add', 'q')
        (self.root / 'STATE.md').write_text('edited', encoding='utf-8')
        self.assertEqual(self.run_cli('check')[0], 1)
        self.ok('render')
        self.ok('check')

    def test_removed_event_detected(self):
        self.ok('q', 'add', 'a')
        self.ok('q', 'add', 'b')
        path = self.root / '.qcet' / 'events.jsonl'
        lines = path.read_text(encoding='utf-8').splitlines()
        path.write_text('\n'.join(lines[:1] + lines[2:]) + '\n', encoding='utf-8')
        code, _, err = self.run_cli('check')
        self.assertEqual(code, 1)
        self.assertIn('seq', err)

    def test_loop_in_hand_written_events_detected(self):
        self.ok('q', 'add', 'q')
        self.ok('c', 'add', 'Q1', 'a')
        self.ok('c', 'add', 'Q1', 'b', '--uses', 'C1')
        st = qcet.load(self.root)
        st.C['C1']['uses'] = ['C2']   # the CLI cannot create this; guard the derivation anyway
        views, loops = qcet.derive(st)
        self.assertEqual(loops, ['C1 -> C2 -> C1'])
        self.assertEqual(views['C1']['tier'], 'untested')

    def test_git_hook_blocks_commit_on_errors(self):
        self.git_init()
        script = Path(qcet.__file__).resolve()
        (self.root / 'qcet.py').write_text(script.read_text(encoding='utf-8'), encoding='utf-8')
        self.ok('hooks', 'install', 'git')
        self.ok('q', 'add', 'q')
        self.commit()
        (self.root / 'STATE.md').write_text('edited', encoding='utf-8')
        self.git('add', '-A')
        r = subprocess.run(GIT + ['commit', '-q', '-m', 'bad'], cwd=self.root, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)


class TestInstall(Base):
    def setUp(self):
        super().setUp()
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        self.target = Path(other.name).resolve()

    def test_install_sets_up_a_new_project(self):
        out = self.ok('install', str(self.target), '--mode', 'dev')
        self.assertIn(f'copied qcet {qcet.__version__}', out)
        self.assertEqual((self.target / 'qcet.py').read_bytes(), Path(qcet.__file__).read_bytes())
        self.assertEqual(qcet.config(self.target)['mode'], 'dev')
        self.assertIn('qcet:begin', (self.target / 'AGENTS.md').read_text(encoding='utf-8'))
        self.assertIn('`@AGENTS.md`', out)

    def test_install_upgrades_an_older_copy_and_its_rules(self):
        self.ok('install', str(self.target))
        copy, agents = self.target / 'qcet.py', self.target / 'AGENTS.md'
        copy.write_text(f"__version__ = '0.4.1'\n", encoding='utf-8')
        agents.write_text(agents.read_text(encoding='utf-8').replace(f'qcet:begin {qcet.__version__}',
                                                                     'qcet:begin 0.4.1'), encoding='utf-8')
        out = self.ok('install', str(self.target))
        self.assertIn('(was 0.4.1)', out)
        self.assertIn('updated the qcet block', out)
        self.assertEqual(copy.read_bytes(), Path(qcet.__file__).read_bytes())
        self.assertEqual(len(qcet.load(self.target).Q), 0)        # the project's records are untouched

    def test_install_refuses_to_downgrade(self):
        (self.target / 'qcet.py').write_text("__version__ = '9.0'\n", encoding='utf-8')
        self.refused('install', str(self.target), contains='newer than this copy')

    def test_the_hook_checks_a_project_in_a_subfolder(self):
        subprocess.run(GIT + ['init', '-q'], cwd=self.target, check=True, capture_output=True)
        project = self.target / 'sub'
        project.mkdir()
        self.assertIn('installed', self.ok('install', str(project)))
        subprocess.run(GIT + ['add', '-A'], cwd=self.target, check=True, capture_output=True)
        subprocess.run(GIT + ['commit', '-q', '-m', 'ok'], cwd=self.target, check=True, capture_output=True)
        (project / 'STATE.md').write_text('edited', encoding='utf-8')
        subprocess.run(GIT + ['add', '-A'], cwd=self.target, check=True, capture_output=True)
        r = subprocess.run(GIT + ['commit', '-q', '-m', 'bad'], cwd=self.target, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('STATE.md is stale', r.stderr)


if __name__ == '__main__':
    unittest.main()
