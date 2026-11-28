"""Memory (M): the generated AGENTS.md block, the .qcet-memory/ format, and what each moment pushes."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_qcet import Base, qcet  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
D = '2026-11-28'


class MemoryBase(Base):
    def memo(self, name, text):
        path = self.root / '.qcet-memory' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def problems(self, level=None):
        return [m for lvl, m in qcet.check(self.root) if level in (None, lvl)]

    def limits(self, **kw):
        cfg = self.root / '.qcet' / 'config.json'
        data = qcet.json.loads(cfg.read_text(encoding='utf-8'))
        data.update(kw)
        cfg.write_text(qcet.json.dumps(data), encoding='utf-8')

    def agents(self):
        return (self.root / 'AGENTS.md').read_text(encoding='utf-8')


class TestAgentsBlock(MemoryBase):
    def test_init_writes_agents_and_tutorial(self):
        text = self.agents()
        self.assertTrue(text.startswith(f'# {self.root.name}\n'))
        self.assertIn(f'<!-- qcet:begin {qcet.__version__}', text)
        self.assertIn('## Working rules (qcet)', text)
        self.assertTrue((self.root / '.qcet-memory' / 'qcet-tutorial.md').is_file())
        self.assertEqual(qcet.check(self.root), [])

    def test_agents_adds_block_and_keeps_project_text(self):
        (self.root / 'AGENTS.md').write_text('# Mine\n\nNever touch /data.\n', encoding='utf-8')
        self.assertIn('added', self.ok('agents'))
        text = self.agents()
        self.assertTrue(text.startswith('# Mine\n\nNever touch /data.\n\n<!-- qcet:begin'))
        self.assertIn('up to date', self.ok('agents'))
        self.assertEqual(self.agents(), text)

    def test_hand_edit_inside_block_is_flagged_and_undone(self):
        head = f'# {self.root.name}\n'
        edited = (self.agents().replace('Never describe a claim as stronger than its tier.', 'Be bold.')
                  .replace(head, head + '\nProject rule kept.\n'))
        (self.root / 'AGENTS.md').write_text(edited, encoding='utf-8')
        self.assertTrue(any('edited by hand' in m for m in self.problems('warn')))
        self.ok('agents')
        text = self.agents()
        self.assertIn('Never describe a claim as stronger than its tier.', text)
        self.assertIn('Project rule kept.', text)
        self.assertEqual(self.problems(), [])

    def test_block_from_an_older_qcet_is_flagged_and_updated(self):
        old = self.agents().replace(f'qcet:begin {qcet.__version__}', 'qcet:begin 0.1.0')
        (self.root / 'AGENTS.md').write_text(old, encoding='utf-8')
        self.assertTrue(any('from qcet 0.1.0' in m for m in self.problems('warn')))
        self.assertIn('it was from qcet 0.1.0', self.ok('agents'))
        self.assertEqual(self.problems(), [])

    def test_crlf_checkout_still_matches(self):
        (self.root / 'AGENTS.md').write_bytes(self.agents().replace('\n', '\r\n').encode('utf-8'))
        self.assertEqual(self.problems(), [])

    def test_two_blocks_refused(self):
        (self.root / 'AGENTS.md').write_text(self.agents() + '\n' + qcet.agents_block(), encoding='utf-8')
        self.assertTrue(any('exactly one qcet block' in m for m in self.problems('error')))
        self.refused('agents', contains='exactly one qcet block')

    def test_long_must_read_warned(self):
        self.limits(agents_max_lines=3)
        (self.root / 'AGENTS.md').write_text('# p\n' + 'a rule\n' * 5 + '\n' + qcet.agents_block(), encoding='utf-8')
        self.assertTrue(any('6 non-blank lines outside' in m for m in self.problems('warn')))

    def test_missing_agents_warned(self):
        (self.root / 'AGENTS.md').unlink()
        self.assertTrue(any('no AGENTS.md' in m for m in self.problems('warn')))

    def test_init_refuses_a_broken_agents_file_before_creating_anything(self):
        with tempfile.TemporaryDirectory() as other:
            os.chdir(other)
            try:
                Path(other, 'AGENTS.md').write_text('# x\n<!-- qcet:begin 0.3.0 -->\nno end\n', encoding='utf-8')
                self.refused('init', contains='exactly one qcet block')
                self.assertFalse(Path(other, '.qcet').exists())
            finally:
                os.chdir(self.root)

    def test_templates_match_what_init_writes(self):
        expected = {'AGENTS.md': qcet.agents_text('my-project'), 'qcet-tutorial.md': qcet.TUTORIAL_TEXT}
        for name, text in expected.items():
            path = REPO / 'templates' / name
            if os.environ.get('QCET_REGEN') == '1':
                qcet.write(path, text)
            self.assertEqual(path.read_text(encoding='utf-8').replace('\r\n', '\n'), text,
                             f'templates/{name} is out of date: QCET_REGEN=1 python3 -m unittest tests.test_memory')


class TestMemoryFormat(MemoryBase):
    def test_moments_and_kinds_are_checked(self):
        self.memo('x.md', f'x\n\n## A <!-- when: e.begin -->\n- **t**: a, {D}\n\n'
                          f'## B <!-- when: e.new:poem -->\n- **t**: a, {D}\n\n'
                          f'## C <!-- when: brief:proof -->\n- **t**: a, {D}\n\n'
                          f'## E <!-- when: e.new | unless: x -->\n- **t**: a, {D}\n')
        warns = self.problems('warn')
        self.assertTrue(any("unknown moment 'e.begin'" in m for m in warns), warns)
        self.assertTrue(any("unknown evidence kind in 'e.new:poem'" in m for m in warns), warns)
        self.assertTrue(any('`brief` takes no evidence kind' in m for m in warns), warns)
        self.assertTrue(any('write `when: <moments> | if: <words>`' in m for m in warns), warns)
        self.assertEqual(self.problems('error'), [])         # notes are never a reason to block a commit

    def test_entries_are_one_line_with_a_bold_title_and_a_source(self):
        self.memo('x.md', 'x\n\n'                                  # 1-2
                          '## A <!-- when: fail -->\n'              # 3
                          'An intro line is fine.\n\n'              # 4-5
                          f'- plain bullet, {D}\n'                  # 6
                          f'- **joined**: first line, {D}\n'        # 7
                          '  second line\n'                         # 8
                          '- **no source**: nothing to go back to\n'  # 9
                          '  - nested\n')                           # 10
        warns = self.problems('warn')
        self.assertTrue(any('x.md:6: in a pushed section every bullet' in m for m in warns), warns)
        self.assertTrue(any('x.md:8: an entry is one line' in m for m in warns), warns)
        self.assertTrue(any('x.md:9: give the source' in m for m in warns), warns)
        self.assertTrue(any('x.md:10: in a pushed section every bullet' in m for m in warns), warns)
        self.assertFalse(any('x.md:4:' in m for m in warns), warns)
        self.assertEqual(self.problems('error'), [])

    def test_limits_keep_pushed_sections_short(self):
        self.limits(memory_max_entries=2, memory_max_chars=60, memory_max_title=10)
        self.memo('x.md', f'x\n\n## A <!-- when: fail -->\n- **a**: x {D}\n- **b**: x {D}\n- **c**: x {D}\n\n'
                          f'## B <!-- when: fail -->\n- **a title that is too long**: x {D}\n- **b**: {"y" * 80} {D}\n')
        warns = self.problems('warn')
        self.assertTrue(any('"A" has 3 entries and only the first 2 are printed' in m for m in warns), warns)
        self.assertTrue(any('x.md:9: title is 24 characters (limit 10)' in m for m in warns), warns)
        self.assertTrue(any('characters (limit 60)' in m and 'entry is' in m for m in warns), warns)
        self.assertEqual(self.problems('error'), [])
        self.ok('t', 'add', 'x')
        out = self.ok('t', 'done', 'T1', '--fail')
        self.assertIn('- b\n    ... and 1 more', out)            # the limit holds where it matters: the output
        self.assertNotIn('- c', out)
        self.assertIn('- **c**', self.ok('m', 'show', 'fail', '--full'))

    def test_ids_in_sources_must_exist(self):
        self.ok('t', 'add', 'x')
        self.memo('x.md', 'x\n\n## A <!-- when: fail -->\n- **known**: from T1\n- **unknown**: from T9 and E4\n')
        self.assertEqual(self.problems('error'), [])
        self.assertTrue(any('E4, T9 not found' in m for m in self.problems('warn')))

    def test_plain_sections_and_code_blocks_are_free(self):
        self.memo('x.md', 'notes\n\n## Paths\n- just a bullet\n  continued\n\n## Lessons <!-- when: fail -->\n'
                          '```\n- not an entry\n## not a heading <!-- when: nonsense -->\n```\n'
                          f'- **real**: ok, {D}\n### Sub-topic\n- **also counted**: ok, {D}\n')
        self.assertEqual(self.problems(), [])
        docs, _ = qcet.memory(self.root)
        sec = next(s for d in docs if d['file'] == 'x.md' for s in d['sections'])
        self.assertEqual([x['title'] for x in sec['entries']], ['real', 'also counted'])

    def test_file_without_purpose_line_warned(self):
        self.memo('empty.md', '\n\n')
        self.assertTrue(any('empty.md: say on the first line' in m for m in self.problems('warn')))

    def test_broken_memory_never_blocks_a_command_or_a_commit(self):
        self.git_init()
        script = Path(qcet.__file__).resolve()
        (self.root / 'qcet.py').write_text(script.read_text(encoding='utf-8'), encoding='utf-8')
        self.ok('hooks', 'install', 'git')
        self.memo('bad.md', 'bad\n\n## A <!-- when: t.claim | sometimes -->\n- plain bullet\n')
        self.ok('t', 'add', 'x')
        self.ok('t', 'claim', 'T1')
        self.assertTrue(any('bad.md' in m for m in self.problems('warn')))
        self.assertEqual(self.problems('error'), [])
        self.commit()                                        # the hook lets it through


class TestPush(MemoryBase):
    def setUp(self):
        super().setUp()
        (self.root / '.qcet-memory' / 'qcet-tutorial.md').unlink()
        self.ok('q', 'add', 'q')
        self.ok('c', 'add', 'Q1', 'c')

    def test_evidence_kind_filter(self):
        self.memo('lean.md', 'Lean notes\n\n## Proofs <!-- when: e.new:proof -->\n'
                             f'- **Pin the Mathlib version in the design**: names move between versions, {D}\n')
        out = self.ok('e', 'new', 'pf', '--kind', 'proof', '--claims', 'C1')
        self.assertIn('lean.md › Proofs', out)
        self.assertIn('Pin the Mathlib version in the design', out)
        self.assertNotIn('names move', out)                  # titles only
        self.assertNotIn('Pin the Mathlib', self.ok('e', 'new', 'ex', '--claims', 'C1'))

    def test_word_filter_on_tasks_and_evidence(self):
        self.memo('models.md', 'Model loading\n\n## Loading <!-- when: e.start t.claim | if: phi-4 Qwen3 -->\n'
                               f'- **First forward OOM: check the hold blocks**: {D}\n')
        self.ok('t', 'add', 'evaluate Phi-4 on the dev split')
        self.ok('t', 'add', 'write the README')
        self.assertIn('First forward OOM', self.ok('t', 'claim', 'T1'))      # case does not matter
        self.assertNotIn('First forward OOM', self.ok('t', 'claim', 'T2'))
        eid = self.ok('e', 'new', 'probe').split()[0]
        design = self.edir(eid) / 'design.md'
        design.write_text(design.read_text(encoding='utf-8') + 'Model: Qwen3-Omni\n', encoding='utf-8')
        self.assertIn('First forward OOM', self.ok('e', 'start', eid))

    def test_task_gets_the_kind_of_the_evidence_it_serves(self):
        self.memo('lean.md', f'Lean\n\n## Build <!-- when: t.claim:proof -->\n- **Run lake build first**: {D}\n')
        self.ok('e', 'new', 'pf', '--kind', 'proof', '--claims', 'C1')
        self.ok('t', 'add', 'check the proof', '--serves', 'E1')
        self.ok('t', 'add', 'tidy up')
        self.assertIn('Run lake build first', self.ok('t', 'claim', 'T1'))
        self.assertNotIn('Run lake build first', self.ok('t', 'claim', 'T2'))

    def test_fail_moment_for_tasks_and_stopped_evidence(self):
        self.memo('runs.md', f'Runs\n\n## When a run fails <!-- when: fail -->\n- **Look for your own old process**: {D}\n')
        self.ok('t', 'add', 'x')
        out = self.ok('t', 'done', 'T1', '--fail', '--note', 'OOM')
        self.assertIn('Look for your own old process', out)
        self.assertIn('with source T1', out)
        eid = self.ok('e', 'new', 'probe').split()[0]
        out = self.ok('e', 'close', eid, '--status', 'stopped', '--reason', 'quota')
        self.assertIn('Look for your own old process', out)
        self.assertIn(f'with source {eid}', out)
        self.ok('t', 'add', 'y')
        self.assertNotIn('Look for your own', self.ok('t', 'done', 'T2'))

    def test_close_and_done_moments(self):
        self.memo('wrap.md', f'Wrapping up\n\n## Wrap up <!-- when: e.close t.done -->\n- **Count rows first**: {D}\n')
        self.ok('t', 'add', 'x')
        self.assertIn('Count rows first', self.ok('t', 'done', 'T1'))
        eid = self.ok('e', 'new', 'probe').split()[0]
        self.write_result(eid)
        self.assertIn('Count rows first', self.ok('e', 'close', eid, '--status', 'done'))

    def test_brief_lists_memory_pushes_and_recent_changes(self):
        self.git_init()
        self.memo('team.md', 'How we work with the PI\n\n## Every session <!-- when: brief -->\n'
                             f'- **Ask before using more than two GPUs**: {D}\n')
        out = self.ok('brief')
        self.assertIn('team.md — How we work with the PI', out)
        self.assertIn('Ask before using more than two GPUs', out)
        self.assertIn('not committed: .qcet-memory/team.md', out)
        self.commit()
        out = self.ok('brief')
        self.assertIn('Changed in the last 48 h', out)
        self.assertNotIn('not committed', out)

    def test_brief_word_filter_follows_open_work(self):
        self.memo('lean.md', f'Lean\n\n## Lean <!-- when: brief | if: Lean -->\n- **Lean checks run on the server**: {D}\n')
        self.assertNotIn('Lean checks run', self.ok('brief'))
        self.ok('t', 'add', 'set up Lean 4')
        self.assertIn('Lean checks run', self.ok('brief'))
        self.ok('t', 'done', 'T1')
        self.assertNotIn('Lean checks run', self.ok('brief'))

    def test_m_list_and_show(self):
        self.memo('lean.md', 'Lean notes\n\n## Proofs <!-- when: e.new:proof | if: Mathlib -->\n'
                             f'- **Pin the Mathlib version**: names move between versions, {D}\n')
        out = self.ok('m')
        self.assertIn('lean.md — Lean notes', out)
        self.assertIn('Proofs (1 entry; when: e.new:proof | if: Mathlib)', out)
        self.assertIn('Format:', out)
        out = self.ok('m', 'show', 'e.new')                      # without --for: everything for the moment
        self.assertIn('lean.md › Proofs  (when: e.new:proof | if: Mathlib)', out)
        self.ok('e', 'new', 'pf', '--kind', 'proof', '--claims', 'C1')
        self.assertEqual(self.ok('m', 'show', 'e.new', '--for', 'E1'), 'nothing is pushed at e.new for E1')
        design = self.edir('E1') / 'design.md'
        design.write_text(design.read_text(encoding='utf-8') + 'Uses Mathlib.\n', encoding='utf-8')
        self.assertIn('names move between versions', self.ok('m', 'show', 'e.new', '--for', 'E1', '--full'))
        self.refused('m', 'show', 'e.begin', contains='unknown moment')
        self.refused('m', 'show', 'brief', '--for', 'E1', contains='drop --for')

    def test_agents_seeds_memory_when_missing(self):
        (self.root / '.qcet-memory').rmdir()
        self.assertIn('no .qcet-memory/ yet', self.ok('m'))
        self.assertIn('created .qcet-memory/qcet-tutorial.md', self.ok('agents'))
        self.assertIn('qcet-tutorial.md — How memory works here', self.ok('m'))


if __name__ == '__main__':
    unittest.main()
