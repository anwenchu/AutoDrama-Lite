"""Local timing checks. No media generation, network, or encoding."""
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/nc-drama/scripts'))
import budget
import check
import quality
import workflow
import grok
import source_cut
import timing


class ApiTimelineTests(unittest.TestCase):
    def setUp(self):
        self.config = dict(api_seconds=10, target_seconds=26, fps=24, audio_mode='native')
        self.dynamic = dict(self.config, duration_mode='dynamic', api_seconds=15,
                            max_shot_seconds=15, ratio='9:16', width=720, height=1280)
        self.shots = [dict(id=f'S{i}', seconds=10, beat_refs=[f'B00{i}']) for i in range(1, 4)]
        self.shots[-1]['edit'] = {'in': 2, 'out': 8}

    def test_fixed_requests_with_short_tail_and_variable_setting(self):
        timing.validate_api_timeline(self.config, self.shots)
        plan = source_cut.plan(None, self.config, dict(shots=self.shots), [])
        self.assertEqual([r['frame_count'] for r in plan['clips']], [240, 240, 144])
        timing.validate_api_timeline(dict(api_seconds=7, target_seconds=14), [dict(seconds=7)]*2)
        timing.validate_api_timeline(dict(self.config, target_seconds=6), self.shots[-1:])

    def test_independent_edits_round_down_per_shot_and_keep_api_cost_basis(self):
        windows = [(0, 4.5), (3, 4.8), (4, 7.2), (5, 6.5)]
        shots = [dict(id=f'S{i}', seconds=10, beat_refs=[f'B00{i}'], edit={'in': a, 'out': b},
                      prompt='灯亮起', purpose='揭示', visual='走廊', action='开灯',
                      camera='全景', start_state='黑暗', end_state='灯亮')
                 for i,(a,b) in enumerate(windows, 1)]
        p = dict(self.config, target_seconds=11., max_shot_seconds=10, width=720, height=1280, ratio='9:16')
        data = dict(shots=shots, required_beats=[s['beat_refs'][0] for s in shots])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'script.md').write_text(' '.join(data['required_beats']), encoding='utf-8')
            data['script_sha256'] = check.file_hash(root/'script.md')
            self.assertEqual(check.validate(root, p, data), [])
        plan = source_cut.plan(None, p, data, [])
        self.assertEqual([r['frame_count'] for r in plan['clips']], [108, 43, 76, 36])
        self.assertEqual(plan['timeline_duration'], 263/24)
        self.assertEqual(plan['target_delta_frames'], -1)
        self.assertEqual(workflow._mix_windows(dict(p, audio_mode='external'), data)['S4'], [227,263])
        bodies = [grok.build_body(None, p, s, {'model':'offline'}) for s in shots]
        self.assertEqual([b['duration'] for b in bodies], [10]*4)
        shots[0]['edit']['out'] = 1.8
        timing.validate_api_timeline(dict(p, target_seconds=8.3), shots)
        timing.validate_api_timeline({}, shots)  # Legacy variable-length edit.

    def test_dynamic_bills_the_per_shot_request_and_edits_only_retained_frames(self):
        p = dict(self.dynamic, target_seconds=16.05)
        windows = [(1, 0, 1), (5, .25, 2.05), (15, 1, 14.25)]
        shots = [dict(s, seconds=seconds, edit={'in': a, 'out': b}, prompt='灯亮起', purpose='揭示',
                      visual='走廊', action='开灯', camera='全景', start_state='黑暗', end_state='灯亮')
                 for s, (seconds, a, b) in zip(self.shots, windows)]
        data = dict(shots=shots, required_beats=[s['beat_refs'][0] for s in shots])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'script.md').write_text(' '.join(data['required_beats']), encoding='utf-8')
            data['script_sha256'] = check.file_hash(root/'script.md')
            self.assertEqual(check.validate(root, p, data), [])
        pricing = dict(verified_at=datetime.now(timezone.utc).date().isoformat(),
                       video={'offline': {'720p': '.03'}}, video_image_input='.01')
        cfg = dict(kind='grok', model='offline', resolution='720p', pricing=pricing)
        bodies = [grok.build_body(None, p, s, cfg) for s in shots]
        self.assertEqual([body['duration'] for body in bodies], [1, 5, 15])
        self.assertTrue(all(body['generate_audio'] for body in bodies))
        cost = sum(budget.quote(cfg, 'video', dict(body, image=True)) for body in bodies)
        self.assertEqual(cost, Decimal('.66'))
        plan = source_cut.plan(None, p, data, [])
        self.assertEqual([r['frame_count'] for r in plan['clips']], [24, 43, 318])
        self.assertEqual(plan['timeline_duration'], 385/24)
        self.assertEqual(workflow._mix_windows(dict(p, audio_mode='external'), data)['S3'], [67, 385])

    def test_dynamic_duration_policy_is_explicit_and_validated_before_transport(self):
        for value in (True, 0, 1.5, 5., 16, '4', None):
            with self.subTest(seconds=value), self.assertRaises(ValueError):
                timing.validate_api_length(self.dynamic, dict(seconds=value))
        for override in (dict(duration_mode='typo'), dict(api_seconds=None), dict(api_seconds=10),
                         dict(max_shot_seconds=10), dict(max_shot_seconds=None)):
            with self.subTest(override=override), self.assertRaises(ValueError):
                timing.validate_api_timeline(dict(self.dynamic, target_seconds=5, **override), [dict(seconds=5)])
        with self.assertRaisesRegex(ValueError, '每条 API 原片'):
            timing.validate_api_length(dict(self.dynamic, duration_mode='fixed'), dict(seconds=5))
        with self.assertRaisesRegex(ValueError, '超出可用原片'):
            grok.build_body(None, self.dynamic, dict(seconds=5, edit={'in':1, 'out':5.01}), {})

    def test_dynamic_does_not_cut_native_audio_or_action_in_rounding(self):
        shot = dict(id='S', seconds=3, edit={'in':1, 'out':2.8}, prompt='甲说“开门”')
        line = dict(text='开门', speaker='甲', at=1.1, until=2.79)
        shot['dialogue'] = [line]
        self.assertIn('brief_dialogue_shot', {r['code'] for r in quality.prompt_diagnostics(self.dynamic, shot)})
        line['until'] = 2.8
        with self.assertRaisesRegex(ValueError, '对白'):
            grok.build_body(None, self.dynamic, shot, {})
        shot['dialogue'] = []
        shot['execution'] = {'cues': [dict(at=1.1, until=2.8)]}
        with self.assertRaisesRegex(ValueError, '动作'):
            grok.build_body(None, self.dynamic, shot, {})

    def test_invalid_windows_fail_before_transport(self):
        for edit in ({'in':1}, {'in':1,'out':10.1}, {'out':.01}, {'out':float('nan')}, {'out':0}):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                grok.build_body(None, self.config, dict(id='S',seconds=10,edit=edit), {})

    def test_action_dialogue_and_speech_must_fit_after_rounding(self):
        p = dict(self.config, target_seconds=1.8)
        shot = dict(id='S', seconds=10, edit={'in':3, 'out':4.8}, prompt='甲说“开门”')
        line = dict(text='开门', speaker='甲', at=3.1, until=4.79)
        shot['dialogue'] = [line]
        timing.validate_api_timeline(p, [shot])
        self.assertIn('brief_dialogue_shot', {r['code'] for r in quality.prompt_diagnostics(p, shot)})
        line['until'] = 4.8
        with self.assertRaisesRegex(ValueError, '对白'):
            timing.validate_api_timeline(p, [shot])
        self.assertEqual(quality.prompt_diagnostics(p, shot)[0]['severity'], 'blocker')
        shot['dialogue'] = []
        with self.assertRaisesRegex(ValueError, '动作'):
            timing.validate_api_timeline(p, [dict(shot, execution={'cues':[dict(at=4, until=4.8)]})])
        with self.assertRaisesRegex(ValueError, '旁白'):
            timing.voice_segments(dict(p, audio_mode='narration'), shot, [], 1.6)
        with self.assertRaisesRegex(ValueError, '对白'):
            timing.validate_api_timeline(dict(p, audio_mode='external'), [dict(shot, dialogue=[line])])
        line.update(at=.1, until=1.75)
        timing.validate_api_timeline(dict(p, audio_mode='external'), [dict(shot, dialogue=[line])])

    def test_wrong_request_and_mismatched_target_fail_before_transport(self):
        with self.assertRaisesRegex(ValueError, '每条 API 原片'):
            grok.build_body(None, self.config, dict(id='S3', seconds=6), {})
        with self.assertRaisesRegex(ValueError, '登记时长'):
            timing.validate_api_timeline(dict(self.config, target_seconds=27), self.shots)

    def test_narration_does_not_extend_api_clips_or_overrun_a_short_tail(self):
        from unittest.mock import patch
        import speech
        for policy in (dict(api_seconds=3, max_shot_seconds=3), self.dynamic):
            with self.subTest(mode=policy.get('duration_mode', 'fixed')):
                p = dict(policy, target_seconds=2, story_mode='narrated', audio_mode='narration')
                shot = dict(id='S', seconds=3, narration='门开了。', edit={'out':2})
                with patch.object(speech, 'checked_speech', return_value={'duration':1.4}):
                    speech.generate(None, p, dict(shots=[shot]))
                with patch.object(speech, 'checked_speech', return_value={'duration':2.1}):
                    with self.assertRaisesRegex(OverflowError, '剪入窗口'):
                        speech.generate(None, p, dict(shots=[shot]))
                self.assertEqual(shot['seconds'], 3)

    def test_source_decisions_cannot_move_seconds_between_clips(self):
        row = {'in':0,'out':6,'source_sha256':'abc','reason':'核对窗口',
               'keep':[dict(start=1,end=2,action='转身')]}
        item = dict(sha256='abc')
        with self.assertRaisesRegex(ValueError, '保留登记时长'):
            source_cut._apply(self.shots[0], item, row, self.config, 10, 10)
        self.assertEqual(source_cut._apply(self.shots[2], item, row, self.config, 10, 10), (0,144))
