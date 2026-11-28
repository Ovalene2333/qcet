"""What a project needs once it runs for weeks: a bounded brief, stopped attempts kept in view, results that go stale
when their inputs change, and branches whose records can be merged."""
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_qcet import GIT, Base, qcet  # noqa: E402


class TestBoundedBrief(Base):
    def setUp(self):
        super().setUp()
        self.ok('q', 'add', 'q')

    def test_a_long_project_gets_a_bounded_brief(self):
        self.set_config(brief_max_items=3)
        for i in range(1, 9):
            self.ok('c', 'add', 'Q1', f'claim {i}')
        self.ok('e', 'new', 'probe', '--claims', 'C2')
        for i in range(5):
            self.ok('t', 'add', f'task {i}')
        out = self.ok('brief')
        shown = [line.split()[0] for line in out.splitlines() if line.startswith('  C')]
        self.assertEqual(shown, ['C2', 'C7', 'C8'])       # what is running first, then what changed last
        self.assertIn('... 5 more claims: 5 untested (STATE.md lists them)', out)
        self.assertIn('and 2 more (`qcet.py t ready`)', out)

    def test_flagged_claims_come_before_recent_ones(self):
        self.set_config(brief_max_items=2)
        for i in range(1, 6):
            self.ok('c', 'add', 'Q1', f'claim {i}')
        self.ok('c', 'depend', 'C1', 'C2')
        self.ok('e', 'new', 'probe', '--claims', 'C3')
        eid = self.ok('e', 'new', 'expl', '--claims', 'C4').split()[0]
        self.write_result(eid)
        self.ok('e', 'close', eid, '--status', 'done', '--verdict', 'C4=support')
        self.ok('c', 'edit', 'C4', 'claim 4, narrowed')     # C4 now has a verdict for older wording
        shown = [line.split()[0] for line in self.ok('brief').splitlines() if line.startswith('  C')]
        self.assertEqual(shown, ['C3', 'C4'])

    def test_a_small_project_shows_everything(self):
        for i in range(1, 6):
            self.ok('c', 'add', 'Q1', f'claim {i}')
        out = self.ok('brief')
        self.assertEqual(len([line for line in out.splitlines() if line.startswith('  C')]), 5)
        self.assertNotIn('more claim', out)


class TestStoppedAttempts(Base):
    def setUp(self):
        super().setUp()
        self.git_init()
        self.ok('q', 'add', 'q')
        self.ok('c', 'add', 'Q1', 'claim')

    def test_a_stopped_confirm_attempt_stays_under_its_claim(self):
        e1 = self.ok('e', 'new', 'first', '--level', 'confirm', '--claims', 'C1').split()[0]
        self.set_criteria(e1)
        self.commit()
        self.ok('e', 'start', e1)
        self.assertIn('stays listed under C1', self.ok('e', 'close', e1, '--status', 'stopped', '--reason', 'noisy'))
        self.confirm('C1', 'C1=support')
        self.assertEqual(self.tier('C1'), 'confirmed')         # listed, never lowered
        self.assertIn('1 stopped confirm attempt: E1', self.ok('brief'))
        self.assertIn('1 stopped confirm attempt: E1', (self.root / 'STATE.md').read_text(encoding='utf-8'))

    def test_stops_before_the_start_or_while_exploring_are_not_listed(self):
        e1 = self.ok('e', 'new', 'never_ran', '--level', 'confirm', '--claims', 'C1').split()[0]
        self.ok('e', 'close', e1, '--status', 'stopped', '--reason', 'quota')
        e2 = self.ok('e', 'new', 'look', '--claims', 'C1').split()[0]
        self.ok('e', 'start', e2)
        self.ok('e', 'close', e2, '--status', 'stopped', '--reason', 'dead end')
        self.assertNotIn('stopped confirm', self.ok('brief'))


