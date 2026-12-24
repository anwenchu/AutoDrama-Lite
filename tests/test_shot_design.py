"""Exercise the actual request and local picture edit without any provider."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE/'skills/nc-drama/scripts'))
import art, check, common, edit, grok, quality, timing


class ShotDesignTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/'office'
        check.init(self.root)
        self.p = common.read(self.root/'project.json')
        self.assertEqual(self.p['shot_design'], 1)
        self.p.pop('film_review')  # test the transport without a full script
        self.p.update(style='', characters=[dict(id='A', name='柜员'),dict(id='B',name='访客')])
        self.shot = dict(id='C',seconds=5,characters=['A'],
            edit={'in':.5,'out':4}, prompt='访客画外问“门关了吗？”柜员关门，门闩落定。',
            dialogue=[dict(speaker='B',addressee='A',delivery='offscreen_in_scene',
                           text='门关了吗？',at=.6,until=1.5)],
            execution=dict(cues=[dict(at=1.7,until=3.1,cue='门闩落定',land=True)]))
        self.config = common.read(self.root/'provider.json')

    def report(self):
        return quality.audit_prompts(self.root,self.p,dict(shots=[self.shot]))

    def test_audit_matches_transport_preserves_dialogue_and_local_fields(self):
        body = grok.build_body(self.root,self.p,self.shot,self.config)
        item, = self.report()['shots']
        self.assertEqual(item['prompt'],body['prompt'])
        self.assertIn('画外话只出声',body['prompt'])
        self.assertIn('只有柜员一人',body['prompt'])
        self.shot['dialogue'][0]['addressee']='柜员'
        self.assertNotIn('听者始终留在画框外',quality.generation_prompt(self.p,self.shot))
        self.shot['dialogue'][0]['addressee']='A'
        self.assertIn('不叠加字幕',body['prompt'])
        self.assertIn('到第3.1秒时，门闩落定',body['prompt'])
        self.assertEqual(item['landings'][0]['seconds_before_cut'],.9)
        self.assertTrue(body['generate_audio'])
        self.assertEqual(body['prompt'].count('门关了吗？'),1)
        self.assertNotIn('land',body['prompt'])
        self.assertEqual(quality.generation_prompt(self.p,self.shot),body['prompt'])
        self.assertNotIn('到第',self.shot['prompt'])

    def test_same_words_inside_dialogue_are_never_rewritten(self):
        self.shot['dialogue'][0]['text']='门闩落定'
        self.shot['prompt']='访客画外说“门闩落定”。柜员试锁，门闩落定。'
        sent=quality.generation_prompt(self.p,self.shot)
        self.assertIn('“门闩落定”',sent)
        self.assertEqual(sent.count('到第3.1秒时'),1)
        self.assertTrue(sent.endswith('到第3.1秒时，门闩落定。'))

    def test_legacy_prompt_and_fingerprint_do_not_change_without_version(self):
        old = dict(self.p)
        old.pop('shot_design')
        self.assertEqual(quality.generation_prompt(old,self.shot),self.shot['prompt'])
        self.assertNotEqual(common.inputs(self.root,old,self.shot),common.inputs(self.root,self.p,self.shot))
        frame=dict(kind='frame',id='F',prompt='走廊。')
        self.assertNotEqual(art.signature(self.root,old,frame),art.signature(self.root,self.p,frame))
        self.assertEqual(art.frame_prompt(old,frame),frame['prompt'])
        self.assertEqual(art.frame_prompt(self.p,dict(frame,kind='prop')),frame['prompt'])
        self.assertIn('只画本镜起幅',art.frame_prompt(self.p,frame))

    def test_audio_only_listener_and_intentional_reveal(self):
        self.shot['dialogue'][0].update(speaker='A',addressee='B',delivery='on_screen')
        self.shot['prompt']='柜员问“门关了吗？”门闩落定。'
        self.assertIn('听者始终留在画框外',quality.generation_prompt(self.p,self.shot))
        self.shot['characters'].append('B')
        self.assertNotIn('听者始终留在画框外',quality.generation_prompt(self.p,self.shot))
        self.shot['prompt']='门闩落定。'
        with self.assertRaisesRegex(ValueError,'原台词'):
            quality.generation_prompt(self.p,self.shot)

    def test_risks_are_nonblocking_and_do_not_parse_spoken_text_as_directions(self):
        self.shot.update(end_state='门闩落定，自己的右侧是窗')
        self.shot['prompt']+='自己的右侧是窗。访客在画外转身。'
        edge=dict(type='continuous',match='自己的右侧是窗',**{'from':'C','to':'D'})
        common.save(self.root/'workflow.json',dict(plan=dict(handoffs=[edge])))
        self.shot['edit']['freeze_at']=2
        notes=self.report()['findings']
        self.assertTrue({'covered_action','offscreen_action','relative_side'} <= {x['code'] for x in notes})
        self.assertFalse([n for n in notes if n['severity']=='blocker'])
        self.shot['dialogue'][0]['text']='画外转身'
        self.shot['prompt']='访客说“画外转身”。门闩落定，自己的右侧是窗。'
        self.assertNotIn('offscreen_action',[x['code'] for x in self.report()['findings']])

    def test_source_clock_and_invalid_edits(self):
        self.shot['edit'].update(freeze_at=3.12,black_at=3.75)
        self.assertEqual(timing.picture_events(self.shot,24),dict(freeze_at=63,black_at=78))
        self.assertEqual(timing.picture_events(self.shot,24,start=1,frames=80),dict(freeze_at=51,black_at=66))
        self.assertEqual(self.report()['shots'][0]['picture_frames'],dict(freeze_at=63,black_at=78))
        for x in (.4,True,float('nan'),3.75,4.0):
            self.shot['edit']['freeze_at']=x
            with self.assertRaises(ValueError):
                timing.picture_events(self.shot,24)

    def test_actual_frame_count_motion_freeze_and_black(self):
        ff = os.environ.get('FFMPEG_BIN') or str(BASE/'.venv/bin/ffmpeg')
        fp = os.environ.get('FFPROBE_BIN') or str(BASE/'.venv/bin/ffprobe')
        if not Path(ff).is_file() or not Path(fp).is_file():
            self.skipTest('requires ffmpeg')
        with patch.dict(os.environ,dict(FFMPEG_BIN=ff,FFPROBE_BIN=fp)):
            path = self.root/'videos'/'t.mp4'
            common.run([ff,'-v','error','-f','lavfi','-i','testsrc2=size=160x90:rate=24:duration=3',
                        '-c:v','libx264','-pix_fmt','yuv420p',str(path)])
            self.p.update(width=160,height=90,ratio='16:9',target_seconds=2,
                          auto_flow=dict(version=1,authorized=True))
            s=dict(id='C',seconds=3,edit={'in':.5,'out':2.5,'freeze_at':1.5,'black_at':2.25})
            common.save(self.root/'tasks.json',dict(takes=[dict(id='T',shot_id='C',status='downloaded',
                        file='videos/t.mp4',sha256=common.file_hash(path),fingerprint=common.inputs(self.root,self.p,s))]))
            with contextlib.redirect_stdout(io.StringIO()):
                out=edit.render(self.root,self.p,dict(shots=[s]),preview=True)
            clip=common.read(out.with_suffix('.json'))['clips'][0]
            self.assertEqual(clip['picture_frames'],dict(freeze_at=24,black_at=42))
            self.assertFalse(clip['padding'] or clip['placeholder'])
            buf=subprocess.check_output([ff,'-v','error','-i',str(out),'-pix_fmt','gray','-f','rawvideo','-'])
            size=160*90
            frames=[buf[i:i+size] for i in range(0,len(buf),size)]
            def difference(a,b):
                return sum(abs(x-y) for x,y in zip(frames[a],frames[b]))/size
            self.assertEqual(len(frames),48)
            self.assertGreater(difference(0,23),5)
            self.assertLess(difference(24,41),2)
            self.assertGreater(difference(41,42),30)
            self.assertLess(max(sum(f)/size for f in frames[42:]),1)

    def test_effect_is_reserved_for_post_without_adding_a_gate(self):
        self.shot['sound'] = dict(clean=True,foreground='锁舌落下')
        report = self.report()
        self.assertIn('动作和道具保持安静',report['shots'][0]['prompt'])
        self.assertIn('clean_track',[x['code'] for x in report['findings']])
        self.assertFalse([n for n in report['findings'] if n['severity']=='blocker'])
        self.shot['sfx'] = [dict(at=2.8,file='audio/lock.wav')]
        self.assertNotIn('clean_track',[x['code'] for x in self.report()['findings']])

    def test_busy_choreography_goes_to_rehearsal_only(self):
        self.shot['prompt']='访客画外问“门关了吗？”柜员关门，伸手，推锁，试门，回身。'
        self.shot['execution']['cues'] = [dict(at=1.6+.4*i,until=1.9+.4*i,cue=x)
            for i,x in enumerate(['关门','伸手','推锁','试门','回身'])]
        findings=self.report()['findings']
        self.assertIn('crowded_action',[x['code'] for x in findings if x['severity']=='warning'])
        self.assertFalse([n for n in findings if n['severity']=='blocker'])
