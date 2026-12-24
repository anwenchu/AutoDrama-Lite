import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import test_workflow as fixtures
from common import read, save
import video


class SubmissionRecovery(unittest.TestCase):
    setUp = fixtures.WorkflowTest.setUp
    tearDown = fixtures.WorkflowTest.tearDown
    review = fixtures.WorkflowTest.review
    cli = fixtures.WorkflowTest.cli

    def test_legacy_cost_fields_are_ignored_and_ledger_is_untouched(self):
        self.p['budget'] = {'authorized': False, 'limit_usd': '0'}
        save(self.root/'project.json', self.p)
        save(self.root/'provider.json', dict(self.config, cost_upper_bound_usd='invalid'))
        self.review()
        ledger = self.root/'charges.json'
        ledger.write_bytes(b'historical data')
        with patch.dict('os.environ',{'TEST_VIDEO_KEY':'fake'}),patch.object(video,'request',return_value={'id':'existing'}):
            self.cli('submit','S001')
        self.assertEqual(ledger.read_bytes(), b'historical data')
        self.assertEqual(read(self.root/'tasks.json')['takes'][0]['status'], 'submitted')

    def test_video_401_is_rejected_not_ambiguous(self):
        with patch.dict('os.environ',{'TEST_VIDEO_KEY':'fake'}),patch.object(video,'request',side_effect=HTTPError('https://api.test',401,'Unauthorized',{},None)):
            with self.assertRaises(ValueError):self.cli('submit','S001')
        t=read(self.root/'tasks.json')['takes'][0]
        self.assertEqual((t['status'],t['http_status']),('submission_rejected',401))

    def test_http_503_stays_unknown_and_consumes_grant(self):
        with patch.dict('os.environ',{'TEST_VIDEO_KEY':'fake'}),patch.object(video,'request',side_effect=HTTPError('https://api.test',503,'Unavailable',{},None)):
            with self.assertRaises(ValueError):self.cli('submit','S001')
        self.assertEqual(read(self.root/'tasks.json')['takes'][0]['status'],'submission_unknown')
        task = read(self.root/'tasks.json')['takes'][0]
        grant = next(g for g in read(self.root/'workflow.json')['grants'] if g['id'] == task['workflow_grant'])
        self.assertEqual(grant['consumed']['S001'], {'request': task['id']})
        self.assertFalse((self.root/'charges.json').exists())

    def test_recover_remote_id_without_source_files(self):
        save(self.root/'tasks.json',{'takes':[{'id':'T1','shot_id':'S001','status':'submission_unknown','provider':self.config}]})
        self.s['first_frame']='assets/removed.png';save(self.root/'shots.json',self.data)
        self.cli('recover','S001','--take','T1','--remote-id','remote-known','--note','已从控制台核实')
        t=read(self.root/'tasks.json')['takes'][0]
        self.assertEqual((t['remote_id'],t['status']),('remote-known','submitted'))
