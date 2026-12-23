"""Execution regressions: timeline, exact voice windows, graphics, and real audio/video output."""
import contextlib
import copy
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import test_workflow as fixtures
from common import read, save, file_hash, inputs, run, binary
import check
import speech
import edit
import review
from timing import sync_timeline, timeline_errors, voice_segments, mapped_words, validate_schedule
from graphics import validate_graphics


def card(text='HELLO',start=0,end=2):
    return dict(kind='card',start=start,end=end,text=text,x=0,y=0,width=1,height=1,
                font_size=24,color='#FFFFFF',background='#002878')


class ExecutionTests(unittest.TestCase):
    setUp=fixtures.WorkflowTest.setUp
    tearDown=fixtures.WorkflowTest.tearDown
    review=fixtures.WorkflowTest.review

    def test_measured_voice_extension_rebuilds_all_timeline_entries(self):
        self.s.update(seconds=5,narration='hello',timeline={'start':0,'end':5})
        self.data['shots'].append(dict(self.s,id='S002',narration='',timeline={'start':5,'end':10}))
        async def fake(text,voice,rate,path):
            path.write_bytes(b'fixture');return [{'text':'hello','start':.1,'end':5.0}]
        with patch.object(speech,'synthesize',side_effect=fake),patch.object(speech,'audio_duration',return_value=5.1):
            speech.generate(self.root,self.p,self.data,only='S001')
        self.assertEqual(self.s['seconds'],6)
        self.assertEqual(self.data['shots'][1]['timeline'],{'start':6,'end':11})
        self.assertEqual(timeline_errors(self.data),[])

    def test_stale_timeline_is_rejected(self):
        self.s['timeline']={'start':1,'end':3}
        self.assertTrue(any('timeline已过期' in e for e in check.validate(self.root,self.p,self.data)))

    def test_post_changes_do_not_regenerate_video_but_invalidate_export(self):
        before=inputs(self.root,self.p,self.s)
        post_before=review.post_inputs(self.root,self.p,self.data)
        self.s['graphics']=[card()]
        self.s['timeline']={'start':0,'end':2}
        self.assertEqual(inputs(self.root,self.p,self.s),before)
        self.assertNotEqual(review.post_inputs(self.root,self.p,self.data),post_before)

    def test_natural_language_post_todo_blocks_preflight(self):
        save(self.root/'post-plan.json',{'status':'planned_not_implemented','items':[{'shot':'S001'}]})
        self.assertTrue(any('自然语言待办' in e for e in check.validate(self.root,self.p,self.data)))

    def test_invalid_graphic_fields_and_bounds_are_not_ignored(self):
        for bad in (dict(card(),end=3),dict(card(),width=2),dict(card(),tracking=True)):
            self.s['graphics']=[bad]
            with self.assertRaises(ValueError):validate_graphics(self.s)

    def test_rectangles_validate_without_text_and_reject_unsupported_fields(self):
        rect=dict(kind='rect',start=0,end=2,x=.1,y=.2,width=.3,height=.4,background='#22CC88')
        self.s['graphics']=[rect]
        validate_graphics(self.s)
        for bad in (dict(rect,end=3),dict(rect,width=2),dict(rect,background='green'),dict(rect,text='ignored')):
            self.s['graphics']=[bad]
            with self.assertRaises(ValueError):validate_graphics(self.s)

    def test_voice_schedule_maps_real_words_and_rejects_changes_or_overlap(self):
        self.s.update(seconds=4,narration='Hello there. Toobit comeback.',voice_schedule=[
            {'text':'Hello there.','at':.1,'until':1},
            {'text':'Toobit comeback.','at':3,'until':4}])
        words=[{'text':t,'start':a,'end':b} for t,a,b in [('Hello',.05,.25),('there',.3,.5),('Toobit',.85,1),('comeback',1.1,1.3)]]
        segments=voice_segments(self.p,self.s,words,1.4)
        actual=mapped_words(segments)
        self.assertAlmostEqual(actual[0]['start'],.15)
        self.assertGreater(actual[2]['start'],3)
        wrong=copy.deepcopy(self.s);wrong['voice_schedule'][1]['text']='Other brand'
        with self.assertRaises(ValueError):validate_schedule(wrong)
        wrong=copy.deepcopy(self.s);wrong['voice_schedule'][1]['at']=.5
        with self.assertRaises(ValueError):validate_schedule(wrong)
        wrong=copy.deepcopy(words);wrong[2]['text']='Different'
        with self.assertRaisesRegex(ValueError,'不匹配'):voice_segments(self.p,self.s,wrong,1.4)

    def test_schedule_must_fit_without_cutting_or_splitting_words(self):
        self.s.update(seconds=4,narration='Hello Toobit',voice_schedule=[
            {'text':'Hello','at':0,'until':.2},{'text':'Toobit','at':3,'until':4}])
        words=[{'text':'Hello','start':.1,'end':.5},{'text':'Toobit','start':.8,'end':1.2}]
        with self.assertRaisesRegex(ValueError,'不能截断'):voice_segments(self.p,self.s,words,1.4)
        self.s['voice_schedule'][0]['until']=1
        grouped=[{'text':'Hello Toobit','start':.1,'end':1.2}]
        with self.assertRaisesRegex(ValueError,'完整词间隙'):voice_segments(self.p,self.s,grouped,1.4)

    def test_opt_in_silence_trim_preserves_all_measured_words_without_speed_change(self):
        self.s.update(seconds=2,narration='Toobit. My comeback.',voice_schedule=[
            {'text':'Toobit.','at':0,'until':.8,'trim_silence':True},
            {'text':'My comeback.','at':.8,'until':2,'trim_silence':True}])
        words=[{'text':'Toobit','start':.5,'end':1.1},{'text':'My','start':2,'end':2.2},{'text':'comeback','start':2.21,'end':2.9}]
        segments=voice_segments(self.p,self.s,words,4)
        self.assertAlmostEqual(segments[0]['source_start'],.44)
        self.assertAlmostEqual(segments[0]['source_end'],1.22)
        mapped=mapped_words(segments)
        self.assertEqual([w['text'] for w in mapped],['Toobit','My','comeback'])
        for original,actual in zip(words,mapped):
            self.assertAlmostEqual(original['end']-original['start'],actual['end']-actual['start'])
        self.assertLess(mapped[-1]['end'],2)
        self.s['voice_schedule'][0]['trim_silence']='yes'
        with self.assertRaisesRegex(ValueError,'布尔'):validate_schedule(self.s)

    def test_cached_schedule_mismatch_does_not_repeat_synthesis(self):
        self.s.update(seconds=4,narration='Hello Toobit',voice_schedule=[
            {'text':'Hello','at':0,'until':.2},{'text':'Toobit','at':3,'until':4}])
        audio=self.root/'audio/test.wav';audio.write_bytes(b'fixture')
        words=self.root/'audio/test.words.json';save(words,[
            {'text':'Hello','start':.1,'end':.5},{'text':'Toobit','start':.8,'end':1.2}])
        self.s['speech']={'input_hash':speech.speech_key(self.p,self.s),'duration':1.4,
            'file':'audio/test.wav','words_file':'audio/test.words.json',
            'file_sha256':file_hash(audio),'words_file_sha256':file_hash(words)}
        with patch.object(speech,'synthesize') as synth:
            with self.assertRaisesRegex(ValueError,'不能截断'):speech.generate(self.root,self.p,self.data)
            synth.assert_not_called()


