"""Offline behavioral checks for contracts; synthetic evidence never asserts artistic quality."""
import copy
import tempfile
import unittest
from pathlib import Path
import test_workflow as fixtures
import quality, check, review
from common import read, save, file_hash


class CreativeQuality(unittest.TestCase):
    review = fixtures.WorkflowTest.review
    setUp = fixtures.WorkflowTest.setUp
    tearDown = fixtures.WorkflowTest.tearDown

    def prepare(self):
        quality.enable(self.root, self.p)
        self.creative = {'version':1, 'script_sha256':file_hash(self.root/'script.md'),
            'story':{'audience':'成年人', 'language':'中文', 'viewing_promise':'夜归时发现家中有人等待',
                'premise':'以灯光揭示被隐藏的等待', 'opening_hook':'黑暗走廊突然亮灯',
                'escalation':'灯光暴露门口未取走的行李', 'climax':'门内的人决定开门',
                'payoff':'等待终于得到回应', 'emotional_arc':'戒备转为愿意靠近'},
            'characters':[], 'beats':[{'id':'B001','scene':'夜间走廊', 'objective':'建立门后的悬念',
                'opposition':'黑暗遮挡门口物件', 'action':'灯亮起', 'turn':'门口行李显露', 'consequence':'观众开始追问谁在等候'}]}
        save(self.root/'creative.json', self.creative)
        self.s.update(cinema={'scene':'offline fixture','dramatic_change':'darkness to visible light', 'staging':'stationary empty hallway','camera_motivation':'locked to witness lamp','cut_motivation':'end after lamp illuminates','reaction_time':'no speaking actor','screen_treatment':'no interface'}, performance=[], sound={'ambience':'走廊远处低频通风声', 'foreground':'开关声后只剩脚步',
            'music':'本镜不进入音乐，保留未知感','silence':'开门前停一拍','bridge':'通风声延续至门内'},
            execution={'risk':'low','strategy':'固定机位单次灯光变化','fallback':'实拍开关与走廊反应切镜',
                       'capability_evidence':'离线测试夹具，不宣称生产模型已验证'})
        quality.compile_prompts(self.root,self.p,self.data)
        self.data=read(self.root/'shots.json');self.s=self.data['shots'][0]

    def report(self,stage='script'):
        return {'stage':stage,'binding':quality.binding(self.root,self.p,self.data,stage),
            'verdict':'pass','reviewer':'codex','summary':'离线合成结构测试，不是剧作质量结论',
            'checks':{k:{'status':'pass','evidence':[{'ref':'B001' if stage=='script' else 'S001',
            'observation':'测试引用绑定与失效机制，不主张实际观众反馈'}]} for k in quality.CRITERIA[stage]},'findings':[]}

    def test_new_gate_blocks_network_and_budget_reservation(self):
        from unittest.mock import patch
        import sys, video
        quality.enable(self.root,self.p)
        with patch.dict('os.environ',{'TEST_VIDEO_KEY':'fake'}), patch.object(video,'request') as request, patch.object(sys,'argv',['video.py','submit',str(self.root),'S001']):
            with self.assertRaises(ValueError):video.main()
        request.assert_not_called()
        self.assertFalse((self.root/'charges.json').exists())

    def test_current_contract_and_evidence_reach_mocked_provider(self):
        from unittest.mock import patch
        import sys, video, workflow
        self.prepare()
        workflow.configure(self.root,self.p,self.data,workflow.state(self.root)['plan'])
        for stage in ('script','director'):
            quality.assess(self.root,self.p,self.data,self.report(stage))
            review.record(self.root,self.p,self.data,stage,'pass','offline current-input fixture',[])
        review.record(self.root,self.p,self.data,'art','pass','offline art fixture',[])
        review.record(self.root,self.p,self.data,'preflight','pass','offline complete gate fixture',[])
        workflow.authorize(self.root,self.p,self.data,['S001'],'.10','synthetic offline authorization')
        with patch.dict('os.environ',{'TEST_VIDEO_KEY':'fake'}), patch.object(video,'request',return_value={'id':'mock-remote'}) as request, patch.object(sys,'argv',['video.py','submit',str(self.root),'S001']):
            video.main()
        self.assertEqual(request.call_count,1)
        task=read(self.root/'tasks.json')['takes'][0]
        self.assertEqual(task['remote_id'],'mock-remote')
        self.assertNotIn(quality.MARKER,self.data['shots'][0]['prompt'])

    def test_cinematic_intent_is_required_before_director_pass(self):
        self.prepare()
        self.data['shots'][0].pop('cinema')
        with self.assertRaisesRegex(ValueError, 'cinema'):
            quality.validate_direction(self.p,self.data)

    def test_short_dialogue_requires_specific_editorial_justification(self):
        self.prepare()
        shot=self.data['shots'][0]
        shot['seconds']=1
        shot['dialogue']=[{'text':'是','addressee':'C02','intent':'respond','delivery_notes':'spoken','listener_reaction':'pause'}]
        with self.assertRaisesRegex(ValueError,'short_shot_reason'):
            quality.validate_direction(self.p,self.data)

    def test_preflight_status_stales_when_new_script_review_is_missing(self):
        self.assertEqual(review.stage_status(self.root,self.p,self.data,'preflight'),'pass')
        quality.enable(self.root,self.p)
        self.assertEqual(review.stage_status(self.root,self.p,self.data,'preflight'),'stale')

    def test_provider_receives_authored_prompt_without_audit_json(self):
        import grok
        self.prepare()
        shot=self.data['shots'][0]
        body=grok.build_body(self.root,self.p,shot,{'model':'fake','resolution':'720p'})
        self.assertIn('夜间走廊灯亮起',body['prompt'])
        self.assertNotIn(quality.MARKER,body['prompt'])
        self.assertNotIn('capability_evidence',body['prompt'])
        self.assertNotIn(quality.MARKER,shot['prompt'])

    def test_stale_or_malformed_contract_cannot_reach_provider(self):
        import grok
        self.prepare()
        shot=self.data['shots'][0]
        shot['prompt']+='\n\n'+quality.prompt_block(self.p,shot)
        shot['sound']['ambience']='changed after compilation'
        with self.assertRaisesRegex(ValueError,'损坏或过期'):
            grok.build_body(self.root,self.p,shot,{'model':'fake','resolution':'720p'})

    def test_dialogue_only_in_metadata_cannot_reach_provider(self):
        import grok
        self.prepare()
        shot=self.data['shots'][0]
        shot['dialogue']=[{'text':'你又在弄这个？'}]
        shot['prompt']=shot['prompt'].split(quality.MARKER)[0].rstrip()+'\n\n'+quality.prompt_block(self.p,shot)
        with self.assertRaisesRegex(ValueError,'正文遗漏原台词'):
            grok.build_body(self.root,self.p,shot,{'model':'fake','resolution':'720p'})

    def test_mocked_non_grok_request_excludes_audit_contract(self):
        from unittest.mock import patch
        import sys, video, workflow
        self.prepare()
        workflow.configure(self.root,self.p,self.data,workflow.state(self.root)['plan'])
        for stage in ('script','director'):
            quality.assess(self.root,self.p,self.data,self.report(stage))
            review.record(self.root,self.p,self.data,stage,'pass','offline fixture',[])
        review.record(self.root,self.p,self.data,'art','pass','offline fixture',[])
        review.record(self.root,self.p,self.data,'preflight','pass','offline fixture',[])
        workflow.authorize(self.root,self.p,self.data,['S001'],'.10','offline authorization fixture')
        with patch.dict('os.environ',{'TEST_VIDEO_KEY':'fake'}), patch.object(video,'request',return_value={'id':'mock-remote'}) as request, patch.object(sys,'argv',['video.py','submit',str(self.root),'S001']):
            video.main()
        submitted=request.call_args.args[2]
        self.assertNotIn(quality.MARKER,submitted['prompt'])
        self.assertIn('夜间走廊灯亮起',submitted['prompt'])

    def test_director_validation_blocks_explicit_speaking_silence_conflict(self):
        self.prepare()
        shot=self.data['shots'][0]
        self.p['characters']=[{'id':'C02','name':'母亲','voice':'普通话'}]
        shot['characters']=['C02']
        shot['performance']=[{'character':'C02','intent':'answer','subtext':'worry','emotion_from':'tense',
          'emotion_to':'tense','trigger':'question','behavior':'speak'}]
        shot['dialogue']=[{'speaker':'C02','addressee':'C01','text':'你又在弄这个？','intent':'ask',
          'delivery_notes':'speaks','listener_reaction':'pauses','delivery':'on_screen'}]
        body='母亲全程闭嘴。母亲说：你又在弄这个？'
        shot['prompt']=body+'\n\n'+quality.prompt_block(self.p,shot)
        with self.assertRaisesRegex(ValueError,'全程闭嘴'):
            quality.validate_direction(self.p,self.data)

    def test_new_project_defaults_to_enterprise(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'new';check.init(root);p=read(root/'project.json')
            self.assertTrue(quality.enabled(p))
            with self.assertRaisesRegex(ValueError,'创作审查'):review.record(root,p,read(root/'shots.json'),'script','pass','generic note',[])

    def test_enable_invalidates_legacy_pass_without_generating(self):
        self.assertEqual(review.stage_status(self.root,self.p,self.data,'script'),'pass')
        quality.enable(self.root,self.p)
        self.assertEqual(review.stage_status(self.root,self.p,self.data,'script'),'stale')
        self.assertEqual(read(self.root/'tasks.json')['takes'],[])

    def test_script_gate_accepts_no_director_yet(self):
        self.prepare();self.data['shots']=[]
        quality.assess(self.root,self.p,self.data,self.report())
        review.record(self.root,self.p,self.data,'script','pass','synthetic actual contract fixture',[])
        self.assertEqual(review.stage_status(self.root,self.p,self.data,'script'),'pass')

    def test_fail_can_record_incomplete_contract_without_fabricating_pass(self):
        quality.enable(self.root,self.p)
        report={'stage':'script','binding':quality.binding(self.root,self.p,self.data,'script'),
                'verdict':'fail','reviewer':'codex','summary':'缺少创作契约，保留阻断事实','checks':{},
                'findings':[{'severity':'blocker','status':'open','evidence':'creative.json不存在'}]}
        quality.assess(self.root,self.p,self.data,report)
        self.assertEqual(read(self.root/'creative-reviews.json')['history'][-1]['verdict'],'fail')
        with self.assertRaises(ValueError):review.record(self.root,self.p,self.data,'script','pass','override',[])

    def test_missing_criterion_cannot_be_replaced_by_generic_note(self):
        self.prepare();report=self.report();report['checks'].pop('dialogue_subtext')
        with self.assertRaisesRegex(ValueError,'dialogue_subtext'):quality.assess(self.root,self.p,self.data,report)
        with self.assertRaisesRegex(ValueError,'创作审查'):review.record(self.root,self.p,self.data,'script','pass','all good',[])

    def test_uninspected_and_invented_anchor_rejected(self):
        self.prepare();report=self.report();report['checks']['hook']['status']='uninspected'
        with self.assertRaisesRegex(ValueError,'hook'):quality.assess(self.root,self.p,self.data,report)
        report=self.report();report['checks']['hook']['evidence'][0]['ref']='B999'
        with self.assertRaisesRegex(ValueError,'不存在'):quality.assess(self.root,self.p,self.data,report)

    def test_changed_script_rejects_old_report(self):
        self.prepare();report=self.report();(self.root/'script.md').write_text('B001 人转身离开')
        with self.assertRaisesRegex(ValueError,'当前剧本'):quality.assess(self.root,self.p,self.data,report)

    def test_changed_contract_rejects_prepared_report(self):
        self.prepare();report=self.report();self.creative['story']['payoff']='门始终没有打开';save(self.root/'creative.json',self.creative)
        with self.assertRaisesRegex(ValueError,'版本'):quality.assess(self.root,self.p,self.data,report)

    def test_failed_reassessment_revokes_stage_pass(self):
        self.prepare();quality.assess(self.root,self.p,self.data,self.report())
        review.record(self.root,self.p,self.data,'script','pass','synthetic current fixture',[])
        report=self.report();report.update(verdict='fail',summary='合成测试发现原判不成立')
        quality.assess(self.root,self.p,self.data,report)
        self.assertNotEqual(review.stage_status(self.root,self.p,self.data,'script'),'pass')

    def test_open_major_cannot_pass(self):
        self.prepare();report=self.report();report['findings']=[{'severity':'major','status':'open'}]
        with self.assertRaisesRegex(ValueError,'重大'):quality.assess(self.root,self.p,self.data,report)

    def test_compile_is_repeatable_and_preserves_main_prompt(self):
        self.prepare();before=read(self.root/'shots.json');quality.compile_prompts(self.root,self.p,before)
        after=read(self.root/'shots.json');self.assertEqual(before,after)
        self.assertTrue(after['shots'][0]['prompt'].startswith('夜间走廊灯亮起'))

    def test_changed_sound_requires_reassessment_without_a_duplicate_prompt(self):
        self.prepare();quality.assess(self.root,self.p,self.data,self.report('director'))
        self.s['sound']['music']='灯亮之后低音进入'
        quality.validate_direction(self.p,self.data)
        self.assertNotIn(quality.MARKER,self.s['prompt'])
        self.assertEqual(quality.assessment_status(self.root,self.p,self.data,'director'),'stale')

    def test_changed_provider_stales_director_evidence(self):
        self.prepare();quality.assess(self.root,self.p,self.data,self.report('director'))
        provider=read(self.root/'provider.json');provider['model']='different-model';save(self.root/'provider.json',provider)
        self.assertEqual(quality.assessment_status(self.root,self.p,self.data,'director'),'stale')

    def test_high_risk_stops_before_submission(self):
        self.prepare();self.s['execution']['risk']='high'
        with self.assertRaisesRegex(ValueError,'高风险'):quality.compile_prompts(self.root,self.p,self.data)

    def test_listening_character_cannot_be_omitted(self):
        self.prepare();self.p['characters']=[{'id':'C01','voice':'低沉克制'}];self.s['characters']=['C01']
        with self.assertRaisesRegex(ValueError,'听者'):quality.validate_direction(self.p,self.data)

    def test_unknown_policy_cannot_silently_downgrade(self):
        self.p['creative_policy']='enterprise-v999'
        with self.assertRaisesRegex(ValueError,'未知'):quality.enabled(self.p)

    def test_empty_metrics_do_not_claim_perfect_yield(self):
        self.prepare();m=quality.metrics(self.root,self.p,self.data)
        self.assertIsNone(m['first_request_pass_rate']);self.assertEqual(m['attempted_shots'],0)

    def test_unknown_first_request_stays_in_denominator(self):
        self.prepare()
        from common import inputs
        save(self.root/'tasks.json',{'takes':[{'id':'T-unknown','shot_id':'S001','status':'submission_unknown',
            'fingerprint':inputs(self.root,self.p,self.s)}]})
        m=quality.metrics(self.root,self.p,self.data)
        self.assertEqual(m['attempted_shots'],1);self.assertEqual(m['unknown_requests'],1)
        self.assertEqual(m['first_request_pass_rate'],0);self.assertEqual(m['first_request_review_coverage'],0)


if __name__=='__main__':unittest.main()
