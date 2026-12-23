import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import test_workflow as fixtures
import check, speech, grok, review, status, video
import sys, contextlib, io
from common import file_hash, inputs
from common import read, save

class DialogueTest(unittest.TestCase):
    setUp=fixtures.WorkflowTest.setUp
    tearDown=fixtures.WorkflowTest.tearDown
    review=fixtures.WorkflowTest.review

    def test_speaking_person_cannot_be_told_to_stay_silent_all_shot(self):
        import quality
        self.p['characters']=[{'id':'C02','name':'母亲'}]
        shot={'id':'S024','prompt':'母亲全程闭嘴。母亲说：“你又在弄这个？”',
              'dialogue':[{'speaker':'C02','delivery':'on_screen','text':'你又在弄这个？'}]}
        with self.assertRaisesRegex(ValueError,'全程闭嘴'):
            quality.generation_prompt(self.p,shot)

    def test_listener_silence_and_spoken_dialogue_do_not_cause_false_positive(self):
        import quality
        self.p['characters']=[{'id':'C01','name':'女儿'},{'id':'C02','name':'母亲'}]
        shot={'id':'S024','prompt':'女儿全程闭嘴。母亲说：“我全程闭嘴了吗？”',
              'dialogue':[{'speaker':'C02','delivery':'on_screen','text':'我全程闭嘴了吗？'}]}
        self.assertEqual(quality.generation_prompt(self.p,shot),shot['prompt'])

    def test_negative_instruction_does_not_mean_speaker_should_remain_silent(self):
        import quality
        self.p['characters']=[{'id':'C02','name':'母亲'}]
        shot={'id':'S024','prompt':'不要让母亲全程闭嘴。母亲说：你又在弄这个？',
              'dialogue':[{'speaker':'C02','delivery':'on_screen','text':'你又在弄这个？'}]}
        self.assertEqual(quality.generation_prompt(self.p,shot),shot['prompt'])

    def test_ambiguous_mouth_instruction_and_brief_shot_are_review_warnings(self):
        import quality
        shot={'id':'S024','seconds':1,'prompt':'母亲说：你又在弄这个？',
              'dialogue':[{'speaker':'C02','delivery':'on_screen','text':'你又在弄这个？',
                           'delivery_notes':'嘴闭听完仍紧张'}]}
        findings=quality.prompt_diagnostics(self.p,shot)
        self.assertEqual({f['code'] for f in findings},{'speaker_mouth_timing_ambiguous','brief_dialogue_shot'})
        self.assertTrue(all(f['severity']=='warning' for f in findings))
        self.assertEqual(quality.generation_prompt(self.p,shot),shot['prompt'])

    def test_legacy_prompt_must_still_contain_exact_dialogue(self):
        import quality
        shot={'id':'S024','prompt':'母亲沉默。',
              'dialogue':[{'speaker':'C02','delivery':'on_screen','text':'你又在弄这个？'}]}
        with self.assertRaisesRegex(ValueError,'正文遗漏原台词'):
            quality.generation_prompt(self.p,shot)

    def test_new_drama_defaults_to_native_dialogue(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'drama';check.init(root, creative_policy=None);p=read(root/'project.json')
            self.assertEqual(p['story_mode'],'dialogue')
            self.assertEqual(p['audio_mode'],'native')

    def test_dialogue_project_refuses_narrator_tts_before_network(self):
        self.p.update(story_mode='dialogue',audio_mode='native')
        with patch.object(speech,'synthesize') as synth:
            with self.assertRaisesRegex(ValueError,'禁止调用旁白TTS'):
                speech.generate(self.root,self.p,self.data)
            synth.assert_not_called()

    def test_dialogue_voiceover_and_stale_narration_are_rejected(self):
        self.p.update(story_mode='dialogue',audio_mode='native')
        self.s.update(narration='old narration',speech={'old':'cache'},voice_schedule=[{'text':'old narration','at':0,'until':2}],dialogue=[{'speaker':'VO','text':'old narration'}])
        errors=check.validate(self.root,self.p,self.data)
        self.assertTrue(any('对白短剧不能保留' in x for x in errors))
        self.assertTrue(any('VO' in x for x in errors))

    def test_native_dialogue_is_sent_with_audio_and_exact_text(self):
        self.p.update(story_mode='dialogue',audio_mode='native')
        self.s['prompt']='Tom says: Mum, no more rent.'
        self.s['dialogue']=[{'speaker':'C01','text':'Mum, no more rent.'}]
        body=grok.build_body(self.root,self.p,self.s,grok.DEFAULT)
        self.assertTrue(body['generate_audio'])
        self.assertIn('Mum, no more rent.',body['prompt'])
        self.p['audio_mode']='narration'
        with self.assertRaisesRegex(ValueError,'不能切换'):grok.build_body(self.root,self.p,self.s,grok.DEFAULT)

    def test_story_mode_change_invalidates_script_review(self):
        self.p['story_mode']='dialogue'
        self.assertEqual(review.stage_status(self.root,self.p,self.data,'script'),'stale')

    def test_status_routes_native_dialogue_to_video_not_narrator_tts(self):
        self.p.update(story_mode='dialogue',audio_mode='native')
        state=status.progress(self.root,self.p,self.data)
        row=next(x for x in state['stages'] if x['name']=='原生对白')
        self.assertIn('随视频生成',row['artifact'])
        self.assertNotIn('完成配音',state['next_action'])

    def test_native_dialogue_cannot_approve_a_silent_take(self):
        self.p.update(story_mode='dialogue',audio_mode='native')
        self.s.update(dialogue=[{'speaker':'C01','text':'Hello Mum'}],prompt='Hello Mum')
        save(self.root/'project.json',self.p);save(self.root/'shots.json',self.data)
        source=self.root/'videos/silent.mp4';source.write_bytes(b'fixture')
        save(self.root/'tasks.json',{'takes':[{'id':'T1','shot_id':'S001','status':'downloaded','file':'videos/silent.mp4','sha256':file_hash(source),'fingerprint':inputs(self.root,self.p,self.s)}]})
        with patch.object(video,'probe',return_value={'audio':False,'duration':2}),patch.object(sys,'argv',['video.py','approve',str(self.root),'S001','--note','check']),contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(ValueError,'缺少音轨'):video.main()
        self.assertEqual(read(self.root/'tasks.json')['takes'][0]['status'],'downloaded')
