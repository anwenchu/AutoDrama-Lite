"""Offline behavioral tests. Fake provider responses; never calls paid APIs."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/nc-drama/scripts'
sys.path.insert(0, str(SCRIPTS))
import check
import video
import edit
from common import read, save, file_hash, fingerprint, inputs, preflight, lock


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / 'project'
        check.init(self.root, creative_policy=None)
        (self.root / 'script.md').write_text('# 夜归\nB001 灯亮了。\n', encoding='utf-8')
        self.p = read(self.root / 'project.json')
        self.p.update(audio_mode='narration',story_mode='narrated')
        self.p['target_seconds'] = 2
        self.p['budget'] = {'authorized': True, 'limit_usd': '10'}
        save(self.root / 'project.json', self.p)
        self.s = {'id': 'S001', 'beat_refs': ['B001'], 'seconds': 2,
                  'purpose': '揭示回家', 'visual': '夜间走廊', 'action': '灯亮起',
                  'camera': '固定全景', 'start_state': '黑暗', 'end_state': '灯亮',
                  'characters': [], 'references': [], 'dialogue': [], 'prompt': '夜间走廊灯亮起，固定全景，仅环境音',
                  'selected_take': None, 'edit': {'in': 0, 'out': None}}
        self.data = {'schema_version': 1, 'script_sha256': file_hash(self.root / 'script.md'),
                     'required_beats': ['B001'], 'shots': [self.s]}
        save(self.root / 'shots.json', self.data)
        self.config = {'submit_url': 'https://api.test/jobs', 'poll_url': 'https://api.test/jobs/{task_id}',
                       'api_key_env': 'TEST_VIDEO_KEY', 'body': {'prompt': '$prompt'},
                       'task_id_path': 'id', 'status_path': 'status', 'video_url_path': 'video',
                       'success_values': ['done'], 'failure_values': ['failed'], 'cost_upper_bound_usd': '.10'}
        save(self.root / 'provider.json', self.config)
        self.review()
        import workflow
        workflow.configure(self.root,self.p,self.data,{
            'brief':{'format':'offline technical fixture','audience':'test','promise':'light comes on',
                     'dramatic_engine':'darkness to light','review_route':'synthetic offline fixture',
                     'must_have':['light'],'forbidden':['real network']},
            'pilot_shots':['S001'],'pilot_reason':'single-shot fixture','batches':[],'handoffs':[]})
        workflow.authorize(self.root,self.p,self.data,['S001'],'.10','offline explicit first-request fixture')
        self.review()  # Bind stage reviews to the configured fixture production plan.

    def tearDown(self):
        self.temp.cleanup()

    def review(self):
        from review import record
        for stage in ('script','art','director','preflight'):
            record(self.root,self.p,self.data,stage,'pass','离线测试夹具，已核对对应结构与引用',[])
        import workflow
        w=workflow.state(self.root)
        if w.get('plan') and not read(self.root/'tasks.json')['takes']:
            workflow.configure(self.root,self.p,self.data,w['plan'])
            workflow.authorize(self.root,self.p,self.data,['S001'],'.10','updated synthetic offline fixture scope')

    def cli(self, *args):
        if args[0]=='approve':
            import workflow
            root,p,data=__import__('common').load(self.root)
            sid=args[1];tasks=read(root/'tasks.json')['takes']
            tid=args[args.index('--take')+1] if '--take' in args else next(t['id'] for t in reversed(tasks) if t['shot_id']==sid)
            t=next(t for t in tasks if t['id']==tid)
            w=workflow.state(root)
            # The test uses synthetic bytes, not an assertion of real media quality.
            report={'kind':'take','verdict':'pass','reviewer':'codex','take':tid,'media':t['file'],
                    'note':'synthetic offline fixture only','checks':{k:{'status':'pass','evidence':'synthetic offline test evidence'} for k in workflow.required_checks(p,w,'take')}}
            try:workflow.inspect(root,p,data,report)
            except ValueError:pass  # Existing stale-input tests exercise video.approve itself.
        with patch.object(sys, 'argv', ['video.py', args[0], str(self.root), *args[1:]]), contextlib.redirect_stdout(io.StringIO()):
            video.main()

    def submit(self):
        with patch.dict('os.environ', {'TEST_VIDEO_KEY': 'not-a-real-key'}), patch.object(video, 'request', return_value={'id': 'remote-1'}):
            self.cli('submit', 'S001')

    def test_script_change_invalidates_review(self):
        (self.root / 'script.md').write_text('B001 改了', encoding='utf-8')
        with self.assertRaises(ValueError):
            preflight(self.root, self.p, self.data)

    def test_missing_beat_detected_even_if_manifest_omits_it(self):
        (self.root / 'script.md').write_text('B001 灯亮。\nB002 人离开。', encoding='utf-8')
        self.data['script_sha256'] = file_hash(self.root / 'script.md')
        self.assertTrue(any('实际节拍' in e for e in check.validate(self.root, self.p, self.data)))

    def test_reference_bytes_invalidate_fingerprint(self):
        (self.root / 'assets/ref.png').write_bytes(b'old')
        self.s['references'] = ['assets/ref.png']
        old = inputs(self.root, self.p, self.s)
        (self.root / 'assets/ref.png').write_bytes(b'new')
        self.assertNotEqual(old, inputs(self.root, self.p, self.s))

    def test_edit_does_not_invalidate_generation(self):
        old = inputs(self.root, self.p, self.s)
        self.s['edit'] = {'in': 1, 'out': 2}
        self.assertEqual(old, inputs(self.root, self.p, self.s))

    def test_duplicate_submit_blocked(self):
        self.submit()
        with self.assertRaises(ValueError):
            self.cli('submit', 'S001', '--retake')

    def test_unknown_submission_blocks_resubmit(self):
        with patch.dict('os.environ', {'TEST_VIDEO_KEY': 'fake'}), patch.object(video, 'request', side_effect=TimeoutError):
            with self.assertRaises(ValueError):
                self.cli('submit', 'S001')
        self.assertEqual(read(self.root / 'tasks.json')['takes'][0]['status'], 'submission_unknown')
        with self.assertRaises(ValueError):
            self.cli('submit', 'S001', '--retake')

    def test_download_failure_preserves_remote_task(self):
        self.submit()
        with patch.object(video, 'request', return_value={'status': 'done', 'video': 'https://media.test/v.mp4'}):
            self.cli('poll', 'S001')
        with patch.object(video.urllib.request, 'urlopen', side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                self.cli('download', 'S001')
        t = read(self.root / 'tasks.json')['takes'][0]
        self.assertEqual((t['remote_id'], t['status']), ('remote-1', 'remote_succeeded'))
        self.assertFalse(list((self.root / 'videos').glob('*.part')))

    def test_import_approve_then_prompt_change_rejects_take(self):
        source = Path(self.temp.name) / 'test.mp4'
        source.write_bytes(b'media-fixture')
        with patch.object(video, 'probe', return_value={'duration': 2, 'audio': False}):
            self.cli('import', 'S001', str(source))
        self.cli('approve', 'S001', '--note', '离线测试中的检查记录')
        data = read(self.root / 'shots.json')
        self.assertIsNotNone(data['shots'][0]['selected_take'])
        data['shots'][0]['prompt'] += '改动'
        save(self.root / 'shots.json', data)
        with self.assertRaises(ValueError):
            self.cli('approve', 'S001', '--note', '旧素材')

    def test_formal_export_rejects_missing_shot(self):
        with patch.object(sys, 'argv', ['edit.py', str(self.root)]):
            with self.assertRaisesRegex(ValueError, '缺少当前版本'):
                edit.main()

    def test_project_lock_blocks_parallel_mutation(self):
        with lock(self.root):
            with self.assertRaises(ValueError):
                with lock(self.root):
                    pass


if __name__ == '__main__':
    unittest.main()
