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
        views, _ = qcet.derive(qcet.load(self.root))
        return views[cid]['tier']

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


FAKE_LEAN = str(Path(__file__).resolve().parent / 'fake_lean.py')
STMT = 'theorem pow3_dvd (k : Nat) : 3 ^ k ∣ 2 ^ (3 ^ k) + 1'
BODY = ':= by\n  induction k with\n  | zero => decide\n  | succ k ih => omega\n'


class TestProof(Base):
    def setUp(self):
        super().setUp()
        cfg = self.root / '.qcet' / 'config.json'
        data = json.loads(cfg.read_text(encoding='utf-8'))
        data['proof_check'] = [sys.executable, FAKE_LEAN, '{file}']
        cfg.write_text(json.dumps(data), encoding='utf-8')
        self.git_init()
        self.ok('q', 'add', 'q')
        self.ok('c', 'add', 'Q1', 'every power of 3 divides 2^(that power) + 1')

    def start_proof(self, claims='C1', stmt=STMT):
        eid = self.ok('e', 'new', 'lean', '--kind', 'proof', '--claims', claims).split()[0]
        design = self.edir(eid) / 'design.md'
        body = design.read_text(encoding='utf-8').replace('```lean\n```', f'```lean\n{stmt}\n```')
        design.write_text(body, encoding='utf-8')
        self.commit()
        self.ok('e', 'start', eid)
        return eid

    def write_proof(self, eid, stmt=STMT, body=BODY, extra=''):
        name = qcet.theorem_name(stmt)
        lean = self.root / 'Proofs' / f'{eid}.lean'
        lean.parent.mkdir(exist_ok=True)
        lean.write_text(f'import Mathlib\n\n{extra}{stmt} {body}\n#print axioms {name}\n', encoding='utf-8')
        (self.edir(eid) / 'result.md').write_text(f'## Result\nproved\n\n## Sources\n- `Proofs/{eid}.lean`\n',
                                                 encoding='utf-8')

    def close(self, eid, verdict='C1=support'):
        return self.run_cli('e', 'close', eid, '--status', 'done', '--verdict', verdict)

    def review(self, cid, eid, outcome='match'):
        with mock.patch.dict(os.environ, {'QCET_HUMAN': '1'}):
            return self.ok('c', 'review', cid, eid, outcome, 'statement and Nat definitions checked')

    def test_proof_is_confirm_level(self):
        eid = self.ok('e', 'new', 'lean', '--kind', 'proof', '--claims', 'C1').split()[0]
        self.assertEqual(qcet.load(self.root).E[eid]['level'], 'confirm')
        self.refused('e', 'new', 'lean2', '--kind', 'proof', '--level', 'explore', '--claims', 'C1',
                     contains='confirm level by nature')

    def test_start_needs_statement(self):
        eid = self.ok('e', 'new', 'lean', '--kind', 'proof', '--claims', 'C1').split()[0]
        self.commit()
        self.refused('e', 'start', eid, contains='Lean theorem header')

    def test_proved_only_after_human_review(self):
        eid = self.start_proof()
        self.write_proof(eid)
        code, out, err = self.close(eid)
        self.assertEqual(code, 0, err)
        self.assertIn('Lean accepted `pow3_dvd`', out)
        self.assertEqual(self.tier('C1'), 'unreviewed')
        self.assertTrue(any('needs a human' in m for _, m in qcet.check(self.root)))
        with mock.patch.object(qcet, 'human_at_terminal', return_value=None):
            self.refused('c', 'review', 'C1', eid, 'match', 'ok', contains='human step')
        self.review('C1', eid)
        self.assertEqual(self.tier('C1'), 'proved')
        self.assertEqual(qcet.check(self.root), [])
        self.assertEqual(qcet.load(self.root).E[eid]['proof']['axioms'], ['propext', 'Classical.choice', 'Quot.sound'])

    def test_no_axioms_at_all_is_fine(self):
        eid = self.start_proof()
        self.write_proof(eid, extra='-- NOAX\n')
        self.assertEqual(self.close(eid)[0], 0)

    def test_incomplete_or_broken_proofs_refused(self):
        eid = self.start_proof()
        for body, expected in ((':= by sorry\n', 'sorryAx'), (':= by native_decide\n', 'Lean.ofReduceBool'),
                               (':= by ERROR\n', 'Lean check failed')):
            self.write_proof(eid, body=body)
            code, _, err = self.close(eid)
            self.assertNotEqual(code, 0)
            self.assertIn(expected, err)

    def test_statement_drift_refused(self):
        eid = self.start_proof()
        self.write_proof(eid, stmt='theorem pow3_dvd (k : Nat) : 3 ∣ 2 ^ (3 ^ k) + 1')
        self.assertIn('frozen statement', self.close(eid)[2])
        self.write_proof(eid)
        design = self.edir(eid) / 'design.md'
        design.write_text(design.read_text(encoding='utf-8').replace('3 ^ k ∣', '3 ∣'), encoding='utf-8')
        self.assertIn('changed after start', self.close(eid)[2])

    def test_print_axioms_required(self):
        eid = self.start_proof()
        self.write_proof(eid)
        lean = self.root / 'Proofs' / f'{eid}.lean'
        lean.write_text(lean.read_text(encoding='utf-8').replace('#print axioms pow3_dvd', ''), encoding='utf-8')
        self.assertIn('#print axioms pow3_dvd', self.close(eid)[2])

    def test_proof_needs_a_decisive_verdict(self):
        eid = self.start_proof()
        self.write_proof(eid)
        self.assertIn('settles its statement', self.close(eid, 'C1=none')[2])

    def test_refutation_and_inconsistency(self):
        neg = 'theorem not_pow3 : ¬ ∀ k : Nat, 3 ^ k ∣ 2 ^ (3 ^ k) + 1'
        eid = self.start_proof(stmt=neg)
        self.write_proof(eid, stmt=neg)
        self.assertEqual(self.close(eid, 'C1=against')[0], 0)
        self.assertEqual(self.tier('C1'), 'contested')          # unreviewed refutation contests
        self.review('C1', eid)
        self.assertEqual(self.tier('C1'), 'refuted')
        self.refused('c', 'resolve', 'C1', eid, 'x', contains='reviewed refutation')
        self.confirm('C1', 'C1=support')
        problems = qcet.check(self.root)
        self.assertTrue(any(lvl == 'error' and 'inconsistent' in m for lvl, m in problems))

    def test_mismatch_review_does_not_count(self):
        eid = self.start_proof()
        self.write_proof(eid)
        self.close(eid)
        self.review('C1', eid, 'mismatch')
        self.assertEqual(self.tier('C1'), 'untested')
        views, _ = qcet.derive(qcet.load(self.root))
        self.assertTrue(any('does not say what the claim says' in f for f in views['C1']['flags']))

    def test_used_theorems_of_other_claims_must_be_declared(self):
        self.ok('c', 'add', 'Q1', 'helper lemma')
        lemma = 'theorem helper_lemma (a : Nat) : a % 3 = 2 → (a ^ 2 + a + 1) % 3 = 1'
        e_lemma = self.start_proof(claims='C2', stmt=lemma)
        self.write_proof(e_lemma, stmt=lemma)
        self.assertEqual(self.close(e_lemma, 'C2=support')[0], 0)
        eid = self.start_proof()
        self.write_proof(eid, body=':= by\n  exact helper_lemma _\n')
        self.assertIn('c depend', self.close(eid)[2])
        self.ok('c', 'depend', 'C1', 'C2')
        self.assertEqual(self.close(eid)[0], 0)

    def test_proof_not_capped_by_dependencies(self):
        self.ok('c', 'add', 'Q1', 'helper, not yet proved on its own')
        self.ok('c', 'depend', 'C1', 'C2')
        eid = self.start_proof()
        self.write_proof(eid)
        self.close(eid)
        self.review('C1', eid)
        self.assertEqual(self.tier('C1'), 'proved')

    def test_depend_refuses_loops(self):
        self.ok('c', 'add', 'Q1', 'other')
        self.ok('c', 'depend', 'C1', 'C2')
        self.refused('c', 'depend', 'C2', 'C1', contains='loop')
        self.refused('c', 'depend', 'C1', 'C1', contains='itself')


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
        self.refused('e', 'close', self.eid, '--status', 'done', '--verdict', 'C1=support', contains='not finished')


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


if __name__ == '__main__':
    unittest.main()
