"""Offline provider contracts, using synthetic plans and no network."""
import contextlib
import io
import json
import os
import sys
import types
import unittest
from unittest.mock import Mock, patch

import test_workflow as fixtures
import auto_flow
import check
from common import read, save
import grok
import seedance
import video
import workflow


class SeedanceTests(unittest.TestCase):
    setUp = fixtures.WorkflowTest.setUp
    tearDown = fixtures.WorkflowTest.tearDown
    review = fixtures.WorkflowTest.review
    cli = fixtures.WorkflowTest.cli

    def configure(self, *, frame=False, **overrides):
        self.p.update(target_seconds=5, audio_mode='native')
        self.s['seconds'] = 5
        if frame:
            self.s['first_frame'] = 'assets/first.png'
            (self.root/'assets/first.png').write_bytes(b'\x89PNG\r\n\x1a\nfixture')
        save(self.root/'provider.json', dict(seedance.DEFAULT, **overrides))
        save(self.root/'project.json', self.p)
        save(self.root/'shots.json', self.data)
        self.review()

    def test_init_validates_pair_before_touching_project(self):
        root = self.root.parent/'init'
        fast = 'doubao-seedance-2-0-fast-260128'
        with self.assertRaisesRegex(ValueError, '分辨率'):
            check.init(root, model=fast, resolution='1080p')
        self.assertFalse(root.exists())
        check.init(root, model=fast, resolution='480p')
        self.assertEqual(read(root/'provider.json'), dict(seedance.DEFAULT, model=fast, resolution='480p'))
        self.assertNotIn('budget', read(root/'project.json'))

    def test_switch_only_rebinds_current_automatic_plan(self):
        self.configure()
        auto_flow.configure(self.root,self.p,'用户授权自动制作')
        before = workflow.state(self.root)
        files = [self.root/name for name in ('reviews.json','tasks.json','shots.json')]
        snapshots = [p.read_bytes() for p in files]
        workflow.switch_provider(self.root,grok.DEFAULT)
        self.assertEqual(read(self.root/'provider.json'),grok.DEFAULT)
        self.assertEqual(workflow.ready(self.root,self.p,self.data),
                         dict(before,binding=workflow.project_binding(self.root,self.p)))
        self.assertEqual([p.read_bytes() for p in files],snapshots)
        (self.root/'script.md').write_text('changed')
        with self.assertRaisesRegex(ValueError,'过期'):
            workflow.switch_provider(self.root,seedance.DEFAULT)
        self.assertEqual(read(self.root/'provider.json'),grok.DEFAULT)

    def test_legacy_switch_requires_matching_receipt_and_unchanged_script(self):
        self.configure()
        auto_flow.configure(self.root,self.p,'用户授权自动制作')
        before = workflow.state(self.root)
        old = read(self.root/'provider.json')
        save(self.root/'provider.json', grok.DEFAULT)
        with self.assertRaisesRegex(ValueError,'过期'):
            workflow.switch_provider(self.root,grok.DEFAULT)
        task = dict(managed_job_id='j',remote_id='r',provider=old,provider_hash=workflow.digest(old))
        save(self.root/'tasks.json',{'takes':[task]})
        script = self.root/'script.md'
        original = script.read_bytes()
        script.write_text('changed')
        with self.assertRaisesRegex(ValueError,'过期'):
            workflow.switch_provider(self.root,grok.DEFAULT)
        script.write_bytes(original)
        workflow.switch_provider(self.root,grok.DEFAULT)
        self.assertEqual(workflow.ready(self.root,self.p,self.data),
                         dict(before,binding=workflow.project_binding(self.root,self.p)))
        self.assertEqual(read(self.root/'tasks.json')['takes'],[task])

    def test_managed_plan_uses_native_evidence_and_prints_no_frame_data(self):
        self.configure(frame=True, resolution='1080p')
        package = types.ModuleType('video_flow')
        payment = types.ModuleType('video_flow.payment')
        payment.request_evidence = Mock(return_value={'hash': 'request'})
        with patch.dict(sys.modules, {'video_flow': package, 'video_flow.payment': payment}), \
             patch.object(sys,'argv',['video.py','plan',str(self.root),'S001','--managed-plan']), \
             contextlib.redirect_stdout(io.StringIO()) as out:
            video.main()
        result = json.loads(out.getvalue())
        config, body, current = payment.request_evidence.call_args.args
        self.assertEqual(current,video.inputs(self.root,self.p,self.s))
        self.assertEqual(result['_managed_request'],{'hash':'request'})
        self.assertNotIn('base64',out.getvalue())
        self.assertNotIn('content',result)
        self.assertIn('image',result)
        self.assertEqual(result['aspect_ratio'],self.p['ratio'])
        self.assertEqual(body, {
            'model':config['model'], 'resolution':'1080p', 'duration':5,
            'ratio':self.p['ratio'], 'generate_audio':True,
            'content':[{'type':'text','text':result['prompt']},
                       {'type':'image_url','role':'first_frame','image_url':{
                           'url':grok.data_uri(self.root/'assets/first.png')}}]})
        self.assertEqual(result['prompt'],grok.build_body(self.root,self.p,self.s,grok.DEFAULT)['prompt'])

    def test_submit_and_recover_with_original_provider_after_switch(self):
        self.configure()
        with patch.dict(os.environ, {'ARK_API_KEY':'fixture'}), \
             patch.object(video,'request',return_value={'id':'old-task'}) as submit:
            self.cli('submit','S001')
        url, config, native = submit.call_args.args
        self.assertEqual((url,config),(seedance.TASKS,seedance.DEFAULT))
        self.assertEqual([item['type'] for item in native['content']],['text'])
        self.assertTrue(native['generate_audio'])
        self.assertEqual(read(self.root/'tasks.json')['takes'][0]['provider'],seedance.DEFAULT)
        save(self.root/'provider.json',grok.DEFAULT)
        (self.root/'.env').write_text('ARK_API_KEY=snapshot\nXAI_API_KEY=unused\n')
        with patch.dict(os.environ, {}, clear=True), patch.object(video,'request') as poll:
            poll.return_value={'id':'different','status':'succeeded'}
            with self.assertRaisesRegex(ValueError,'ID'): self.cli('poll','S001')
            self.assertEqual(read(self.root/'tasks.json')['takes'][0]['status'],'submitted')
            self.assertEqual(os.environ.get('ARK_API_KEY'),'snapshot')
            self.assertNotIn('XAI_API_KEY',os.environ)
            poll.return_value={'status':'running'}
            self.cli('poll','S001')
            self.assertEqual(poll.call_args.args,(seedance.TASKS+'/old-task',seedance.DEFAULT))
            poll.return_value={'id':'old-task','status':'succeeded','content':{'video_url':'https://media.test/clip'}}
            self.cli('poll','S001')
        take = read(self.root/'tasks.json')['takes'][0]
        self.assertEqual((take['status'],take['url']),('remote_succeeded','https://media.test/clip'))
        self.assertFalse((self.root/'charges.json').exists())

    def test_terminal_status_and_no_resubmission(self):
        self.configure()
        for status in ('failed','cancelled','expired'):
            task = dict(id='T1',shot_id='S001',status='submitted',provider=seedance.DEFAULT,remote_id='old')
            save(self.root/'tasks.json',{'takes':[task]})
            with self.subTest(status=status), patch.object(video,'request',return_value={'status':status}) as req:
                self.cli('poll','S001')
                self.assertEqual(read(self.root/'tasks.json')['takes'][0]['status'],'failed')
                with self.assertRaisesRegex(ValueError,'已有结果'): self.cli('submit','S001')
                req.assert_called_once()

    def test_validation_and_review_gates(self):
        self.configure()
        for n in (3,16,4.5,True,None):
            with self.subTest(seconds=n), self.assertRaisesRegex(ValueError,'4–15'):
                video.build_request(self.root,self.p,dict(self.s,seconds=n),seedance.DEFAULT)
        for n in (4,15):
            plan,body = video.build_request(self.root,self.p,dict(self.s,seconds=n),seedance.DEFAULT)
            self.assertEqual(plan['duration'],body['duration'])
        with self.assertRaisesRegex(ValueError,'官方接口'):
            video.build_request(self.root,self.p,self.s,dict(seedance.DEFAULT,submit_url='https://example.test'))
        with self.assertRaisesRegex(ValueError,'官方接口'):
            video.build_request(self.root,self.p,self.s,dict(grok.DEFAULT,submit_url='https://example.test'))
        with self.assertRaisesRegex(ValueError,'不能切换'):
            video.build_request(self.root,dict(self.p,story_mode='dialogue',audio_mode='narration'),self.s,seedance.DEFAULT)
        self.s['prompt'] += '未经复审的修改'
        save(self.root/'shots.json',self.data)
        with patch.dict(os.environ, {'ARK_API_KEY':'fixture'}), patch.object(video,'request') as req:
            with self.assertRaisesRegex(ValueError,'审查'): self.cli('submit','S001')
            req.assert_not_called()
        self.assertEqual(read(self.root/'tasks.json')['takes'],[])
