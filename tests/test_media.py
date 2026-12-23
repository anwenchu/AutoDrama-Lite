"""Optional real FFmpeg smoke test; FFprobe is substituted with fixture metadata."""
import contextlib
import io
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/nc-drama/scripts'))
import check
import edit
from common import save, read, file_hash, fingerprint, inputs, run

try:
    import imageio_ffmpeg
except ImportError:
    imageio_ffmpeg = None


@unittest.skipUnless(os.environ.get('FFMPEG_BIN') or imageio_ffmpeg, '可选测试需要 FFMPEG_BIN 或 imageio-ffmpeg')
class RealRenderTest(unittest.TestCase):
    def test_narration_ass_sfx_and_ducked_bgm(self):
        try:
            import pysubs2
        except ImportError:
            self.skipTest('pysubs2 not installed')
        import speech
        ff = os.environ.get('FFMPEG_BIN') or imageio_ffmpeg.get_ffmpeg_exe()
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {'FFMPEG_BIN': ff}):
            root = Path(temp) / 'film'
            check.init(root, creative_policy=None)
            p = read(root / 'project.json')
            p.update(width=160, height=284, target_seconds=2,audio_mode="narration",story_mode="narrated")
            p['subtitles'].update(font='Arial', font_size=18)
            p['bgm'] = {'file': 'audio/bgm.wav', 'gain': .1}
            save(root / 'project.json', p)
            (root / 'script.md').write_text('B001 Hello', encoding='utf-8')
            source = root / 'videos/test.mp4'
            run([ff, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=red:s=160x284:r=24:d=2',
                 '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(source)])
            for name, frequency, duration in [('voice', 440, 1), ('bgm', 220, 2), ('sfx', 880, .2)]:
                run([ff, '-v', 'error', '-y', '-f', 'lavfi', '-i', f'sine=frequency={frequency}:duration={duration}',
                     str(root / 'audio' / (name + '.wav'))])
            words = root / 'audio/words.json'
            save(words, [{'text':'Hello', 'start':.1, 'end':.8}])
            s = {'id':'S001', 'beat_refs':['B001'], 'seconds':2, 'purpose':'test', 'visual':'red',
                 'action':'still', 'camera':'static', 'start_state':'red', 'end_state':'red',
                 'prompt':'red', 'narration':'Hello', 'characters':[], 'references':[], 'dialogue':[],
                 'selected_take':'T1', 'highlights':['Hello'],
                 'sfx':[{'file':'audio/sfx.wav','at':1.5,'gain':.3}], 'edit':{'in':0,'out':2}}
            s['speech'] = {'input_hash':speech.speech_key(p,s), 'duration':1, 'file':'audio/voice.wav',
                           'file_sha256':file_hash(root/'audio/voice.wav'), 'words_file':'audio/words.json',
                           'words_file_sha256':file_hash(words)}
            data = {'schema_version':1, 'script_sha256':file_hash(root/'script.md'),
                    'required_beats':['B001'], 'shots':[s]}
            save(root/'shots.json', data)
            save(root/'tasks.json', {'takes':[{'id':'T1','shot_id':'S001','status':'approved',
                 'fingerprint':inputs(root,p,s),'file':'videos/test.mp4','sha256':file_hash(source)}]})
            from review import record
            for stage in ('script','art','director','preflight'):
                record(root,p,data,stage,'pass','技术测试夹具的结构和时间轴已核对',[])
            with patch('workflow.require_delivery'), patch.object(edit, 'probe', return_value={'duration':2,'audio':False}), contextlib.redirect_stdout(io.StringIO()):
                out = edit.render(root,p,data)
            self.assertEqual(read(out.with_suffix('.json'))['subtitles'], 'burned_ass_and_sidecars')
            self.assertEqual(pysubs2.load(str(out.with_suffix('.srt')))[0].start, 300)
            run([ff,'-v','error','-i',str(out),'-map','0:a','-f','null','-'])
            frame = subprocess.run([ff,'-v','error','-ss','0.5','-i',str(out),'-frames:v','1',
                                    '-f','rawvideo','-pix_fmt','rgb24','-'],capture_output=True,check=True).stdout
            # Yellow/white glyph pixels in the lower caption region; a plain red frame has none.
            pixels = [frame[i:i+3] for i in range(160*180*3,len(frame),3)]
            self.assertTrue(any(px[0]>180 and px[1]>180 for px in pixels))

    def test_two_clips_normalize_and_decode(self):
        ff = os.environ.get('FFMPEG_BIN') or imageio_ffmpeg.get_ffmpeg_exe()
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {'FFMPEG_BIN': ff}):
            root = Path(temp) / 'film'
            check.init(root, creative_policy=None)
            p = read(root / 'project.json')
            p.update(width=160, height=284, target_seconds=2, audio_mode='native')
            save(root / 'project.json', p)
            (root / 'script.md').write_text('B001 红色\nB002 蓝色', encoding='utf-8')
            shots, takes = [], []
            for i, color in enumerate(('red', 'blue')):
                path = root / 'videos' / f'{i}.mp4'
                command = [ff, '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color={color}:s=160x90:r=24:d=1']
                if i:
                    command += ['-f', 'lavfi', '-i', 'sine=frequency=440:duration=1', '-c:a', 'aac']
                run(command + ['-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(path)])
                s = {'id': f'S00{i+1}', 'beat_refs': [f'B00{i+1}'], 'seconds': 1,
                     'purpose': '测试', 'visual': color, 'action': '色块保持', 'camera': '固定',
                     'start_state': color, 'end_state': color, 'prompt': color,
                     'characters': [], 'references': [], 'dialogue': [], 'selected_take': f'T{i}',
                     'edit': {'in': 0, 'out': 1}}
                shots.append(s)
                takes.append({'id': f'T{i}', 'shot_id': s['id'], 'status': 'approved',
                              'fingerprint': inputs(root, p, s), 'file': f'videos/{i}.mp4',
                              'sha256': file_hash(path)})
            data = {'schema_version': 1, 'script_sha256': file_hash(root / 'script.md'),
                    'required_beats': ['B001', 'B002'], 'shots': shots}
            save(root / 'shots.json', data)
            save(root / 'tasks.json', {'takes': takes})
            from review import record
            for stage in ('script','art','director','preflight'):
                record(root,p,data,stage,'pass','技术测试夹具的结构和时间轴已核对',[])
            # Actual FFprobe binary unavailable here; only probing is substituted.
            with patch('workflow.require_delivery'), patch.object(edit, 'probe', side_effect=lambda path: {'duration': 2 if 'final-' in str(path) else 1,
                                                                      'audio': Path(path).name == '1.mp4'}), \
                 patch.object(sys, 'argv', ['edit.py', str(root)]), contextlib.redirect_stdout(io.StringIO()):
                edit.main()
            out = next((root / 'outputs').glob('final-*.mp4'))
            decoded = subprocess.run([ff, '-v', 'error', '-i', str(out), '-map', '0:v',
                                      '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True, check=True)
            count = len(decoded.stdout) // (160 * 284 * 3)
            self.assertGreaterEqual(count, 47)
            run([ff, '-v', 'error', '-i', str(out), '-map', '0:a', '-f', 'null', '-'])
            self.assertFalse(read(out.with_suffix('.json'))['preview'])


if __name__ == '__main__':
    unittest.main()
