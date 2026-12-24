import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/nc-drama/scripts'
sys.path.insert(0, str(SCRIPTS))
from auto_flow import configure, enabled
from workflow import require_submission

class AutoModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.p = {}
        (self.root/'tasks.json').write_text('{"takes":[]}', encoding='utf-8')
    def tearDown(self): self.tmp.cleanup()
    def test_auto_mode_requires_explicit_authorization(self):
        self.assertFalse(enabled(self.p))
        with self.assertRaises(ValueError): configure(self.root, self.p, '')
        configure(self.root, self.p, '用户创建项目时授权自动制作')
        self.assertTrue(enabled(self.p))
        self.assertNotIn('retake_budget_usd', self.p['auto_flow'])

    def test_same_issue_limited_without_affecting_different_issue(self):
        configure(self.root,self.p,'明确授权')
        takes=[{'id':'old','shot_id':'S1','status':'downloaded'}, {'id':'r1','shot_id':'S1','auto_issue':'hands','status':'downloaded'}, {'id':'r2','shot_id':'S1','auto_issue':'hands','status':'downloaded'}]
        (self.root/'tasks.json').write_text(json.dumps({'takes':takes}),encoding='utf-8')
        with patch('workflow.ready',return_value={'hold':None,'grants':[]}), patch('workflow.check_graphics'):
            with self.assertRaisesRegex(ValueError,'上限'): require_submission(self.root,self.p,{}, {'id':'S1'},True,issue_key='hands')
            with self.assertRaisesRegex(ValueError,'一次性重拍'):
                require_submission(self.root,self.p,{}, {'id':'S1'},True,issue_key='lighting')
            self.assertEqual(require_submission(self.root,self.p,{}, {'id':'S1'},True,issue_key='lighting',confirmed_retake=True),'auto-flow')
            with self.assertRaisesRegex(ValueError,'问题标识'): require_submission(self.root,self.p,{}, {'id':'S1'},True)

    def test_explicit_rejection_can_retry_initial_but_unknown_cannot(self):
        configure(self.root,self.p,'明确授权')
        with patch('workflow.ready',return_value={'hold':None,'grants':[]}), patch('workflow.check_graphics'):
            (self.root/'tasks.json').write_text(json.dumps({'takes':[{'id':'x','shot_id':'S1','status':'submission_rejected'}]}),encoding='utf-8')
            self.assertEqual(require_submission(self.root,self.p,{}, {'id':'S1'},False),'auto-flow')
            (self.root/'tasks.json').write_text(json.dumps({'takes':[{'id':'x','shot_id':'S1','status':'submission_unknown'}]}),encoding='utf-8')
            with self.assertRaises(ValueError): require_submission(self.root,self.p,{}, {'id':'S1'},False)

    def test_auto_review_records_failure_and_uninspected_without_clearing_existing_hold(self):
        from workflow import inspect
        configure(self.root,self.p,'明确授权')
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
