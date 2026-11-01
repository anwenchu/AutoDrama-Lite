"""Regression cases reproduced during the professional review; all network calls mocked."""
import contextlib
import io
import sys
import unittest
from unittest.mock import patch
import test_workflow as fixtures
import test_narration as narration_fixtures
import check
import video
import art
import speech
from common import read, save, file_hash, inputs


class Regressions(unittest.TestCase):
    setUp = fixtures.WorkflowTest.setUp
    tearDown = fixtures.WorkflowTest.tearDown
    review = fixtures.WorkflowTest.review
    cli = fixtures.WorkflowTest.cli
    submit = fixtures.WorkflowTest.submit
    approved = narration_fixtures.NarrationTest.approved

    def test_rebinding_replaces_frame_ref_and_preserves_history(self):
        self.approved('F001'); self.approved('F002')
        for aid in ('F001', 'F002'):
            with patch.object(sys, 'argv', ['art.py', 'bind', str(self.root), aid, 'S001']), contextlib.redirect_stdout(io.StringIO()):
                art.main()
        data = read(self.root / 'shots.json')
        self.assertEqual(data['shots'][0]['art_refs'], ['F002'])
        self.assertEqual(data['shots'][0]['frame_history'], ['assets/F001.png'])
        self.assertFalse(check.validate(self.root, self.p, data))

    def test_poll_survives_deleted_source_reference(self):
        ref = self.root / 'assets/ref.png'; ref.write_bytes(b'fixture')
        self.s['first_frame'] = 'assets/ref.png'
        save(self.root / 'shots.json', self.data); self.review(); self.submit(); ref.unlink()
        with patch.object(video, 'request', return_value={'status': 'done', 'video': 'https://media.test/out.mp4'}) as req:
            self.cli('poll', 'S001')
        self.assertEqual(req.call_count, 1)
        self.assertEqual(read(self.root/'tasks.json')['takes'][0]['status'], 'remote_succeeded')

    def test_direct_frame_import_replaces_library_binding(self):
        self.approved('C01'); self.approved('F001')
        self.s.update(first_frame='assets/F001.png', art_refs=['C01','F001'])
        save(self.root/'shots.json',self.data)
        def stored(root,raw,c):
            path=root/'assets/new.png';path.write_bytes(raw)
            c.update(file='assets/new.png')
        with patch.object(art,'store_image',side_effect=stored):
            self.cli('frame','S001',str(self.root/'assets/F001.png'))
        s=read(self.root/'shots.json')['shots'][0]
        self.assertEqual(s['art_refs'],['C01'])
        self.assertEqual(s['first_frame'],'assets/new.png')
        self.assertEqual(s['frame_history'],['assets/F001.png'])

    def test_cached_voice_preserves_director_timing(self):
        self.s.update(narration='她停下。', seconds=10)
        async def fake(text, voice, rate, path):
            path.write_bytes(b'voice'); return [{'text':text, 'start':.1, 'end':1.8}]
        with patch.object(speech, 'synthesize', side_effect=fake) as synth, patch.object(speech, 'audio_duration', return_value=2):
            speech.generate(self.root, self.p, self.data)
            speech.generate(self.root, self.p, self.data)
        self.assertEqual(synth.call_count, 1)
        self.assertEqual(self.s['seconds'], 10)

    def test_narration_only_edit_does_not_invalidate_picture(self):
        before = inputs(self.root, self.p, self.s)
        self.s['narration'] = '修改旁白但画面和时长不变'
        self.assertEqual(before, inputs(self.root, self.p, self.s))

    def test_can_select_older_valid_take(self):
        path = self.root/'videos/old.mp4'; path.write_bytes(b'old')
        save(self.root/'tasks.json', {'takes':[
            {'id':'old', 'shot_id':'S001', 'status':'downloaded', 'fingerprint':inputs(self.root,self.p,self.s),
             'file':'videos/old.mp4', 'sha256':file_hash(path)},
            {'id':'new', 'shot_id':'S001', 'status':'failed'}]})
        self.cli('approve','S001','--take','old','--note','检查过较早版本，可用')
        self.assertEqual(read(self.root/'shots.json')['shots'][0]['selected_take'],'old')

    def test_image_download_does_not_require_unchanged_parent(self):
        self.approved('C01');frame=self.approved('F001',['C01'])
        lib=read(self.root/'assets.json')
        c=lib['items'][1]['candidates'][0]
        cache=self.root/'assets/cached.response';cache.write_bytes(b'cached-result')
        c.update(status='remote_succeeded',cached='assets/cached.response')
        lib['items'][0]['description']='changed parent'
        save(self.root/'assets.json',lib)
        def stored(root,raw,candidate):candidate['status']='downloaded'
        with patch.object(art,'store_image',side_effect=stored) as store,patch.object(sys,'argv',['art.py','download',str(self.root),'F001']),contextlib.redirect_stdout(io.StringIO()):
            art.main()
        store.assert_called_once()
