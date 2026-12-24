"""Offline case study: the same gesture means something different later."""
import copy
import unittest
import test_film_story as fixtures
import audience
import common
import film_story
import quality
import source_cut


class SceneCraftTests(unittest.TestCase):
    def setUp(self):
        self.f = f = fixtures.FilmStory()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.pair = dict(setup='B001', payoff='B004', setup_cue='捂住双耳',
                         payoff_cue='重新捂住双耳', change='这次怕的是师傅不熟练')
        f.story['callbacks'] = [self.pair]
        self.save()

    def save(self):
        common.save(self.f.root/'creative.json', self.f.creative)

    def audit(self, shots=None):
        f = self.f
        return quality.audit_prompts(f.root, f.p, f.data if shots is None else dict(shots=shots))

    def test_line_spacing_and_literal_directions_use_the_actual_body(self):
        f = self.f
        before = self.audit()['screen_plan']['exchanges']
        self.assertFalse(before[0]['delivery_literal_in_prompt'])
        f.first['prompt'] = '像问家常。' + f.first['prompt']
        f.last['dialogue'][0]['delivery_notes'] = '我也是'
        first, second = self.audit()['screen_plan']['exchanges']
        self.assertTrue(first['delivery_literal_in_prompt'])
        self.assertFalse(second['delivery_literal_in_prompt'])
        self.assertEqual((first['gap_to_next'], second['scope_at'], second['gap_to_next']), (2.6,3.5,None))
        self.assertIsNone(self.audit([f.first])['screen_plan']['exchanges'][0]['gap_to_next'])
        f.p['audio_mode'] = 'external'
        self.assertIsNone(self.audit()['screen_plan']['exchanges'][0]['delivery_literal_in_prompt'])

    def test_turns_include_cutaways_overlaps_and_frame_rounding(self):
        f = self.f
        f.p['fps'] = 24
        f.first['edit'] = {'in':.08, 'out':2.98}
        f.last['dialogue'].append(dict(f.last['dialogue'][0], at=1.2, until=2.6, speaker='C2'))
        shots = [f.first, dict(id='silent', seconds=1), f.last]
        a, b, c = film_story.exchanges(f.p, shots)
        self.assertEqual((a['scope_until'], b['scope_at']), (.82, 69/24 + 1.5))
        self.assertEqual((a['gap_to_next'], b['gap_to_next']), (3.555,-.3))
        self.assertIsNone(c['gap_to_next'])

    def test_coverage_is_a_paper_comparison_only(self):
        f = self.f
        original = f.request(f.last)
        f.last.update(camera='近景固定')
        f.last['cinema'].update(camera_motivation='看清耳边动作', cut_motivation='顾客再次捂耳后切')
        f.last['performance'][1].update(trigger='听见师傅的回答', emotion_from='放松', emotion_to='紧张')
        f.last['sound'].update(music='不进入', silence='等顾客反应', bridge='隔壁吹风机声')
        before = copy.deepcopy(f.data)
        report = self.audit()
        self.assertEqual(report['findings'], [])
        first, last = report['screen_plan']['coverage']
        self.assertEqual((first['shot'], last['shot'], last['basis']), ('S1', 'S2', 'paper_plan'))
        self.assertEqual((first['camera'], last['camera']), ('双人中景', '近景固定'))
        self.assertEqual(last['visual'], f.last['visual'])
        for key in ('scene', 'focus', 'staging', 'dramatic_change', 'camera_motivation', 'cut_motivation', 'reaction_time'):
            self.assertEqual(last[key], f.last['cinema'][key])
        self.assertEqual(last['performance'][1], dict(character='C2', trigger='听见师傅的回答',
                         emotion_from='放松', emotion_to='紧张', behavior='重新捂住双耳'))
        self.assertEqual(last['sound'], f.last['sound'])
        self.assertNotIn('dialogue', last)
        self.assertNotIn('prompt', last)
        scoped, = self.audit([f.last])['screen_plan']['coverage']
        self.assertEqual(scoped, dict(last, scope_frames=dict(fps=f.p['fps'], start=0, end_exclusive=4*f.p['fps'])))
        self.assertEqual(f.data, before)
        self.assertEqual(f.request(f.last), original)
        del f.p['film_review']
        self.assertNotIn('screen_plan', self.audit())

    def test_coverage_uses_render_frames_and_stops_guessing_after_a_bad_cut(self):
        f = self.f
        f.p['fps'] = 24
        f.first['edit'] = {'in':.08, 'out':2.98}
        first, last = self.audit()['screen_plan']['coverage']
        self.assertEqual(first['scope_frames'], dict(fps=24, start=0, end_exclusive=69))
        self.assertEqual(last['scope_frames'], dict(fps=24, start=69, end_exclusive=165))
        f.first['edit']['out'] = .08
        self.assertEqual([x['scope_frames'] for x in film_story.coverage(f.p, f.data['shots'])], [None, None])

    def test_coverage_includes_quiet_shots_without_callbacks_or_actors(self):
        f = self.f
        del f.story['callbacks']
        self.save()
        f.first.update(prompt='空椅子。', dialogue=[], performance=[], characters=[], visual='空椅子',
                       start_state='静', end_state='静', camera='固定全景')
        f.first['cinema'].update(focus='空椅子', reveal=dict(hook='空椅子'))
        f.first['execution'].update(cues=[], hold='空椅子')
        f.first.pop('sound')
        report = self.audit([f.first])
        self.assertEqual(report['findings'], [])
        plan = report['screen_plan']
        self.assertNotIn('callbacks', plan)
        self.assertEqual(plan['exchanges'], [])
        row, = plan['coverage']
        self.assertEqual((row['shot'], row['focus'], row['performance'], row['sound']), ('S1', '空椅子', [], {}))

    def test_real_request_and_preview_are_separate_from_private_plan(self):
        f = self.f
        audit = self.audit()
        self.assertFalse(audit['findings'])
        plan = audit['screen_plan']
        self.assertEqual(plan['callbacks'], source_cut.callback_snapshot(f.root, f.p, f.data)['callback_plan'])
        pair, = plan['callbacks']
        self.assertEqual((pair['setup']['shot'], pair['payoff']['at']), ('S1', 2))
        self.assertNotIn(self.pair['change'], f.request(f.last)['prompt'])
        f.last['edit'] = {'in': .5, 'out': 3.5}
        plan = self.audit()['screen_plan']
        self.assertEqual(plan['callbacks'][0]['payoff']['at'], 1.5)
        line = plan['exchanges'][-1]
        self.assertEqual((line['speaker'], line['others'], line['to_cut']), ('C1', {'C2':'重新捂住双耳'}, 2))
        self.assertEqual(line['overlapping_actions'], [])
        f.last['execution']['cues'][0]['at'] = 1.25
        f.last['execution']['cues'][0]['until'] = 2.2
        self.assertEqual(self.audit()['screen_plan']['exchanges'][-1]['overlapping_actions'], ['顾客重新捂住双耳'])

    def test_wrong_beat_and_notes_only_cannot_enter_request(self):
        f = self.f
        self.pair['payoff_cue'] = '顾客害怕'
        f.last['purpose'] = '顾客害怕'
        self.save()
        with self.assertRaisesRegex(ValueError, '跨场呼应 B004'):
            f.request(f.last)
        self.assertIsNone(source_cut.callback_snapshot(f.root, f.p, f.data)['callback_plan'])
        self.assertTrue(any(x['severity']=='blocker' for x in self.audit()['findings']))
        # A single scoped check cannot require or approve the other scene.
        self.assertIsNone(self.audit([f.first])['screen_plan']['callbacks'][0]['payoff'])
        f.request(f.first)

    def test_listener_gesture_is_timed_without_claiming_it_is_a_response(self):
        f = self.f
        shot = f.last
        def locate():
            return film_story.exchanges(f.p, [shot])[0]['addressee_action']
        self.assertEqual(locate(), dict(at=2, until=3, phase='after', cue='顾客重新捂住双耳'))
        shot['edit'] = {'in':.5, 'out':4}
        f.p['audio_mode'] = 'external'
        shot['dialogue'][0].update(at=1, until=2)
        self.assertEqual(locate(), dict(at=1.5, until=2.5, phase='overlap', cue='顾客重新捂住双耳'))
        shot['dialogue'][0].update(at=2.5, until=3.5)
        self.assertEqual(locate()['phase'], 'before')
        shot['execution']['cues'].append(dict(at=3, until=3.5, cue='顾客重新捂住双耳'))
        self.assertIsNone(locate())
        shot['performance'][1].pop('behavior')
        self.assertIsNone(locate())

    def test_malformed_script_and_legacy(self):
        f = self.f
        for items in (None, {}, ['B001'], [{}], [self.pair, self.pair],
                      [dict(self.pair, change=' ')], [dict(self.pair, setup='B999')],
                      [dict(self.pair, payoff='B001')], [dict(self.pair, setup='B004', payoff='B002')]):
            with self.subTest(items=items), self.assertRaisesRegex(ValueError, 'callbacks'):
                film_story.validate_story(dict(f.story, callbacks=items), f.data['required_beats'])
        del f.p['film_review']
        self.assertNotIn('screen_plan', self.audit())
        self.assertEqual(source_cut.callback_snapshot(f.root, f.p, f.data), {})

    def test_split_partial_and_renumbered_beats(self):
        f = self.f
        shot = copy.deepcopy(f.first)
        shot.update(beat_refs=['B001'], beat_part=dict(index=1, count=2))
        shot['execution']['cues'] = []
        def bind(**kw):
            return film_story.validate_callbacks(f.p, f.story, [shot], **kw)[0]
        self.assertIsNone(bind()['setup'])
        other = dict(f.first, id='S1b', beat_refs=['B001'], beat_part=dict(index=2, count=2))
        self.assertIsNone(bind(board=[shot, other])['setup'])
        with self.assertRaisesRegex(ValueError, '跨场呼应'):
            bind(board=[shot, dict(other, execution={'cues':[]})])
        f.first['beat_refs'] = ['B011','B012']
        self.assertIsNone(source_cut.callback_snapshot(f.root,f.p,f.data)['callback_plan'])
        f.p = film_story.ReviewProject(f.p, {'S1':[f.first['beat_refs'], ['B001','B002']]})
        self.assertEqual(self.audit()['screen_plan']['callbacks'][0]['setup']['shot'], 'S1')
        self.assertEqual(f.first['beat_refs'], ['B011','B012'])

    def test_one_shot_two_events_and_ambiguous_or_clipped_cue(self):
        f = self.f
        pair = dict(self.pair, payoff='B002', payoff_cue='放下双手')
        def resolve(**updates):
            return film_story.validate_callbacks(f.p, dict(callbacks=[dict(pair, **updates)]),
                                                 [f.first], complete=True)[0]
        self.assertEqual(resolve()['payoff']['at'], 1.6)
        with self.assertRaisesRegex(ValueError, '先后'):
            resolve(payoff_cue='头一回')
        with self.assertRaisesRegex(ValueError, '先后'):
            resolve(payoff_cue='捂住双耳')
        with self.assertRaisesRegex(ValueError, '多处'):
            resolve(payoff_cue='双')
        f.first['edit'] = {'in':0, 'out':2.6}
        with self.assertRaisesRegex(ValueError, '剪入'):
            resolve()

    def test_sound_only_and_voice_schedules(self):
        f = self.f
        self.pair.update(setup_cue='理发店门铃', payoff_cue='我也是')
        f.first['prompt'] += '理发店门铃响。'
        f.first['sound']['foreground'] = '理发店门铃'
        self.save()
        pair = self.audit()['screen_plan']['callbacks'][0]
        self.assertEqual(pair['setup']['track'], 'sound')
        self.assertIsNone(pair['setup']['at'])
        self.assertEqual(pair['payoff']['track'], 'dialogue')
        f.first['edit'] = {'in':0, 'out':2.9}
        with self.assertRaisesRegex(ValueError, '跨场呼应'):
            f.request(f.first)

    def test_script_evidence_must_ground_both_ends(self):
        f = self.f
        self.pair.update(setup='B002', setup_cue='放下双手')
        self.save()
        checks = {key: dict(evidence=[dict(ref=ref, quote=quote, observation=key, misreading='他是熟手')])
                  for key, ref, quote in [('hook','B001','捂住双耳'), ('causal_escalation','B003','我也是'),
                                          ('emotional_payoff','B004','重新捂住双耳'), ('story_engagement','B003','我也是')]}
        report = dict(stage='script', verdict='pass', checks=checks)
        with self.assertRaisesRegex(audience.AudienceEvidenceError, 'B002'):
            audience.validate_audience(f.root, f.p, report)
        checks['story_engagement']['evidence'].append(dict(ref='B002', quote='放下双手', observation='他已经放下戒心'))
        audience.validate_audience(f.root, f.p, report)
