"""Offline first-view checks. No clients, generated media, reports or paid jobs."""
import copy
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'skills/nc-drama/scripts'))
import check
import common
import film_story
import grok
import quality
import review
from audience import AudienceEvidenceError, validate_audience


def line(text, at, until):
    return dict(speaker='C1', addressee='C2', text=text, at=at, until=until,
                intent='找共同点', delivery_notes='像问家常', listener_reaction='看对方的手')


class FilmStory(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        check.init(self.root)
        self.p = common.read(self.root/'project.json')
        self.p.update(target_seconds=7, style='日光',
                      characters=[dict(id='C1', name='理发师', voice='平声'),
                                  dict(id='C2', name='顾客', voice='低沉')])
        script = ('B001 理发师问“头一回？”顾客捂住双耳。\n'
                  'B002 顾客点头，放下双手。\nB003 理发师说“我也是。”\nB004 顾客重新捂住双耳。')
        (self.root/'script.md').write_text(script, encoding='utf-8')
        refs = ['B001', 'B002', 'B003', 'B004']
        self.story = dict.fromkeys(quality.STORY_FIELDS, '离线夹具')
        self.story.update(viewing_promise='看谁更怕这次理发', expectation='熟手要安慰第一次来的客人',
                          effect='冷喜剧，松口气后又替客人捏汗',
                          arc=dict(hook='B001', turn='B003', payoff='B004'))
        self.creative = dict(version=1, script_sha256=common.file_hash(self.root/'script.md'), story=self.story,
                             characters=[dict(dict.fromkeys(quality.CHARACTER_FIELDS, '人物'), id=c['id'])
                                         for c in self.p['characters']],
                             beats=[dict(dict.fromkeys(quality.BEAT_FIELDS, '节拍'), id=b) for b in refs])
        common.save(self.root/'creative.json', self.creative)
        self.first = dict(
            id='S1', beat_refs=refs[:2], seconds=3, purpose='师傅在安慰人', visual='顾客耳边的手',
            camera='双人中景', start_state='顾客紧张', end_state='双手落下', action='松手',
            characters=['C1', 'C2'], dialogue=[line('头一回？', .1, .9)],
            prompt='看顾客耳边的手。理发师侧头问“头一回？”顾客捂住双耳，点头，放下双手。',
            performance=[dict(dict.fromkeys(quality.ACTING_FIELDS, '表演'), character=who, behavior=behavior)
                         for who, behavior in [('C1', '侧头'), ('C2', '放下双手')]],
            cinema=dict(scene='理发店', dramatic_change='消除顾虑', staging='顾客在前', camera_motivation='同框',
                        cut_motivation='手落下', reaction_time='留出点头', screen_treatment='无屏幕',
                        focus='耳边的手', reveal=dict(hook='捂住双耳')),
            execution=dict(risk='low', strategy='固定', fallback='切近景', capability_evidence='离线数据',
                           cues=[dict(at=1, until=1.5, cue='顾客捂住双耳'), dict(at=1.6, until=2.8, cue='放下双手')]),
            sound=dict.fromkeys(quality.SOUND_FIELDS, '理发店'))
        self.last = copy.deepcopy(self.first)
        self.last.update(id='S2', beat_refs=refs[2:], seconds=4, start_state='双手落下', end_state='捂耳',
                         dialogue=[line('我也是。', .5, 1.5)],
                         prompt='双手落下。看顾客耳边的手。理发师侧头说“我也是。”顾客重新捂住双耳。')
        self.last['performance'][1]['behavior'] = '重新捂住双耳'
        self.last['cinema']['reveal'] = dict(turn='我也是', payoff='重新捂住双耳')
        self.last['execution']['cues'] = [dict(at=2, until=3, cue='顾客重新捂住双耳')]
        self.data = dict(required_beats=refs, script_sha256=self.creative['script_sha256'], shots=[self.first, self.last])
        common.save(self.root/'shots.json', self.data)

    def request(self, shot):
        return grok.build_body(self.root, self.p, shot, dict(model='offline-fixture'))

    def test_script_source_and_story_must_agree(self):
        checks = {key: dict(evidence=[dict(ref=ref, quote=quote, observation=key, misreading='以为是熟手')])
                  for key, ref, quote in [('hook','B001','捂住双耳'), ('causal_escalation','B003','我也是'),
                                          ('emotional_payoff','B004','重新捂住双耳'), ('story_engagement','B002','点头')]}
        report = dict(stage='script', verdict='pass', checks=checks)
        validate_audience(self.root, self.p, report)
        checks['causal_escalation']['evidence'][0].update(ref='B002', quote='放下双手')
        with self.assertRaisesRegex(AudienceEvidenceError, 'B003'):
            validate_audience(self.root, self.p, report)

    def test_story_rejects_missing_or_reversed_decisions(self):
        refs = self.data['required_beats']
        for replacement in (dict(expectation=''), dict(effect=self.story['viewing_promise']),
                            dict(arc=dict(hook='B003', turn='B002', payoff='B004')),
                            dict(arc=dict(hook='B001', turn='B999', payoff='B004'))):
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                film_story.validate_story(dict(self.story, **replacement), refs)

    def test_new_project_rehearses_without_leaking_contract_into_prompt(self):
        self.assertTrue(film_story.enabled(self.p))
        self.assertEqual(check.validate(self.root, self.p, self.data), [])
        report = quality.audit_prompts(self.root, self.p, self.data)
        self.assertEqual(report['findings'], [])
        self.assertEqual([(r['role'], r['shot'], r['at']) for r in report['screen_plan']['reveals']],
                         [('hook','S1',1), ('turn','S2',.5), ('payoff','S2',2)])
        request = self.request(self.last)
        self.assertEqual(request['prompt'], report['shots'][1]['prompt'])
        self.assertNotIn('reveal', request['prompt'])

    def test_shot_cannot_claim_another_beat_and_missing_turn_blocks_request(self):
        self.first['cinema']['reveal']['turn'] = '放下双手'
        with self.assertRaisesRegex(ValueError, '节拍不符'):
            self.request(self.first)
        self.last['cinema']['reveal'].pop('turn')
        with self.assertRaisesRegex(ValueError, 'reveal.turn'):
            self.request(self.last)
        audit = quality.audit_prompts(self.root, self.p, dict(shots=[self.last]))
        self.assertIn('story_arc', [x['code'] for x in audit['findings']])

    def test_listener_and_focus_only_in_notes_or_spoken_words_fail(self):
        self.last['performance'][1]['behavior'] = '我也是'
        with self.assertRaisesRegex(ValueError, 'C2'):
            self.request(self.last)
        self.first['cinema']['focus'] = '手里的梳子'
        self.first['cinema']['staging'] += '手里的梳子'
        with self.assertRaisesRegex(ValueError, 'focus'):
            self.request(self.first)

    def test_edit_clock_and_reveal_order(self):
        old = quality.binding(self.root, self.p, self.data, 'director')
        self.last['edit'] = {'in': .5, 'out': 3.5}
        self.assertNotEqual(old, quality.binding(self.root, self.p, self.data, 'director'))
        self.p['audio_mode'] = 'external'
        self.last['dialogue'][0].update(at=.1, until=1)
        self.assertFalse(self.request(self.last)['generate_audio'])
        events = film_story.validate_arc(self.p, self.story, [self.last])
        self.assertEqual([e['at'] for e in events], [.1, 1.5])
        self.last['cinema']['reveal'] = dict(turn='重新捂住双耳', payoff='我也是')
        with self.assertRaisesRegex(ValueError, '早于'):
            self.request(self.last)

    def test_retained_actions_are_required(self):
        self.last['edit'] = {'in': 0, 'out': 2.5}
        with self.assertRaisesRegex(ValueError, '截断'):
            self.request(self.last)
        self.last.pop('edit')
        self.last['cinema']['reveal']['payoff'] = '耳边的手'
        with self.assertRaisesRegex(ValueError, 'reveal.payoff'):
            self.request(self.last)

    def test_scope_and_split_do_not_invent_elsewhere_obligations(self):
        self.first.update(beat_refs=['B002'])
        self.first['cinema'].pop('reveal')
        quality.validate_direction(self.p, dict(shots=[self.first]), root=self.root)
        with self.assertRaisesRegex(ValueError, '全片'):
            quality.validate(self.root,self.p,dict(shots=[self.first]),'director',complete=True)
        self.first.update(beat_refs=['B001'], beat_part=dict(index=1,count=2))
        other = copy.deepcopy(self.first)
        other['id'] = 'S1b'
        other['beat_part']['index'] = 2
        board = [self.first, other]
        with self.assertRaisesRegex(ValueError, 'reveal.hook'):
            film_story.validate_arc(self.p, self.story, [self.first], board=board)
        other['cinema']['reveal'] = dict(hook='放下双手')
        self.assertEqual(film_story.validate_arc(self.p, self.story, [self.first], board=board), [])

    def test_quiet_still_and_sound_or_scheduled_voice_can_carry_story(self):
        self.first.update(beat_refs=['B001'], prompt='空椅子。门铃响。', dialogue=[], performance=[],
                          characters=[], visual='一把空椅子', start_state='静', end_state='静')
        self.first['cinema'].update(focus='空椅子', reveal=dict(hook='空椅子'))
        self.first['execution'].update(cues=[], hold='空椅子')
        self.request(self.first)
        self.first['cinema']['reveal']['hook'] = '门铃响'
        self.first['sound']['foreground'] = '门铃响'
        self.request(self.first)
        self.p.update(audio_mode='narration', story_mode='narrated')
        with self.assertRaisesRegex(ValueError, 'reveal.hook'):
            self.request(self.first)
        self.first.update(narration='门铃响', voice_schedule=[dict(text='门铃响', at=.7, until=1.5)])
        self.assertEqual(film_story.validate_arc(self.p, self.story, [self.first])[0]['at'], .7)

    def test_reframe_reopens_art_review_only_for_the_new_policy(self):
        def art(project):
            return review.stage_fingerprint(self.root, project, self.data, 'art')
        old = dict(self.p)
        old.pop('film_review')
        before, legacy = art(self.p), art(old)
        self.first['cinema']['focus'] = '耳朵'
        self.assertNotEqual(before, art(self.p))
        self.assertEqual(legacy, art(old))

    def test_one_beat_can_contain_the_whole_arc(self):
        story = dict(self.story, arc=dict.fromkeys(film_story.ROLES, 'B003'))
        film_story.validate_story(story, ['B003'])
        self.last.update(beat_refs=['B003'])
        self.last['cinema']['reveal']['hook'] = '我也是'
        self.assertEqual(len(film_story.validate_arc(self.p, story, [self.last], complete=True)), 3)

    def test_static_arc_invites_review_without_banning_a_quiet_shot(self):
        self.story['arc'] = dict.fromkeys(film_story.ROLES, 'B001')
        common.save(self.root/'creative.json', self.creative)
        self.first.update(beat_refs=['B001'], prompt='空椅子。门铃响。', dialogue=[], performance=[],
                          characters=[], visual='一把空椅子', start_state='静', end_state='静')
        self.first['cinema'].update(focus='空椅子', reveal=dict.fromkeys(film_story.ROLES, '空椅子'))
        self.first['execution'].update(cues=[], hold='空椅子')
        self.first['sound']['foreground'] = '门铃响'
        def audit():
            return quality.audit_prompts(self.root, self.p, dict(shots=[self.first]))['findings']
        self.assertEqual([(i['shot'], i['code'], i['severity']) for i in audit()],
                         [('S1', 'static_arc', 'warning')])
        self.request(self.first)
        self.first['cinema']['reveal']['turn'] = '门铃响'
        self.assertEqual(audit(), [])

    def test_unmarked_projects_keep_existing_rules(self):
        del self.p['film_review']
        self.first['cinema'].pop('focus')
        self.first['cinema'].pop('reveal')
        self.story.pop('arc')
        common.save(self.root/'creative.json', self.creative)
        self.assertEqual(check.validate(self.root, self.p, self.data), [])
        self.p['film_review'] = True
        with self.assertRaisesRegex(ValueError, 'film_review'):
            quality.enabled(self.p)
