import contextlib
import io
import sys
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import test_workflow as fixtures
from common import read, save
import budget
import video
import art


class BudgetRecovery(unittest.TestCase):
    setUp = fixtures.WorkflowTest.setUp
    tearDown = fixtures.WorkflowTest.tearDown
    review = fixtures.WorkflowTest.review
    cli = fixtures.WorkflowTest.cli

    def test_zero_budget_blocks_before_any_api_request(self):
        self.p['budget'] = {'authorized':True,'limit_usd':'0'}
        save(self.root/'project.json', self.p); self.review()
        with patch.dict('os.environ', {'TEST_VIDEO_KEY':'fake'}), patch.object(video,'request') as req:
            with self.assertRaisesRegex(ValueError,'预算不足'):
                self.cli('submit','S001')
        self.assertEqual(req.call_count,0)
        self.assertEqual(read(self.root/'tasks.json')['takes'],[])

    def test_missing_authorization_blocks_even_with_large_limit(self):
        self.p['budget']={'authorized':False,'limit_usd':'100'}
        with self.assertRaisesRegex(ValueError,'付费授权'):
            budget.reserve(self.root,self.p,'x','video','.1')

    def test_reservations_accumulate_and_uncertain_cost_is_not_refunded(self):
        self.p['budget']={'authorized':True,'limit_usd':'.20'}
        budget.reserve(self.root,self.p,'x','video','.10')
        budget.reserve(self.root,self.p,'y','image','.10')
        with self.assertRaises(ValueError):
            budget.reserve(self.root,self.p,'z','video','.01')
        self.assertEqual(str(budget.used(self.root)),'0.20')

    def test_invalid_amounts_and_duplicate_reservation_rejected(self):
        for amount in ('NaN','Infinity','-1',True):
            with self.assertRaises(ValueError): budget.money(amount)
        budget.reserve(self.root,self.p,'x','video','.1')
        with self.assertRaises(ValueError): budget.reserve(self.root,self.p,'x','video','.1')

    def test_video_401_is_rejected_not_ambiguous(self):
        with patch.dict('os.environ',{'TEST_VIDEO_KEY':'fake'}),patch.object(video,'request',side_effect=HTTPError('https://api.test',401,'Unauthorized',{},None)):
            with self.assertRaises(ValueError):self.cli('submit','S001')
        t=read(self.root/'tasks.json')['takes'][0]
        self.assertEqual((t['status'],t['http_status']),('submission_rejected',401))

    def test_image_401_is_rejected_not_ambiguous(self):
        save(self.root/'assets.json',{'items':[{'id':'C01','kind':'character','prompt':'portrait','references':[]}]})
        with patch.dict('os.environ',{'TEST_VIDEO_KEY':'fake'}),patch.object(art,'request',side_effect=HTTPError('https://api.test',401,'Unauthorized',{},None)),patch.object(sys,'argv',['art.py','generate',str(self.root),'C01']):
            with self.assertRaises(ValueError):art.main()
        self.assertEqual(read(self.root/'assets.json')['items'][0]['candidates'][0]['status'],'submission_rejected')

    def test_http_503_stays_unknown_and_keeps_reservation(self):
        with patch.dict('os.environ',{'TEST_VIDEO_KEY':'fake'}),patch.object(video,'request',side_effect=HTTPError('https://api.test',503,'Unavailable',{},None)):
            with self.assertRaises(ValueError):self.cli('submit','S001')
        self.assertEqual(read(self.root/'tasks.json')['takes'][0]['status'],'submission_unknown')
        self.assertEqual(str(budget.used(self.root)),'0.10')

    def test_recover_remote_id_without_source_files(self):
        save(self.root/'tasks.json',{'takes':[{'id':'T1','shot_id':'S001','status':'submission_unknown','provider':self.config}]})
        self.s['first_frame']='assets/removed.png';save(self.root/'shots.json',self.data)
        self.cli('recover','S001','--take','T1','--remote-id','remote-known','--note','已从控制台核实')
        t=read(self.root/'tasks.json')['takes'][0]
        self.assertEqual((t['remote_id'],t['status']),('remote-known','submitted'))
