import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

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
        self.refused('c', 'weaken', 'C1', e1, 'again', contains='only a confirm-level support')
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
