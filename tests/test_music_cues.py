"""Tiny offline cut and audio tests. No project or network access."""
from pathlib import Path
import array
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'skills/nc-drama/scripts'))
import music
import source_cut


class MusicCueTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.cue = dict(shot='A', at=1, offset=2, duration=2, fade_in=.25, fade_out=.25)
        self.p = dict(fps=24, audio_mode='native', bgm=dict(file='theme.wav', cues=[self.cue]))
        self.clips = [dict(shot=s, frame_count=48) for s in 'ABC']
        stub = patch.object(music, 'media_info', return_value={'streams':[dict(codec_type='audio', duration='5')]})
        stub.start()
        self.addCleanup(stub.stop)

    def parts(self, selected=None):
        return music.plan(self.root, self.p, self.clips, selected)['music_plan']

    def test_optional_and_read_only(self):
        data = dict(shots=[dict(id=s, seconds=2) for s in 'ABC'])
        self.assertEqual(source_cut.plan(self.root, self.p, data, [])['music_plan'], self.parts())
        self.assertEqual(self.parts()[0]['start'], 1)
        del self.p['bgm']['cues']
        self.assertEqual(music.plan(self.root, self.p, self.clips), {})
        self.assertNotIn('music_plan', source_cut.plan(self.root, self.p, data, []))

    def test_discontinuous_selection_keeps_the_source_clock(self):
        self.cue.update(at=1.25, duration=4, offset=0)
        parts = self.parts(['A','C'])
        self.assertEqual([(p['start'],p['duration'],p['skip']) for p in parts], [(1.25,.75,0),(2,1.25,2.75)])
        self.assertEqual(len(self.parts(['A','B'])), 1)
        self.cue.update(shot='C', duration=.5)
        self.assertEqual(self.parts(['A','B']), [])

    def test_bad_input_cannot_silently_loop_or_spill(self):
        for changes in (dict(at=2),dict(at=True),dict(at=-1),dict(offset=3.5),dict(duration=0),
                        dict(fade_in=2),dict(shot='C'),dict(shot='X'),dict(offset=float('nan')),dict(typo=1)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.p['bgm']['cues'] = [dict(self.cue, **changes)]
                self.parts()
        for cues in ([], [self.cue, self.cue], 'bad'):
            with self.assertRaises(ValueError):
                self.p['bgm']['cues'] = cues
                self.parts()

    @unittest.skipUnless(shutil.which('ffmpeg'), 'requires local ffmpeg')
    def test_actual_fade_silence_and_selected_waveform(self):
        self.p['bgm']['cues'].append(dict(shot='C', at=.5, duration=.75))
        def samples(ids, total):
            graph = music.graph(self.parts(ids), total, 1).rstrip(';')
            args = ['ffmpeg','-v','error','-f','lavfi','-i','anullsrc=d=1','-f','lavfi','-i',
                    'sine=sample_rate=48000:frequency=512:duration=5','-filter_complex', graph,
                    '-map','[music]','-f','s16le','-ac','1','-']
            return array.array('h', subprocess.check_output(args))
        full = samples(None, 6)
        def rms(t):
            block = full[round(t*48000):round((t+.05)*48000)]
            return math.sqrt(sum(x*x for x in block)/len(block))
        for t in (.5, 3.5, 5.6):
            self.assertEqual(rms(t), 0)
        self.assertGreater(rms(4.6), 100)
        self.assertLess(0, rms(1.01))
        self.assertLess(rms(1.01), rms(1.5)/3)
        self.assertLess(rms(2.94), rms(1.5)/3)
        self.assertEqual(samples(['B'], 2), full[2*48000:4*48000])
        self.assertFalse(any(samples(['C'],2)[:4800]))

    def test_earlier_anchor_can_move_without_changing_reviewed_pair(self):
        import workflow
        self.cue.update(shot='B', at=0, offset=0, duration=4)
        (self.root / 'theme.wav').write_bytes(b'audio')
        data = dict(shots=[dict(id=s, seconds=2) for s in 'ABCD'])
        takes = [dict(id=s, shot_id=s) for s in 'CD']
        with patch.object(workflow,'read',return_value=dict(takes=takes)), \
                patch.object(workflow,'project_binding',return_value='same'), \
                patch.object(workflow,'take_binding',return_value='same'):
            def snapshot():
                return workflow._cut_inputs(self.root, self.p, data, {}, ['C','D'])
            first = snapshot()
            data['shots'][0]['seconds'],data['shots'][1]['seconds'] = 1,3
            second = snapshot()
            self.assertEqual(first['clips'],second['clips'])
            self.assertNotEqual(first,second)
            del self.p['bgm']['cues']
            self.assertNotIn('music_anchors',snapshot())

    def test_at_the_exclusive_cut_belongs_to_the_next_shot(self):
        self.p['fps'] = 30
        self.clips = [dict(shot=s, frame_count=f) for s,f in zip('ABC',[30,3,30])]
        self.cue.update(shot='B',at=.1,duration=.5,fade_in=0,fade_out=0)
        with self.assertRaises(ValueError):
            self.parts()

    def test_sfx_tail_survives_a_local_cut_and_respects_its_source(self):
        fx = dict(file='rain.wav', at=1.5, bridge_seconds=3, offset=.2, fade_out=.5)
        shots = [dict(id=s, seconds=2) for s in 'ABC']
        shots[0]['sfx'] = [dict(file='ring.wav', at=1), fx]
        def score(ids=None):
            return music.sound_plan(self.root, self.p, shots, iter(self.clips), ids)
        full = source_cut.plan(self.root, self.p, dict(shots=shots), [])
        self.assertEqual(full['music_plan'], self.parts())
        self.assertEqual(full['bridge_plan'], score()['bridge_plan'])
        part, = score(['B'])['bridge_plan']
        self.assertEqual((part['start'],part['duration'],part['skip'],part['offset']), (0,2,.5,.2))
        left,right = score(['A','C'])['bridge_plan']
        self.assertEqual((left['duration'],right['start'],right['skip']),(.5,2,2.5))
        del self.p['bgm']
        self.assertNotIn('music_plan', score())
        for changed in (dict(gain=True),dict(gain=3),dict(at=2),dict(file=None),
                        dict(bridge_seconds=0),dict(bridge_seconds=6),dict(offset=3),dict(fade_out=4)):
            shots[0]['sfx'] = [dict(fx, **changed)]
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                score()
        self.p['audio_mode'] = 'external'
        shots[0]['sfx'] = [fx]
        with self.assertRaisesRegex(ValueError,'mix.wav'):
            score()
        shots[0]['sfx'] = [dict(file='ring.wav', at=1)]
        self.assertEqual(score(), {})

    @unittest.skipUnless(shutil.which('ffmpeg'), 'requires local ffmpeg')
    def test_bridge_waveform_does_not_restart_across_cut(self):
        shots = [dict(id='A',sfx=[dict(file='wind.wav',at=1,bridge_seconds=3.5,fade_in=2)])]
        def render(ids, duration):
            plan = music.sound_plan(self.root, dict(fps=24), shots, self.clips, ids)
            graph, main = music.bridge_graph(plan['bridge_plan'], 1)
            return array.array('h', subprocess.check_output([
                'ffmpeg','-v','error','-f','lavfi','-i',f'anullsrc=r=48000:d={duration}',
                '-f','lavfi','-i','sine=sample_rate=48000:frequency=512:duration=5',
                '-filter_complex',graph+main+'anull[out]','-map','[out]','-ac','1','-f','s16le','-']))
        full = render(None, 6)
        self.assertEqual(len(full),6*48000)
        self.assertFalse(any(full[:48000]))
        self.assertTrue(any(full[2*48000:2*48000+50]))
        self.assertEqual(render(['B'],2), full[2*48000:4*48000])
        self.assertFalse(any(full[5*48000:]))

    def test_audio_from_an_earlier_shot_invalidates_review(self):
        import workflow
        self.p.pop('bgm')
        shots = [dict(id=s,seconds=2) for s in 'ABC']
        fx = dict(file='wind.wav', at=1, bridge_seconds=3)
        shots[0]['sfx']=[fx]
        takes = [dict(id=s, shot_id=s) for s in 'BC']
        with patch.object(workflow,'read',return_value=dict(takes=takes)), \
                patch.object(workflow,'project_binding',return_value='same'), \
                patch.object(workflow,'take_binding',return_value='same'):
            def binding():
                return workflow.cut_binding(self.root,self.p,dict(shots=shots),{},['B','C'])
            src = self.root/'wind.wav'
            src.write_bytes(b'wind')
            first = binding()
            src.write_bytes(b'rain')
            self.assertNotEqual(first,binding())
            src.write_bytes(b'wind')
            fx.update(at=.8)
            self.assertNotEqual(first,binding())