class TestStaleness(Base):
    def setUp(self):
        super().setUp()
        self.git_init()
        self.ok('q', 'add', 'q')
        self.ok('c', 'add', 'Q1', 'the parser accepts every sample')
        self.src = self.root / 'src'
        self.src.mkdir()
        (self.src / 'parser.py').write_text('v1\n', encoding='utf-8')

    def close_with_inputs(self, depends='`src/parser.py`'):
        eid = self.ok('e', 'new', 'run', '--claims', 'C1').split()[0]
        (self.root / 'out.json').write_text('{}', encoding='utf-8')
        (self.edir(eid) / 'result.md').write_text(
            f'## Result\nall pass\n\n## Sources\n- `out.json`\n\n## Depends on\n- {depends}\n', encoding='utf-8')
        return eid, self.ok('e', 'close', eid, '--status', 'done', '--verdict', 'C1=support')

    def test_a_changed_input_shows_the_claim_as_stale_until_new_evidence_closes(self):
        eid, out = self.close_with_inputs()
        self.assertIn('inputs recorded: 1 file', out)
        self.assertNotIn('stale', self.ok('brief'))
        (self.src / 'parser.py').write_text('v2\n', encoding='utf-8')
        self.assertIn(f"stale: {eid}'s inputs changed (src/parser.py)", self.ok('brief'))
        self.assertTrue(any(f"{eid}'s inputs changed" in m for _, m in qcet.check(self.root)))
        self.assertEqual(self.tier('C1'), 'hint')                 # shown, never lowered
        self.assertEqual(qcet.check(self.root, quick=True), [])   # the git hook neither hashes nor needs a render
        self.close_with_inputs()
        self.assertNotIn('stale', self.ok('brief'))

    def test_refresh_when_the_change_does_not_matter(self):
        eid, _ = self.close_with_inputs()
        self.refused('e', 'refresh', eid, 'nothing', contains='have not changed')
        (self.src / 'parser.py').write_text('v1  # a comment\n', encoding='utf-8')
        self.ok('e', 'refresh', eid, 'only a comment changed')
        self.assertNotIn('stale', self.ok('brief'))
        self.assertIn('inputs refreshed: only a comment changed', (self.root / 'STATE.md').read_text(encoding='utf-8'))

    def test_globs_new_files_and_line_endings(self):
        (self.src / 'util.py').write_text('x\n', encoding='utf-8')
        eid, out = self.close_with_inputs('`src/*.py`')
        self.assertIn('inputs recorded: 2 files', out)
        (self.src / 'parser.py').write_bytes(b'v1\r\n')          # the same text checked out on Windows
        self.assertNotIn('stale', self.ok('brief'))
        (self.src / 'new.py').write_text('y\n', encoding='utf-8')
        self.assertIn('(src/new.py)', self.ok('brief'))

    def test_inputs_must_exist_inside_the_project(self):
        for depends, says in (('`src/parsr.py`', 'matches no file'), ('`../elsewhere.txt`', 'inside the project')):
            eid = self.ok('e', 'new', 'typo', '--claims', 'C1').split()[0]
            (self.edir(eid) / 'result.md').write_text(f'## Result\nx\n\n## Depends on\n- {depends}\n', encoding='utf-8')
            self.refused('e', 'close', eid, '--status', 'done', '--verdict', 'C1=support', contains=says)
            self.ok('e', 'close', eid, '--status', 'stopped', '--reason', 'test')


