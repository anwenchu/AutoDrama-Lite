"""Read-only scoped diagnostics on a temporary film. No model or renderer."""
import contextlib
import io
import json
import sys
import unittest
from unittest.mock import patch

import test_film_story as fixtures
import common
import quality


class ScopedQuality(unittest.TestCase):
    def setUp(self):
        fixtures.FilmStory.setUp(self)
        common.save(self.root/'project.json', self.p)
        self.first['prompt'] = '顾客紧张。' + self.first['prompt'] + '双手落下。'
        self.last['prompt'] += '捂耳。'
        # Neighbours are paper plans only. Their prompt, acting and sound are not due.
        before = dict(id='LEFT', end_state='顾客紧张')
        after = dict(id='RIGHT', start_state='捂耳')
        self.data['shots'] = [before, self.first, self.last, after]
        self.links = [{'from': a['id'], 'to': b['id'], 'type': 'continuous', 'match': a['end_state']}
                      for a, b in zip(self.data['shots'], self.data['shots'][1:])]
        self.save()

    def save(self):
        common.save(self.root/'shots.json', self.data)
        common.save(self.root/'workflow.json', dict(plan=dict(handoffs=self.links)))

    def cli(self, command, *options):
        output = io.StringIO()
        with patch.object(sys, 'argv', ['quality.py', command, str(self.root), *options]), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            quality.main()
        return output.getvalue()

    def snapshot(self):
        return {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

    def test_only_refined_shots_are_checked_without_writes(self):
        before = self.snapshot()
        text = self.cli('validate', '--stage', 'director', '--shots', 'S1', 'S2')
        self.assertIn('不代表全片通过', text)
        report = json.loads(self.cli('audit-prompts', '--shots', 'S1', 'S2'))
        self.assertTrue(report['scope']['diagnostic_only'])
        self.assertEqual([s['id'] for s in report['shots']], ['S1', 'S2'])
        self.assertEqual([(c['from'], c['to']) for c in report['cuts']],
                         [('LEFT', 'S1'), ('S1', 'S2'), ('S2', 'RIGHT')])
        self.assertEqual(report['cuts'][0]['end_state'], '顾客紧张')
        self.assertEqual(report['cuts'][-1]['start_state'], '捂耳')
        self.assertFalse([f for f in report['findings'] if f['severity'] == 'blocker'])
        self.assertEqual(self.snapshot(), before)
        with self.assertRaisesRegex(ValueError, 'LEFT'):
            self.cli('validate', '--stage', 'director')
        self.assertNotIn('scope', json.loads(self.cli('audit-prompts')))

    def test_real_neighbours_and_selected_prompts_are_required(self):
        self.assertIn('S1', self.cli('validate', '--stage', 'director', '--shots', 'S1'))
        for index, field in ((0, 'end_state'), (-1, 'start_state')):
            with self.subTest(index=index):
                edge = self.links.pop(index)
                self.save()
                with self.assertRaisesRegex(ValueError, 'handoffs'):
                    self.cli('audit-prompts', '--shots', 'S1', 'S2')
                self.links.insert(0 if index == 0 else len(self.links), edge)
                neighbour = self.data['shots'][index]
                neighbour[field] = '不一致'
                self.save()
                with self.assertRaisesRegex(ValueError, field):
                    self.cli('validate', '--stage', 'director', '--shots', 'S1', 'S2')
                del neighbour[field]
        self.first['prompt'] = self.first['prompt'].replace('顾客紧张。', '')
        self.save()
        report = json.loads(self.cli('audit-prompts', '--shots', 'S1', 'S2'))
        self.assertIn('continuity', [f['code'] for f in report['findings']])
        with self.assertRaisesRegex(ValueError, 'LEFT→S1'):
            self.cli('validate', '--stage', 'director', '--shots', 'S1', 'S2')

    def test_global_creative_still_covers_other_beats(self):
        self.creative['beats'].pop()
        common.save(self.root/'creative.json', self.creative)
        with self.assertRaisesRegex(ValueError, '完整覆盖'):
            self.cli('validate', '--stage', 'director', '--shots', 'S1')
        report = json.loads(self.cli('audit-prompts', '--shots', 'S1'))
        self.assertTrue(any(f['severity'] == 'blocker' and '完整覆盖' in f['evidence']
                            for f in report['findings']))

    def test_invalid_selection_or_command_cannot_create_a_receipt(self):
        before = self.snapshot()
        for ids in [('S2', 'S1'), ('S1', 'S1'), ('LEFT', 'S2'), ('S1', 'MISSING'), ('MISSING',)]:
            with self.subTest(ids=ids), self.assertRaisesRegex(ValueError, '--shots'):
                self.cli('audit-prompts', '--shots', *ids)
        for command in ['assess', 'binding', 'compile', 'enable', 'metrics', 'validate']:
            with self.subTest(command=command), self.assertRaises(SystemExit):
                self.cli(command, '--shots', 'S1')
        with self.assertRaises(SystemExit):
            self.cli('validate', '--stage', 'script', '--shots', 'S1')
        with self.assertRaises(SystemExit):
            self.cli('audit-prompts', '--shots')
        self.assertEqual(self.snapshot(), before)