@unittest.skipUnless(os.environ.get('FFMPEG_BIN') and os.environ.get('FFPROBE_BIN'),'real FFmpeg/FFprobe paths required')
class RealExecutionTest(unittest.TestCase):
    def test_ui_rectangles_really_render_at_their_timed_coordinates(self):
        from graphics import compile_graphics
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            shot={'seconds':2,'graphics':[dict(kind='rect',start=.5,end=1.5,x=.25,y=.25,width=.5,height=.5,background='#00FF00')]}
            ass=compile_graphics({'width':160,'height':284},shot,root/'chart.ass')
            out=root/'chart.mp4'
            run([binary('ffmpeg'),'-v','error','-y','-f','lavfi','-i','color=red:s=160x284:r=24:d=2','-vf','ass=chart.ass','-c:v','libx264','-pix_fmt','yuv420p',str(out)],cwd=root)
            def pixel(at,x,y):
                buf=subprocess.run([binary('ffmpeg'),'-v','error','-ss',str(at),'-i',str(out),'-frames:v','1','-pix_fmt','rgb24','-f','rawvideo','-'],capture_output=True,check=True).stdout
                i=(y*160+x)*3
                return buf[i:i+3]
            before=pixel(.2,80,140);inside=pixel(1,80,140);outside=pixel(1,5,5);after=pixel(1.8,80,140)
            self.assertGreater(inside[1],inside[0]+100)
            for p in (before,outside,after):self.assertGreater(p[0],p[1]+100)

    def test_cards_scheduled_audio_and_english_subtitles_render_together(self):
        import array
        import math
        import pysubs2
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'film';check.init(root, creative_policy=None)
            p=read(root/'project.json');p.update(width=160,height=284,target_seconds=4,locale='en-GB',audio_mode='narration',story_mode='narrated')
            p['tts']['voice']='en-GB-RyanNeural';p['subtitles'].update(font='Arial',font_size=16,max_chars=40)
            save(root/'project.json',p);(root/'script.md').write_text('B001 Hello there. Toobit comeback.')
            video=root/'videos/test.mp4'
            run([binary('ffmpeg'),'-v','error','-y','-f','lavfi','-i','color=red:s=160x284:r=24:d=4','-c:v','libx264','-pix_fmt','yuv420p',str(video)])
            voice=root/'audio/voice.wav'
            run([binary('ffmpeg'),'-v','error','-y','-f','lavfi','-i','sine=frequency=440:duration=1.4',str(voice)])
            words=root/'audio/words.json';save(words,[
                {'text':'Hello','start':.05,'end':.25},{'text':'there','start':.3,'end':.5},
                {'text':'Toobit','start':.85,'end':1},{'text':'comeback','start':1.1,'end':1.3}])
            shot={'id':'S001','beat_refs':['B001'],'seconds':4,'purpose':'render test','visual':'red','action':'still','camera':'static',
                  'start_state':'red','end_state':'red','prompt':'red','characters':[],'references':[],'dialogue':[],
                  'narration':'Hello there. Toobit comeback.','selected_take':'T1','edit':{'in':0,'out':None},
                  'voice_schedule':[{'text':'Hello there.','at':.1,'until':1},{'text':'Toobit comeback.','at':3,'until':4}],
                  'graphics':[card('TOOBIT',3,4)]}
            shot['speech']={'input_hash':speech.speech_key(p,shot),'duration':1.4,'file':'audio/voice.wav','words_file':'audio/words.json',
                            'file_sha256':file_hash(voice),'words_file_sha256':file_hash(words)}
            data={'schema_version':1,'script_sha256':file_hash(root/'script.md'),'required_beats':['B001'],'shots':[shot]}
            sync_timeline(data);save(root/'shots.json',data)
            save(root/'tasks.json',{'takes':[{'id':'T1','shot_id':'S001','status':'approved','file':'videos/test.mp4','sha256':file_hash(video),'fingerprint':inputs(root,p,shot)}]})
            for stage in ('script','art','director','preflight'):review.record(root,p,data,stage,'pass','Offline fixture checked',[])
            with patch('workflow.require_delivery'), contextlib.redirect_stdout(io.StringIO()):out=edit.render(root,p,data,burn=False)
            subs=pysubs2.load(str(out.with_suffix('.srt')))
            self.assertEqual(subs[0].plaintext,'Hello there')
            self.assertEqual(subs[1].plaintext,'Toobit comeback')
            self.assertGreater(subs[1].start,3000)
            frame=subprocess.run([binary('ffmpeg'),'-v','error','-ss','3.5','-i',str(out),'-frames:v','1','-pix_fmt','rgb24','-f','rawvideo','-'],capture_output=True,check=True).stdout
            self.assertGreater(frame[2],frame[0]+40)  # Card really replaced the red background.
            self.assertTrue(any(frame[i]>180 and frame[i+1]>180 and frame[i+2]>180 for i in range(0,len(frame),3)))
            pcm=subprocess.run([binary('ffmpeg'),'-v','error','-i',str(out),'-map','0:a','-ar','8000','-ac','1','-f','s16le','-'],capture_output=True,check=True).stdout
            samples=array.array('h');samples.frombytes(pcm)
            def rms(a,b):
                chunk=samples[int(a*8000):int(b*8000)];return math.sqrt(sum(x*x for x in chunk)/len(chunk))
            self.assertGreater(rms(.2,.4),500)
            self.assertLess(rms(1.8,2.2),50)
            self.assertGreater(rms(3.2,3.4),500)
            if os.environ.get('DRAMA_PROOF_DIR'):
                proof=Path(os.environ['DRAMA_PROOF_DIR']);proof.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(out,proof/'execution-proof.mp4')
                shutil.copyfile(out.with_suffix('.srt'),proof/'execution-proof.srt')
                run([binary('ffmpeg'),'-v','error','-y','-ss','3.5','-i',str(out),'-frames:v','1',str(proof/'brand-frame.png')])
                save(proof/'verification.json',{'synthetic_test_only':True,'duration':4,
                    'video_card_visible':True,'english_spaces_correct':True,
                    'first_audio_rms':rms(.2,.4),'silent_gap_rms':rms(1.8,2.2),'scheduled_tail_rms':rms(3.2,3.4)})