class TestMerge(Base):
    """Two branches, each with its own agent, both recording work; then `git merge`."""

    def setUp(self):
        super().setUp()
        self.git_init()
        self.ok('q', 'add', 'q')
        self.ok('c', 'add', 'Q1', 'shared claim')
        self.commit()
        self.main = self.git('rev-parse', '--abbrev-ref', 'HEAD').stdout.strip()

    def on(self, branch, new=False):
        self.git('checkout', '-q', *(['-b'] if new else []), branch)

    def git_merge(self, branch):
        r = subprocess.run(GIT + ['merge', '-q', '--no-edit', branch], cwd=self.root, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0, 'both branches appended to the event stream, so git should stop')

    def merge(self, branch, *args):
        self.git_merge(branch)
        out = self.ok('merge', *args)
        self.assertEqual([m for lvl, m in qcet.check(self.root) if lvl == 'error'], [])
        self.git('commit', '-q', '--no-edit')
        return out

    def test_items_from_the_other_branch_get_the_next_free_ids(self):
        self.on('other', new=True)
        self.ok('c', 'add', 'Q1', 'their claim')                                   # C2 there
        eid = self.ok('e', 'new', 'probe', '--claims', 'C2').split()[0]
        (self.edir(eid) / 'result.md').write_text('## Result\nC2 holds, see `evidence/E1_probe/out.txt`\n',
                                                  encoding='utf-8')
        self.ok('e', 'close', eid, '--status', 'done', '--verdict', 'C2=support')
        self.ok('t', 'add', 'follow up on C2', '--serves', 'C2')
        self.commit()
        self.on(self.main)
        self.ok('c', 'add', 'Q1', 'our claim')                                     # C2 here too
        self.ok('e', 'new', 'survey')
        self.commit()
        self.git_merge('other')
        self.refused('brief', contains='qcet.py merge')
        out = self.ok('merge')
        self.assertIn('C2 -> C3', out)
        self.assertIn('E1 -> E2', out)
        st = qcet.load(self.root)
        self.assertEqual((st.C['C2']['text'], st.C['C3']['text']), ('our claim', 'their claim'))
        self.assertEqual((st.E['E2']['slug'], st.E['E2']['claims']), ('probe', ['C3']))
        self.assertEqual((st.T['T1']['text'], st.T['T1']['serves']), ('follow up on C3', ['C3']))
        self.assertEqual(self.tier('C3'), 'hint')
        self.assertFalse((self.root / 'evidence' / 'E1_probe').exists())
        self.assertTrue((self.root / 'evidence' / 'E1_survey').is_dir())
        moved = self.root / 'evidence' / 'E2_probe'
        self.assertIn('C3 holds, see `evidence/E2_probe/out.txt`', (moved / 'result.md').read_text(encoding='utf-8'))
        self.assertTrue((moved / 'design.md').read_text(encoding='utf-8').startswith('# E2 probe'))
        self.assertEqual(qcet.check(self.root), [])
        self.git('commit', '-q', '--no-edit')

    def test_merging_again_in_either_direction_adds_nothing_twice(self):
        self.on('other', new=True)
        self.ok('c', 'add', 'Q1', 'their claim')
        self.commit()
        self.on(self.main)
        self.ok('c', 'add', 'Q1', 'our claim')
        self.commit()
        self.merge('other')                                    # their C2 is C3 here
        self.on('other')
        self.ok('c', 'edit', 'C2', 'their claim, reworded')
        self.ok('c', 'add', 'Q1', 'their second claim')
        self.commit()
        self.on(self.main)
        self.ok('t', 'add', 'ours')
        self.commit()
        self.merge('other')
        st = qcet.load(self.root)
        self.assertEqual([c['text'] for c in st.C.values()],
                         ['shared claim', 'our claim', 'their claim, reworded', 'their second claim'])
        self.on('other')
        self.ok('t', 'add', 'theirs')
        self.commit()
        self.on(self.main)
        self.ok('t', 'add', 'ours again')
        self.commit()
        self.on('other')
        self.merge(self.main)
        st = qcet.load(self.root)
        self.assertEqual(sorted(c['text'] for c in st.C.values()),
                         ['our claim', 'shared claim', 'their claim, reworded', 'their second claim'])
        self.assertEqual(sorted(t['text'] for t in st.T.values()), ['ours', 'ours again', 'theirs'])

    def test_both_branches_closing_one_evidence_needs_a_choice(self):
        eid = self.ok('e', 'new', 'probe', '--claims', 'C1').split()[0]
        self.commit()
        self.on('other', new=True)
        (self.edir(eid) / 'result.md').write_text('## Result\ntheirs: it fails\n', encoding='utf-8')
        self.ok('e', 'close', eid, '--status', 'done', '--verdict', 'C1=against')
        self.commit()
        self.on(self.main)
        (self.edir(eid) / 'result.md').write_text('## Result\nours: it holds\n', encoding='utf-8')
        self.ok('e', 'close', eid, '--status', 'done', '--verdict', 'C1=support')
        self.commit()
        self.git_merge('other')
        self.refused('merge', contains='both branches changed E1')
        self.assertIn('dropped the other side', self.ok('merge', '--prefer', 'ours'))
        st = qcet.load(self.root)
        self.assertEqual(st.E[eid]['verdicts']['C1']['verdict'], 'support')
        self.assertIn('ours: it holds', (self.edir(eid) / 'result.md').read_text(encoding='utf-8'))
        record = qcet.load_events(self.root)[-1]
        self.assertEqual((record['op'], record['kept'], len(record['dropped'])), ('merge', 'ours', 1))
        self.assertEqual(qcet.check(self.root), [])
        self.git('commit', '-q', '--no-edit')

    def test_preferring_theirs_keeps_what_came_after_here(self):
        eid = self.ok('e', 'new', 'probe', '--claims', 'C1').split()[0]
        self.commit()
        self.on('other', new=True)
        (self.edir(eid) / 'result.md').write_text('## Result\ntheirs: it fails\n', encoding='utf-8')
        self.ok('e', 'close', eid, '--status', 'done', '--verdict', 'C1=against')
        self.commit()
        self.on(self.main)
        (self.edir(eid) / 'result.md').write_text('## Result\nours: it holds\n', encoding='utf-8')
        self.ok('e', 'close', eid, '--status', 'done', '--verdict', 'C1=support')
        self.ok('t', 'add', 'written here after the close')
        self.commit()
        self.merge('other', '--prefer', 'theirs')
        st = qcet.load(self.root)
        self.assertEqual(st.E[eid]['verdicts']['C1']['verdict'], 'against')
        self.assertEqual(st.T['T1']['text'], 'written here after the close')
        self.assertIn('theirs: it fails', (self.edir(eid) / 'result.md').read_text(encoding='utf-8'))
        self.assertEqual(self.tier('C1'), 'hint')

    def test_evidence_with_the_same_name_on_both_branches(self):
        self.on('other', new=True)
        (self.edir(self.ok('e', 'new', 'probe').split()[0]) / 'log.md').write_text('theirs\n', encoding='utf-8')
        self.commit()
        self.on(self.main)
        (self.edir(self.ok('e', 'new', 'probe').split()[0]) / 'notes.md').write_text('ours\n', encoding='utf-8')
        self.commit()
        self.merge('other')
        here, there = self.root / 'evidence' / 'E1_probe', self.root / 'evidence' / 'E2_probe'
        self.assertEqual(sorted(p.name for p in here.iterdir()), ['design.md', 'notes.md', 'result.md'])
        self.assertEqual(sorted(p.name for p in there.iterdir()), ['design.md', 'log.md', 'result.md'])
        self.assertTrue((there / 'design.md').read_text(encoding='utf-8').startswith('# E2 probe'))

    def test_a_verdict_keeps_the_wording_it_was_for(self):
        self.on('other', new=True)
        eid = self.explore('C1', 'C1=support')
        self.commit()
        self.on(self.main)
        self.ok('c', 'edit', 'C1', 'shared claim, narrowed')
        self.commit()
        self.merge('other')
        views, _ = qcet.derive(qcet.load(self.root))
        self.assertEqual(views['C1']['old'], [eid])            # given for the old wording, so it does not count

    def test_merge_runs_only_inside_git_merge(self):
        self.refused('merge', contains='no git merge in progress')


if __name__ == '__main__':
    unittest.main()
