"""Offline contracts for xAI images/video, EdgeTTS cache and subtitle timing."""
import base64
from pathlib import Path
import unittest
from unittest.mock import patch
import test_workflow as fixtures
from common import read, save, file_hash, digest, inputs
import grok
import art
import speech
import captions
import video

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j4l8AAAAASUVORK5CYII=')


class NarrationTest(unittest.TestCase):
    setUp = fixtures.WorkflowTest.setUp
    tearDown = fixtures.WorkflowTest.tearDown
    review = fixtures.WorkflowTest.review
    cli = fixtures.WorkflowTest.cli

    def test_grok_i2v_request_uses_official_fields_and_disables_audio(self):
        (self.root / 'assets/frame.png').write_bytes(PNG)
        self.s.update(seconds=5, first_frame='assets/frame.png')
        self.p['audio_mode'] = 'narration'
        body = grok.build_body(self.root, self.p, self.s, grok.DEFAULT)
        self.assertEqual(body['duration'], 5)
        self.assertFalse(body['generate_audio'])
        self.assertTrue(body['image']['url'].startswith('data:image/png;base64,'))
        self.assertEqual(grok.DEFAULT['task_id_path'], 'request_id')
        self.assertNotIn('narration', body)

    def test_grok_fractional_duration_rejected_before_submission(self):
        self.s['seconds'] = 5.5
        with self.assertRaises(ValueError):
            grok.build_body(self.root, self.p, self.s, grok.DEFAULT)

    def test_official_grok_submit_poll_contract(self):
        save(self.root / 'provider.json', grok.DEFAULT)
        self.p['audio_mode'] = 'native'
        save(self.root / 'project.json', self.p)
        self.review()
        with patch.dict('os.environ', {'XAI_API_KEY':'fake'}), patch.object(video, 'request', return_value={'request_id':'xai-1'}) as req:
            self.cli('submit','S001')
            self.assertEqual(req.call_args.args[0], 'https://api.x.ai/v1/videos/generations')
            self.assertEqual(req.call_args.args[2]['duration'], 2)
        with patch.object(video, 'request', return_value={'status':'done','video':{'url':'https://media.test/clip.mp4','respect_moderation':True}}):
            self.cli('poll','S001')
        take = read(self.root/'tasks.json')['takes'][0]
        self.assertEqual((take['remote_id'],take['status']),('xai-1','remote_succeeded'))

    def test_speech_cached_and_text_change_regenerates(self):
        self.s['narration'] = '门外的脚步停了。'
        async def fake(text, voice, rate, path):
            path.write_bytes(text.encode())
            return [{'text': text, 'start': .1, 'end': 1.8}]
        with patch.object(speech, 'synthesize', side_effect=fake) as synth, patch.object(speech, 'audio_duration', return_value=2):
            speech.generate(self.root, self.p, self.data)
            self.assertEqual(self.s['seconds'], 5)
            speech.generate(self.root, self.p, self.data)
            self.assertEqual(synth.call_count, 1)
            self.s['narration'] = '她回过头。'
            speech.generate(self.root, self.p, self.data)
            self.assertEqual(synth.call_count, 2)

    def test_long_narration_preserved_but_not_truncated(self):
        self.s['narration'] = '长旁白'
        async def fake(text, voice, rate, path):
            path.write_bytes(b'audio')
            return [{'text': text, 'start': 0, 'end': 19}]
        with patch.object(speech, 'synthesize', side_effect=fake), patch.object(speech, 'audio_duration', return_value=20):
            with self.assertRaisesRegex(ValueError, '拆镜'):
                speech.generate(self.root, self.p, self.data)
        self.assertTrue((self.root / self.s['speech']['file']).exists())

    def approved(self, aid, refs=()):
        lib = read(self.root / 'assets.json')
        path = self.root / 'assets' / (aid + '.png')
        path.write_bytes(PNG)
        item = {'id': aid, 'kind': 'character' if aid.startswith('C') else 'frame',
                'prompt': aid, 'description': aid, 'references': list(refs)}
        candidate = {'id': 'take-' + aid, 'file': str(path.relative_to(self.root)),
                     'sha256': file_hash(path), 'fingerprint': art.signature(self.root, self.p, item), 'status': 'approved'}
        item.update(selected=candidate['id'], candidates=[candidate])
        lib['items'].append(item)
        save(self.root / 'assets.json', lib)
        return item

    def test_reference_setting_change_invalidates_derived_frame(self):
        self.approved('C01')
        self.approved('F001', ['C01'])
        art.approved_asset(self.root, self.p, 'F001')
        lib = read(self.root / 'assets.json')
        lib['items'][0]['description'] = 'changed costume'
        save(self.root / 'assets.json', lib)
        with self.assertRaises(ValueError):
            art.approved_asset(self.root, self.p, 'F001')

    def test_multi_image_edit_uses_approved_reference_bytes(self):
        self.approved('C01')
        self.approved('C02')
        frame = {'id': 'F001', 'kind': 'frame', 'prompt': 'combine Image 1 and Image 2', 'references': ['C01', 'C02']}
        body, url = art.image_body(self.root, self.p, frame, grok.DEFAULT)
        self.assertTrue(url.endswith('/images/edits'))
        self.assertEqual(len(body['images']), 2)
        self.assertEqual(body['images'][0]['type'], 'image_url')

    def test_corrupted_voice_file_is_rejected(self):
        self.s['narration'] = 'test'
        path = self.root / 'audio/test.mp3'
        path.write_bytes(b'a')
        words = self.root / 'audio/test.json'
        save(words, [])
        self.s['speech'] = {'input_hash': speech.speech_key(self.p, self.s), 'duration': 1,
                            'file': 'audio/test.mp3', 'words_file': 'audio/test.json',
                            'file_sha256': file_hash(path), 'words_file_sha256': file_hash(words)}
        path.write_bytes(b'b')
        with self.assertRaises(ValueError):
            speech.checked_speech(self.root, self.p, self.s)

    def test_caption_offsets_follow_final_timeline_and_lead(self):
        try:
            import pysubs2
        except ImportError:
            self.skipTest('pysubs2 not installed')
        self.p['tts']['lead_seconds'] = .2
        self.s.update(narration='Hello', seconds=2, highlights=['Hello'])
        path = self.root / 'audio/voice.mp3'
        path.write_bytes(b'fixture')
        words = self.root / 'audio/words.json'
        save(words, [{'text': 'Hello', 'start': .1, 'end': .8}])
        self.s['speech'] = {'input_hash': speech.speech_key(self.p, self.s), 'duration': 1,
                           'file': 'audio/voice.mp3', 'file_sha256': file_hash(path),
                           'words_file': 'audio/words.json', 'words_file_sha256': file_hash(words)}
        empty = dict(self.s, id='S000', narration='')
        timeline = [{'shot': 'S000', 'duration': 1.5}, {'shot': 'S001', 'duration': 2}]
        ass, srt = captions.make_subtitles(self.root, self.p, [empty, self.s], timeline, self.root / 'outputs/test')
        sub = pysubs2.load(str(srt))
        self.assertEqual((sub[0].start, sub[0].end), (1800, 2500))
        self.assertEqual(sub[0].plaintext, 'Hello')
        self.assertIn('\\c&H00FFFF&', ass.read_text())
        with self.assertRaisesRegex(ValueError, '截断'):
            captions.make_subtitles(self.root, self.p, [self.s], [{'shot':'S001','duration':.5}], self.root / 'outputs/short')


if __name__ == '__main__':
    unittest.main()
