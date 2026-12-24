"""Compile the actual image and video requests and exercise the local score clock."""
import json
import tempfile
import unittest
from pathlib import Path

import art
import check
import grok
import music
import quality
import scene_direction
import test_scene_director


class Studio(unittest.TestCase):
    def setUp(self):
        f = test_scene_director.SceneDirectionTests()
        f.setUp()
        self.p = dict(f.p, studio_direction=1, style='老式候车室，右边有钟')
        self.shot = dict(f.shot, setup=dict(location='L',framing='柜台齐眼高，近景',cast={'A':'face'}),
                         camera='等她收票时才后退')
        self.shot['dialogue'][0].update(addressee='A',listener_reaction='原本要点头，忽然停住')
        self.shot['dialogue'][1].update(addressee='B',listener_reaction='在画外挥手')
        self.shot['performance'][0].update(trigger='听见问句尾音')
        self.shot['sound'].update(foreground='衣料擦过票面', music_cue=dict(at=3,duration=1))

    def test_same_framing_timed_trigger_and_listener(self):
        self.shot.update(scene_direction.render(self.p,self.shot))
        frame=self.shot['frame_prompt']
        with tempfile.TemporaryDirectory() as folder:
            body=grok.build_body(Path(folder),self.p,self.shot,dict(model='local',resolution='1080p'))
        text=body['prompt']
        self.assertIn(frame,text)
        self.assertIn('柜台齐眼高',frame)
        for key in ('收票时','问句','衣料','还走吗','门合上'):
            self.assertNotIn(key,frame)
        for key in ('还走吗？','走。”','衣料擦过票面','原本要点头','听见问句尾音','阿夏把票','后退'):
            self.assertEqual(text.count(key),1,key)
        for key in ('在画外挥手','切到街上','主题曲','后半场','想留住他'):
            self.assertNotIn(key,text)
        self.assertLess(text.index('还走吗？'),text.index('原本要点头'))
        self.assertLess(text.index('原本要点头'),text.index('听见问句尾音'))

    def test_action_from_paper_and_clean_sound(self):
        self.shot['sound']['clean']=True
        self.shot.update(action='门外一辆车驶过')
        self.shot['execution']['cues'][-1] = dict(at=3,until=4,play='action')
        body=scene_direction.render(self.p,self.shot)
        self.assertEqual(body['execution']['cues'][-1]['cue'],self.shot['action'])
        self.assertEqual(body['prompt'].count(self.shot['action']),1)
        self.assertNotIn('衣料',body['prompt'])
        self.assertNotIn(self.shot['action'],body['frame_prompt'])

    def test_focus_follows_the_reveal_instead_of_changing_the_first_frame(self):
        self.p['film_review'] = 1
        for focus in ('门合上', '向后露出的挂钟', '票根背面的缺口'):
            with self.subTest(focus=focus):
                self.shot['camera'] = '收票时后退，拍到向后露出的挂钟'
                self.shot['cinema'].update(focus=focus, staging='构图重点是' + focus)
                shot = dict(self.shot, **scene_direction.render(self.p, self.shot))
                self.assertEqual(shot['frame_prompt'], '柜台齐眼高，近景。门缝边一只手，票在指间。')
                prompt = quality.generation_prompt(self.p, shot)
                self.assertEqual(prompt.count(focus), 1)
                self.assertLess(prompt.index('还走吗？'), prompt.index('门合上'))

    def test_new_art_leaves_light_pose_and_space_to_the_author(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            check.init(root)
            project = json.loads((root/'project.json').read_text())
            self.assertEqual(project['art_brief'], 2)
            project['style'] = '冷调夜景'
            for kind, line in [('character','双脚均匀承重，硬顶光'), ('portrait','真侧面，视线朝下'),
                               ('location','无窗轿厢，只有顶部应急灯'), ('frame','无遮挡的空地，远处一人')]:
                prompt = art.image_prompt(root, project, dict(kind=kind, prompt=line))
                self.assertEqual(prompt.count(line), 1)
                self.assertEqual('冷调夜景' in prompt, kind in ('frame', 'location'))
                for default in ('窗光', '前景遮挡', '近物构成遮挡', '柔和侧光', '重心自然', '视线落在镜头旁'):
                    self.assertNotIn(default, prompt)

    def test_existing_art_fingerprints_do_not_change_on_upgrade(self):
        p = dict(studio_direction=1, shot_design=1, continuous_takes=1, ratio='16:9', style='写实')
        for kind, expected in [
            ('character', '630cbbb747c6b67ef79cb9b3e38731ef4ea827f68a388ca9deea854f6d4d571b'),
            ('location', '2d272c6e4ee0cada5e8a3a221932a661ae032035233be719efb26a2abfee44fe'),
        ]:
            self.assertEqual(art.signature(None, p, dict(id='A', kind=kind, prompt='旧版')), expected)

    def test_attach_identity_and_location_in_order(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            actor=dict(id='A',kind='character',prompt='厚刘海')
            face=dict(id='A_FACE',kind='portrait',references=['A'],prompt='耳前一小绺碎发')
            place=dict(id='L',kind='location',prompt='右侧钟表')
            (root/'assets.json').write_text(json.dumps(dict(items=[actor,face,place])))
            for ref in [actor,face]:
                self.assertEqual(art.image_ratio(self.p,ref),'2:3')
                self.assertNotIn('候车室',art.image_prompt(root,self.p,ref))
                self.assertEqual(art.image_ratio(dict(self.p,studio_direction=0),ref),'16:9')
            self.assertEqual(art.image_ratio(self.p,place),'16:9')
            frame=dict(id='F',kind='frame',prompt='起势',references=['L','A_FACE'])
            for kind in ('portrait','prop'):
                face['kind']=kind
                (root/'assets.json').write_text(json.dumps(dict(items=[actor,face,place])))
                prompt=art.image_prompt(root,self.p,frame)
                self.assertLess(prompt.index('图1 L'),prompt.index('图2 A_FACE 阿夏的近脸'))
                self.assertNotIn('物件外形',prompt)

    def test_voice_under_hidden_caption_and_measured_cut(self):
        shots=[dict(id='A',dialogue=[dict(at=0,until=2,text='等等')]),
               dict(id='B',dialogue=[dict(at=0,until=1,text='好',caption=False)])]
        clips=[dict(shot='A',duration=2,audio_in=1,decision=dict(lines=[dict(start=1.25,end=2.8,caption=False)])),
               dict(shot='B',duration=1,dialogue_edit=dict(lines=[dict(starts=[[0,.1]],end=.6)]))]
        self.assertEqual(music.speech_windows(shots,clips),[[.25,2.6]])
        clips[1]['placeholder']=True
        self.assertAlmostEqual(music.speech_windows(shots,clips)[0][1],1.8)
        clips[0]['risks']=['missing_audio']
        self.assertEqual(music.speech_windows(shots,clips),[])


if __name__ == '__main__':
    unittest.main()
