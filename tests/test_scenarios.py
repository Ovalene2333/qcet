"""Typical projects walked through end to end. Each test reads as a small story of how qcet is meant to be used.

  math         derive and compute at explore level; computation confirms only bounded claims
  proof        checked like a test: the criteria name the command; this project asks a human to review
  ML           design at E level, run on GPUs at T level; a crashed job suspends its evidence until redone
  bug fix      dev mode: reproduce, state the cause, confirm with a regression test
  literature   "nobody has done X" is a bounded claim; one found paper contests it
  parking      a task put aside drops out of the ready list
  memory       a lesson written after one agent's failure reaches the next agent when it applies
  many agents  concurrent commands must not corrupt the event stream
"""
import os
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_qcet import Base, qcet  # noqa: E402

SCRIPT = str(Path(qcet.__file__).resolve())


class Scenarios(Base):
    def setUp(self):
        super().setUp()
        self.git_init()

    def explore(self, slug, result='looked around'):
        eid = self.ok('e', 'new', slug).split()[0]
        (self.edir(eid) / 'result.md').write_text(f'## Result\n{result}\n', encoding='utf-8')
        self.ok('e', 'close', eid, '--status', 'done')
        return eid

    def start_confirm(self, slug, claims, criteria, kind='experiment'):
        eid = self.ok('e', 'new', slug, '--level', 'confirm', '--kind', kind, '--claims', claims).split()[0]
        self.set_criteria(eid, criteria)
        self.commit()
        self.ok('e', 'start', eid)
        return eid

    def test_math(self):
        self.ok('q', 'add', 'For which n does n divide 2^n + 1?')
        e1 = self.explore('small_survey', 'solutions below 10^4: 1, 3, 9, 27, 81, 171, ...')
        self.ok('c', 'add', 'Q1', 'every solution n > 1 is divisible by 3', '--from', e1)
        e2 = self.start_confirm('to_1e6', 'C1', 'all n <= 10^6; support iff every solution > 1 is divisible by 3',
                                kind='computation')
        self.write_result(e2)
        self.ok('e', 'close', e2, '--status', 'done', '--verdict', 'C1=support')
        self.assertEqual(self.tier('C1'), 'hint')            # finitely many cases, unbounded claim
        self.ok('c', 'edit', 'C1', 'every solution 1 < n <= 10^6 is divisible by 3', '--bounded')
        self.ok('c', 'accept', 'C1', e2)
        self.assertEqual(self.tier('C1'), 'confirmed')       # the bounded statement is what was computed

    def test_a_proof_is_checked_like_a_test(self):
        self.set_config(review={'proof': 'human'})            # this project wants a human to read each statement
        self.ok('q', 'add', 'Does 3^k divide 2^(3^k) + 1 for every k?')
        self.ok('c', 'add', 'Q1', 'for every k >= 0, 3^k divides 2^(3^k) + 1')
        e1 = self.start_confirm('lean', 'C1', '`lake env lean Pow3.lean` exits 0 and `#print axioms pow3_dvd` lists '
                                              'only propext, Classical.choice and Quot.sound', kind='proof')
        self.write_result(e1, sources=('Pow3.lean', 'lean-output.txt'))   # the agent ran Lean and kept the output
        out = self.ok('e', 'close', e1, '--status', 'done', '--verdict', 'C1=support')
        self.assertIn('counts once a human runs `c review`', out)
        self.assertEqual(self.tier('C1'), 'unreviewed')
        with mock.patch.dict(os.environ, {'QCET_HUMAN': '1'}):
            self.ok('c', 'review', 'C1', e1, 'ok', 'the Lean statement says what C1 says; Nat, no casts')
        self.assertEqual(self.tier('C1'), 'confirmed')

    def test_ml_with_a_crashed_job(self):
        self.ok('q', 'add', 'Does warmup help?')
        self.ok('c', 'add', 'Q1', 'warmup raises val accuracy by >= 1 point')
        e1 = self.start_confirm('warmup', 'C1', '3 seeds on the held-out split; support iff mean gain >= 1 point')
        self.ok('t', 'add', 'train 3 seeds', '--serves', e1, '--done-when', 'three checkpoints and eval json')
        self.ok('t', 'claim', 'T1', '--who', 'gpu-worker-0')
        out = self.ok('t', 'done', 'T1', '--fail', '--note', 'CUDA OOM')
        self.assertIn(f'{e1} suspended', out)                 # not stopped: same evidence, criteria still frozen
        self.write_result(e1)
        self.refused('e', 'close', e1, '--status', 'done', '--verdict', 'C1=support', contains='suspended')
        self.ok('t', 'note', 'T1', 'CUDA OOM; retry with batch 32')
        self.ok('t', 'open', 'T1')
        self.ok('t', 'claim', 'T1', '--who', 'gpu-worker-1')
        self.ok('t', 'done', 'T1')
        self.ok('e', 'close', e1, '--status', 'done', '--verdict', 'C1=support')
        self.assertEqual(self.tier('C1'), 'confirmed')
        self.ok('c', 'add', 'Q1', 'warmup also helps at 10x scale')
        e2 = self.start_confirm('warmup_big', 'C2', 'one run at 10x; support iff gain >= 1 point')
        self.ok('e', 'close', e2, '--status', 'stopped', '--reason', 'cluster quota ran out')
        self.assertEqual(self.tier('C2'), 'untested')        # engineering failure is not a negative result

    def test_bug_fix_in_dev_mode(self):
        cfg = self.root / '.qcet' / 'config.json'
        cfg.write_text(cfg.read_text(encoding='utf-8').replace('"research"', '"dev"'), encoding='utf-8')
        self.ok('q', 'add', 'Why does export crash on empty input?')
        e1 = self.explore('repro', 'ZeroDivisionError in avg()')
        self.ok('c', 'add', 'Q1', 'the crash comes from avg() dividing by zero', '--from', e1)
        e2 = self.start_confirm('regression', 'C1', 'test_empty_export fails before the fix and passes after')
        self.ok('t', 'add', 'guard avg() against empty input', '--serves', e2)
        self.ok('t', 'done', 'T1')
        self.write_result(e2)
        self.ok('e', 'close', e2, '--status', 'done', '--verdict', 'C1=support')
        self.assertIn('[accepted]', self.ok('brief'))

    def test_literature_no_prior_work(self):
        self.ok('q', 'add', 'Has anyone measured X?')
        self.ok('c', 'add', 'Q1', 'no paper before 2026-11 in arXiv or the ACL Anthology measures X', '--bounded')
        e1 = self.start_confirm('search', 'C1', 'queries "X", "X measurement"; support iff no hit measures X',
                                kind='computation')
        self.write_result(e1)
        self.ok('e', 'close', e1, '--status', 'done', '--verdict', 'C1=against')
        self.assertEqual(self.tier('C1'), 'contested')       # one hit is enough
        self.ok('c', 'edit', 'C1', 'no paper before 2026-11 measures X on audio', '--bounded')
        self.assertEqual(self.tier('C1'), 'untested')        # the narrowed claim needs its own search

    def test_parking(self):
        self.ok('t', 'add', 'set up Lean 4 + Mathlib')
        self.ok('t', 'park', 'T1', 'not now')
        self.assertEqual(self.ok('t', 'ready'), 'no ready tasks')
        self.refused('t', 'claim', 'T1', contains='parked')
        self.ok('t', 'open', 'T1')
        self.assertEqual(self.ok('t', 'ready'), 'T1 set up Lean 4 + Mathlib')

    def test_a_lesson_from_one_agent_reaches_the_next(self):
        self.ok('t', 'add', 'train the baseline on GPU 0')
        self.ok('t', 'claim', 'T1', '--who', 'agent-a')
        out = self.ok('t', 'done', 'T1', '--fail', '--note', 'CUDA OOM: an old process of ours held the card')
        self.assertIn('with source T1', out)                  # the tool asks for the lesson at the failure
        (self.root / '.qcet-memory' / 'gpu.md').write_text(
            'GPU use on the shared server\n\n'
            '## Before using a GPU <!-- when: t.claim e.start | if: GPU CUDA -->\n'
            '- **Look for an old process of ours on the card first**: an OOM at load time was our own leftover '
            'job, T1\n', encoding='utf-8')
        self.assertEqual(qcet.check(self.root), [])
        self.ok('t', 'add', 'train the baseline on GPU 1, batch 32')
        out = self.ok('t', 'claim', 'T2', '--who', 'agent-b')
        self.assertIn('Look for an old process of ours on the card first', out)
        self.ok('t', 'add', 'write the related-work paragraph')
        self.assertNotIn('old process', self.ok('t', 'claim', 'T3'))   # not about GPUs: not pushed

    def test_duplicate_section_refused(self):
        self.ok('q', 'add', 'q')
        self.ok('c', 'add', 'Q1', 'c')
        eid = self.ok('e', 'new', 'dup', '--level', 'confirm', '--claims', 'C1').split()[0]
        design = self.edir(eid) / 'design.md'
        design.write_text(design.read_text(encoding='utf-8') + '\n## Criteria\nappended a second time\n', encoding='utf-8')
        self.commit()
        self.refused('e', 'start', eid, contains='two `## Criteria` sections')


class ManyAgents(Base):
    def test_concurrent_commands_keep_the_stream_intact(self):
        def add(i):
            return subprocess.run([sys.executable, SCRIPT, 't', 'add', f'parallel {i}'], cwd=self.root,
                                  capture_output=True, encoding='utf-8', errors='replace')

        with ThreadPoolExecutor(max_workers=16) as pool:
            runs = list(pool.map(add, range(30)))
        self.assertEqual([r.returncode for r in runs], [0] * 30, ''.join(r.stderr for r in runs))
        st = qcet.load(self.root)
        self.assertEqual(len(st.T), 30)
        self.assertEqual(qcet.check(self.root), [])
        self.assertTrue((self.root / '.qcet' / 'lock').is_file())
        with qcet.locked(self.root):
            pass


if __name__ == '__main__':
    unittest.main()
