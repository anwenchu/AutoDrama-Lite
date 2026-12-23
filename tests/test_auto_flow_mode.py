import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/nc-drama/scripts'
sys.path.insert(0, str(SCRIPTS))
from auto_flow import configure, enabled
from budget import reserve, used
from workflow import require_submission

class AutoModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.p = {'budget': {'authorized':False, 'limit_usd':'0'}}
        (self.root/'tasks.json').write_text('{"takes":[]}', encoding='utf-8')
    def tearDown(self): self.tmp.cleanup()
    def test_explicit_opt_in_and_only_retake_consumes_budget(self):
        self.assertFalse(enabled(self.p))
        with self.assertRaises(ValueError): configure(self.root, self.p, 1, '')
        configure(self.root, self.p, '0.2', '用户创建项目时授权自动制作')
        reserve(self.root, self.p, 'initial', 'video', '.9')
        reserve(self.root, self.p, 'r1', 'video', '.12', retake=True)
        self.assertEqual(str(used(self.root, retakes_only=True)), '0.12')
        with self.assertRaises(ValueError): reserve(self.root, self.p, 'r2', 'video', '.09', retake=True)
        with self.assertRaises(ValueError): reserve(self.root, self.p, 'r1', 'video', '.01', retake=True)
    def test_same_issue_limited_without_affecting_different_issue(self):
        configure(self.root,self.p,1,'明确授权')
        takes=[{'id':'old','shot_id':'S1','status':'downloaded'}, {'id':'r1','shot_id':'S1','auto_issue':'hands','status':'downloaded'}, {'id':'r2','shot_id':'S1','auto_issue':'hands','status':'downloaded'}]
        (self.root/'tasks.json').write_text(json.dumps({'takes':takes}),encoding='utf-8')
        with patch('workflow.ready',return_value={'hold':None}), patch('workflow.check_graphics'):
            with self.assertRaisesRegex(ValueError,'上限'): require_submission(self.root,self.p,{}, {'id':'S1'},True,'.1',issue_key='hands')
            self.assertEqual(require_submission(self.root,self.p,{}, {'id':'S1'},True,'.1',issue_key='lighting'),'auto-flow')
            with self.assertRaisesRegex(ValueError,'问题标识'): require_submission(self.root,self.p,{}, {'id':'S1'},True,'.1')

    def test_explicit_rejection_can_retry_initial_but_unknown_cannot(self):
        configure(self.root,self.p,1,'明确授权')
        with patch('workflow.ready',return_value={'hold':None}), patch('workflow.check_graphics'):
            (self.root/'tasks.json').write_text(json.dumps({'takes':[{'id':'x','shot_id':'S1','status':'submission_rejected'}]}),encoding='utf-8')
            self.assertEqual(require_submission(self.root,self.p,{}, {'id':'S1'},False,'.1'),'auto-flow')
            (self.root/'tasks.json').write_text(json.dumps({'takes':[{'id':'x','shot_id':'S1','status':'submission_unknown'}]}),encoding='utf-8')
            with self.assertRaises(ValueError): require_submission(self.root,self.p,{}, {'id':'S1'},False,'.1')

    def test_stale_pricing_auto_uses_service_quote_legacy_remains_blocked(self):
        import types
        from budget import quote
        config={'kind':'grok','pricing':{'verified_at':'2020-01-01'}}
        body={'model':'grok-imagine-video-1.5-lite','resolution':'480p','duration':5,'image':{'url':'test'}}
        with self.assertRaisesRegex(ValueError,'价格快照'): quote(config,'video',body)
        fake=types.ModuleType('video_flow.pricing');fake.quote=lambda *args: {'amount':'0.11'}
        package=types.ModuleType('video_flow');package.__path__=[]
        with patch.dict(sys.modules,{'video_flow':package,'video_flow.pricing':fake}):
            self.assertEqual(str(quote(config,'video',body,auto=True)),'0.11')

    def test_only_proven_rejection_releases_reserved_retake(self):
        from budget import settle_explicit_rejection, used
        configure(self.root,self.p,'.2','明确授权')
        reserve(self.root,self.p,'r1','video','.12',retake=True)
        with self.assertRaises(ValueError): settle_explicit_rejection(self.root,'r1',503)
        self.assertEqual(str(used(self.root,retakes_only=True)),'0.12')
        settle_explicit_rejection(self.root,'r1',429)
        self.assertEqual(str(used(self.root,retakes_only=True)),'0')
        reserve(self.root,self.p,'r2','video','.12',retake=True)

    def test_auto_review_records_failure_and_uninspected_without_clearing_existing_hold(self):
        from workflow import inspect
        configure(self.root,self.p,1,'明确授权')
        (self.root/'videos').mkdir();(self.root/'videos/t.mp4').write_bytes(b'fixture')
        (self.root/'tasks.json').write_text(json.dumps({'takes':[{'id':'T1','shot_id':'S1','status':'downloaded','file':'videos/t.mp4'}]}))
        data={'shots':[{'id':'S1'}]}; report={'kind':'take','take':'T1','media':'videos/t.mp4','verdict':'fail','reviewer':'codex','note':'测试发现问题'}
        w={'revision':'r1','reviews':[],'hold':{'reason':'已有未知任务'}}
        with patch('workflow.ready',return_value=w), patch('workflow.take_binding',return_value='binding'):
            inspect(self.root,self.p,data,report)
            self.assertEqual(w['hold']['reason'],'已有未知任务')
            report['verdict']='uninspected';report['note']='没有实际视听'
            inspect(self.root,self.p,data,report)
            self.assertEqual(w['reviews'][-1]['verdict'],'uninspected')
        w2={'revision':'r1','reviews':[]}
        with patch('workflow.ready',return_value=w2), patch('workflow.take_binding',return_value='binding'):
            report['verdict']='fail';inspect(self.root,self.p,data,report)
            self.assertNotIn('hold',w2)
