"""Native dialogue must follow source windows, not the untrimmed storyboard."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'skills/nc-drama/scripts'))
import captions


class NativeSubtitles(unittest.TestCase):
    def setUp(self):
        self.s = dict(id='S01', dialogue=[dict(text='爸，别笑。', at=0.3, until=2.5)])
        self.p = dict(audio_mode='native', width=1920, height=1080)

    def test_follow_heard_time_trim_both_edges_and_offset(self):
        clips = [dict(shot='S01', duration=1.25, placeholder=True),
                 dict(shot='S01', duration=2, **{'in':1},
                      decision=dict(lines=[dict(start=1.5, end=4)])),
                 dict(shot='S01', duration=3, **{'in':0.5})]
        self.assertEqual(list(captions.dialogue_events([self.s],clips,16)),
                         [(1750,3250,'爸，别笑。'),(3250,5250,'爸，别笑。')])

    def test_missing_audio_and_no_overlap_do_not_fabricate_lines(self):
        clips = [dict(shot='S01',duration=2,risks=['missing_audio']),
                 dict(shot='S01',duration=3,placeholder=True),
                 dict(shot='S01',duration=3,**{'in':2.5})]
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.assertEqual(captions.make_subtitles(root,self.p,[self.s],clips,root/'empty'),(None,None))
            self.assertEqual(list(root.iterdir()), [])

    def test_authored_reveal_follows_selected_audio_and_defers_to_measured_pause(self):
        line = dict(text='你那屋，昨儿刚换的床单。', at=.2, until=2.9,
                    caption_reveal=dict(word='昨儿', after=.9))
        self.s['dialogue'] = [line]
        clip = dict(shot='S01', duration=3, audio_in=1,
                    decision=dict(lines=[dict(start=1.4, end=3.9)]))
        def events():
            return list(captions.dialogue_events([self.s], [clip], 16))
        self.assertEqual(events(), [(400,1300,'你那屋，'),(1300,2900,'昨儿刚换的床单。')])
        clip['dialogue_edit'] = dict(lines=[dict(starts=[[0,.4],[4,1.62]],end=2.9)])
        self.assertEqual(events(), [(400,1620,'你那屋，'),(1620,2900,'昨儿刚换的床单。')])
        clip['decision']['lines'][0]['caption'] = '你那屋，'
        self.assertEqual(events(), [(400,2900,'你那屋，')])

    def test_sidecars_and_long_chinese_lines(self):
        phrase = r'这一次，别再说没关系。{\b1}你自己也该好好休息一下。'
        self.s['dialogue'][0]['text'] = phrase
        clips = [dict(shot='S01',duration=3)]
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            ass,srt = captions.make_subtitles(root,self.p,[self.s],clips,root/'take.v1')
            self.assertEqual((ass.name,srt.name),('take.v1.ass','take.v1.srt'))
            self.assertIn('这一次',srt.read_text())
            self.assertNotIn(r'{\b1}',ass.read_text())
            events = list(captions.dialogue_events([self.s],clips,16))
            self.assertGreater(len(events),1)
            self.assertEqual(''.join(t for _,_,t in events),phrase)
            self.assertTrue(all(0 < len(t) <= 16 and a < b for a,b,t in events))
            self.assertEqual((events[0][0],events[-1][1]),(300,2500))
            self.assertEqual([b for a,b,t in events[:-1]],[a for a,b,t in events[1:]])


class NativeEdit(unittest.TestCase):
    """Use only level traces, never an ASR model or external media service."""
    def measure(self, levels, text='他来过，没进门。', heard=None):
        from unittest.mock import patch
        import dialogue_edit
        shot = dict(id='A', dialogue=[dict(text=text, at=1, until=4)])
        clip = {'shot':'A','in':1,'duration':3}
        if heard:
            clip['decision'] = dict(lines=heard)
        with patch.object(dialogue_edit, '_levels', return_value=levels):
            clip['dialogue_edit'] = dialogue_edit.analyse('ff','in.mp4',1,3,shot['dialogue'],heard)
        events=list(captions.dialogue_events([shot],[dict(shot='X',duration=1,placeholder=True),clip],16))
        return clip['dialogue_edit'], events

    def test_punchline_waits_for_the_second_phrase_on_the_selected_cut(self):
        data, events = self.measure([-68]*15+[-13]*45+[-58]*25+[-16]*50+[-65]*15)
        self.assertEqual(data['gain_db'],-4)
        self.assertEqual(events,[(1235,2665,'他来过，'),(2665,3820,'没进门。')])

    def test_heard_limits_win_and_gain_is_bounded(self):
        data, events = self.measure([-66]*20+[-34]*38+[-70]*35+[-37]*36+[-68]*21,
                                    heard=[dict(start=1.2,end=3.88)])
        self.assertEqual(data['gain_db'],4)
        self.assertEqual((events[0][0],events[-1][1]),(1200,3880))
        self.assertEqual(len(events),2)

    def test_no_reliable_pause_or_isolated_impulse(self):
        for values in ([],[-50]*150,[-68]*40+[-8]+[-68]*109):
            data,events=self.measure(values)
            self.assertEqual(data,{})
            self.assertEqual(events,[(1000,4000,'他来过，没进门。')])
        data,events=self.measure([-65]*20+[-21]*110+[-65]*20)
        self.assertEqual(len(events),1)
        self.assertEqual(data['gain_db'],0)

    def test_overlap_and_decoder_fault_leave_timing_alone(self):
        from unittest.mock import patch
        import dialogue_edit
        lines=[dict(text='开门。',at=0,until=2),dict(text='等会儿。',at=1.8,until=3)]
        with patch.object(dialogue_edit,'_levels',return_value=[-55]*20+[-17]*110+[-56]*20):
            self.assertEqual(dialogue_edit.analyse('ff','in',0,3,lines),{})
        with patch.object(dialogue_edit,'_levels',side_effect=OSError):
            self.assertEqual(dialogue_edit.analyse('ff','in',0,3,lines[:1]),{})

    def test_score_describes_inputs_not_what_the_viewer_heard(self):
        from music import score_status
        self.assertEqual(score_status({},{}),'none')
        self.assertEqual(score_status(dict(audio_mode='external'),{}),'external')
        for gain, parts, status in ((0,[{}],'muted'),(.1,[],'outside'),(.1,[{}],'mixed')):
            self.assertEqual(score_status(dict(bgm=dict(file='a',gain=gain)),dict(music_plan=parts)),status)
