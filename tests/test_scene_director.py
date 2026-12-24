"""Exercise native request assembly, without calling a provider."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

import grok
import quality
from scene_direction import render


class SceneDirectionTests(unittest.TestCase):
    def setUp(self):
        self.p = dict(creative_policy='enterprise-v1',creative_version=2, shot_design=1, continuous_takes=1, scene_direction=1,
            audio_mode='native', ratio='16:9', fps=24, characters=[
                dict(id='A', name='阿夏',voice='青年女声，普通话。后半场转哭腔。'),
                dict(id='B', name='老马',voice='中年男声，带气')])
        self.shot = dict(id='S',seconds=5,characters=['A'],visual='门缝边一只手，票在指间',
            camera='平视，固定机位', performance=[dict(character='A',subtext='想留住他',behavior='阿夏把票往袖口里收了一寸')],
            cinema=dict(focus='票在指间',cut_motivation='切到街上'),
            execution=dict(cues=[dict(at=.9,until=1.4,play='A',land=True),
                                 dict(at=2.6,until=3,cue='门合上')]),
            dialogue=[dict(speaker='B', delivery='offscreen_in_scene',at=.2,until=1.25,text='还走吗？',
                           delivery_notes='最后一字压低',listener_reaction='她不舍得'),
                      dict(speaker='A',delivery='on_screen',at=1.8,until=2.5,text='走。',
                           delivery_notes='短促，不接他的目光')],
            sound=dict(ambience='雨声',music='主题曲',bridge='站台钟声后期加'))

    def test_actual_request_preserves_each_line_and_splits_private_notes(self):
        original=deepcopy(self.shot)
        shot=dict(self.shot,**render(self.p,self.shot))
        self.assertEqual(original,self.shot)
        with tempfile.TemporaryDirectory() as root:
            body=grok.build_body(Path(root),self.p,shot,dict(model='local',resolution='1080p'))
        self.assertTrue(body['generate_audio'])
        prompt=body['prompt']
        self.assertEqual(prompt.count('还走吗？'),1)
        self.assertEqual(prompt.count('“走。”'),1)
        self.assertEqual(prompt.count('往袖口里收'),1)
        self.assertLess(prompt.index('还走吗？'),prompt.index('往袖口里收'))
        self.assertLess(prompt.index('往袖口里收'),prompt.index('“走。”'))
        self.assertLess(prompt.index('“走。”'),prompt.index('门合上'))
        for phrase in ('雨声','老马（画外','阿夏（画内','最后一字压低','青年女声','0.9–1.4秒'):
            self.assertIn(phrase,prompt)
        for phrase in ('切到街上','想留住他','后半场','不舍得','站台钟声','主题曲','到第1.4秒'):
            self.assertNotIn(phrase,prompt)
        findings = quality.prompt_diagnostics(dict(self.p,film_review=1),shot)
        self.assertEqual([(r['severity'],r['code']) for r in findings], [('warning','acting_load')])

    def test_restage_behavior_without_copying_an_old_cue(self):
        shot=dict(self.shot,**render(self.p,self.shot))
        shot['performance'][0]['behavior']='阿夏放开了票'
        changed=render(self.p,shot)
        self.assertEqual(changed['execution']['cues'][0]['cue'],'阿夏放开了票')
        self.assertNotIn('袖口',changed['prompt'])

    def test_single_frame_with_no_actor_or_extra_speech(self):
        shot=dict(id='E',characters=[],seconds=3,execution=dict(cues=[],hold='空走廊'),
                  visual='门外的空走廊', camera='固定')
        shot.update(render(self.p,shot))
        prompt=quality.generation_prompt(self.p,shot)
        self.assertIn('无人空镜',prompt)
        self.assertEqual(prompt.count('空走廊'),1)
        self.assertNotIn('“',prompt)
