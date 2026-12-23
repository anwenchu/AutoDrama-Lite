"""Offline regressions for production authorization, real-media evidence binding and adjacent cuts."""
import copy
import contextlib
import io
import sys
import unittest
from unittest.mock import patch
import test_workflow as fixtures
import workflow,video,review,status
from common import read,save,file_hash,inputs,preflight


class ProductionGates(unittest.TestCase):
    setUp=fixtures.WorkflowTest.setUp
    review=fixtures.WorkflowTest.review
    tearDown=fixtures.WorkflowTest.tearDown

    def test_generation_exception_does_not_pass_reviews_or_other_operations(self):
        self.configure_four()
        save(self.root/'reviews.json', {})
        evidence=self.root/'authorization.md';evidence.write_text('synthetic explicit missing-material scope')
        save(self.root/'generation-exception.json', {
            'purpose':'authorized-missing-material-generation',
            'evidence':{'authorization.md':file_hash(evidence)},
            'inputs':{'S001':inputs(self.root,self.p,self.data['shots'][0])}})
        preflight(self.root,self.p,self.data,['S001'],allow_generation_exception=True)
        for scope,enabled in [(['S001'],False),(['S002'],True),(None,True)]:
            with self.assertRaises(ValueError):
                preflight(self.root,self.p,self.data,scope,allow_generation_exception=enabled)
        evidence.write_text('changed authorization')
        with self.assertRaises(ValueError):
            preflight(self.root,self.p,self.data,['S001'],allow_generation_exception=True)
        self.assertEqual(read(self.root/'reviews.json'), {})

    def configure_four(self):
        self.p.update(target_seconds=8,audio_mode='native',story_mode='dialogue')
        save(self.root/'project.json',self.p)
        shots=[]
        for i in range(1,5):
            s=copy.deepcopy(self.s);s.update(id=f'S{i:03}',beat_refs=[f'B{i:03}'])
            shots.append(s)
        (self.root/'script.md').write_text('\n'.join(f'B{i:03} scene' for i in range(1,5)))
        self.data.update(shots=shots,required_beats=[f'B{i:03}' for i in range(1,5)],script_sha256=file_hash(self.root/'script.md'))
        save(self.root/'shots.json',self.data)
        w=workflow.state(self.root);w.update(plan=None,grants=[],cuts=[],reviews=[]);save(self.root/'workflow.json',w)
        self.plan={'brief':{'format':'character dialogue drama','audience':'British','promise':'comeback',
                   'dramatic_engine':'mother challenges son, son chooses and pays a cost','review_route':'offline synthetic full-motion/audio fixture',
                   'must_have':['two characters and a usable device'],'forbidden':['narrator','substituting cards for scenes'],'product_operation':True},
                   'pilot_shots':['S001','S002'],'pilot_reason':'two actors, device and an actual adjacent cut',
                   'batch_size':1,'batches':[['S003'],['S004']],
                   'handoffs':[{'from':f'S{i:03}','to':f'S{i+1:03}','type':'continuous','time_space':'same kitchen and moment',
                   'character_eyeline':'son left mother right, matched eyelines','action_props':'right hand leaves pen and reaches trackpad',
                   'visual_bridge':'same window and notebook anchor','sound_bridge':'continue same conversation, no clipped syllables',
                   'orientation_cue':'shared kitchen geography'} for i in range(1,4)]}
        workflow.configure(self.root,self.p,self.data,self.plan)
        workflow.authorize(self.root,self.p,self.data,[s['id'] for s in shots],'.40','synthetic user first-generation scope')
        for stage in ('script','art','director','preflight'):review.record(self.root,self.p,self.data,stage,'pass','offline structure fixture',[])

    def take(self,index,approved=True):
        s=self.data['shots'][index-1];tid=f'T{index}'
        path=self.root/'videos'/f'{tid}.mp4';path.write_bytes(('synthetic media '+tid).encode())
        t={'id':tid,'shot_id':s['id'],'file':str(path.relative_to(self.root)),'status':'downloaded',
           'sha256':file_hash(path),'fingerprint':inputs(self.root,self.p,s),'media':{'duration':2,'audio':True}}
        tasks=read(self.root/'tasks.json');tasks['takes'].append(t);save(self.root/'tasks.json',tasks)
        if approved:
            workflow.inspect(self.root,self.p,self.data,self.report('take',t['file'],take=tid))
            t['status']='approved';tasks['takes'][-1]=t;save(self.root/'tasks.json',tasks)
            s['selected_take']=tid;save(self.root/'shots.json',self.data)
        return t

    def report(self,kind,media,**kw):
        return dict(kind=kind,verdict='pass',media=media,reviewer='codex',note='synthetic offline behavioral fixture',
                    checks={k:{'status':'pass','evidence':'synthetic offline evidence, not a real production assertion'} for k in workflow.required_checks(self.p,workflow.state(self.root),kind)},**kw)

    def cut(self,indexes,kind='sequence',reviewed=True):
        w=workflow.state(self.root);cid='C'+str(len(w['cuts'])+1);tids=[f'T{i}' for i in indexes]
        path=self.root/'outputs'/f'{cid}.mp4';path.write_bytes(('synthetic cut '+cid).encode())
        c={'id':cid,'kind':kind,'file':str(path.relative_to(self.root)),'shots':[f'S{i:03}' for i in indexes],
           'takes':tids,'sha256':file_hash(path),'binding':workflow.cut_binding(self.root,self.p,self.data,w,tids)}
        w['cuts'].append(c);save(self.root/'workflow.json',w)
        if reviewed:workflow.inspect(self.root,self.p,self.data,self.report(kind,c['file'],cut=cid))
        return c

    def pilot(self):
        self.take(1);self.take(2);c=self.cut([1,2],'pilot');workflow.confirm(self.root,self.p,self.data,c['id'],'synthetic user viewed and accepted pilot style');return c

    def test_old_generic_pilot_review_cannot_authorize_expansion(self):
        self.configure_four()
        self.take(1);self.take(2)
        c=self.cut([1,2],'pilot')
        w=workflow.state(self.root)
        receipt=w['reviews'][-1]
        receipt['checks'].pop('camera_edit_rhythm')
        save(self.root/'workflow.json',w)
        self.assertFalse(workflow.valid_cut(self.root,self.p,self.data,w,c))
        with self.assertRaisesRegex(ValueError,'未通过'):
            workflow.confirm(self.root,self.p,self.data,c['id'],'synthetic prior style acceptance')

    def test_unconfigured_project_blocks_before_network_and_charge(self):
        save(self.root/'workflow.json',{'version':1,'plan':None})
        # Even an up-to-date structural preflight cannot replace a production plan.
        for stage in ('script','art','director','preflight'):
            review.record(self.root,self.p,self.data,stage,'pass','synthetic structural-only fixture',[])
        with patch.dict('os.environ',{'TEST_VIDEO_KEY':'fake'}),patch.object(video,'request') as request,patch.object(sys,'argv',['video.py','submit',str(self.root),'S001']):
            with self.assertRaisesRegex(ValueError,'制作约定'):video.main()
        request.assert_not_called();self.assertFalse((self.root/'charges.json').exists())

    def test_missing_adjacent_handoff_and_false_all_film_pilot_rejected(self):
        self.configure_four();plan=copy.deepcopy(self.plan);plan['handoffs'].pop()
        with self.assertRaisesRegex(ValueError,'相邻'):workflow.configure(self.root,self.p,self.data,plan)
        plan=copy.deepcopy(self.plan);plan['pilot_shots']=['S001','S002','S003','S004'];plan['batches']=[]
        with self.assertRaisesRegex(ValueError,'全片'):workflow.configure(self.root,self.p,self.data,plan)

    def test_one_shot_pilot_cannot_skip_testing_the_cut(self):
        self.configure_four();plan=copy.deepcopy(self.plan);plan.update(pilot_shots=['S001'],batches=[['S002'],['S003'],['S004']])
        with self.assertRaisesRegex(ValueError,'相邻两镜'):workflow.configure(self.root,self.p,self.data,plan)

    def test_time_jump_requires_viewer_orientation_and_sound_strategy(self):
        self.configure_four();plan=copy.deepcopy(self.plan);plan['handoffs'][0].update(type='time_jump',orientation_cue='')
        with self.assertRaisesRegex(ValueError,'orientation_cue'):workflow.configure(self.root,self.p,self.data,plan)

    def test_pilot_scope_blocks_remaining_generation_before_network(self):
        self.configure_four()
        with patch.dict('os.environ',{'TEST_VIDEO_KEY':'fake'}),patch.object(video,'request') as request,patch.object(sys,'argv',['video.py','submit',str(self.root),'S003']):
            with self.assertRaisesRegex(ValueError,'禁止扩量'):video.main()
        request.assert_not_called();self.assertFalse((self.root/'charges.json').exists())

    def test_generic_note_and_unlistened_asr_cannot_approve_take(self):
        self.configure_four();t=self.take(1,False)
        with patch.object(video,'probe',return_value={'audio':True,'duration':2}),patch.object(sys,'argv',['video.py','approve',str(self.root),'S001','--note','ASR matches']):
            with self.assertRaisesRegex(ValueError,'实际逐镜视听'):video.main()
        report=self.report('take',t['file'],take=t['id']);report['checks']['audio']={'status':'uninspected','evidence':'only transcript available'}
        with self.assertRaisesRegex(ValueError,'audio'):workflow.inspect(self.root,self.p,self.data,report)

    def test_pilot_requires_actual_cut_review_and_user_confirmation(self):
        self.configure_four();self.take(1);self.take(2);c=self.cut([1,2],'pilot',False)
        with self.assertRaisesRegex(ValueError,'未通过'):workflow.confirm(self.root,self.p,self.data,c['id'],'synthetic user words')
        workflow.inspect(self.root,self.p,self.data,self.report('pilot',c['file'],cut=c['id']))
        self.assertFalse(workflow.summary(self.root,self.p,self.data)['pilot_confirmed'])
        workflow.confirm(self.root,self.p,self.data,c['id'],'synthetic user confirmed style')
        self.assertTrue(workflow.summary(self.root,self.p,self.data)['pilot_confirmed'])

    def test_graphics_change_invalidates_style_confirmation(self):
        self.configure_four();self.pilot()
        self.data['shots'][0]['graphics']=[dict(kind='rect',start=0,end=1,x=0,y=0,width=1,height=1,background='#000000')]
        self.assertFalse(workflow.summary(self.root,self.p,self.data)['pilot_confirmed'])
        with self.assertRaisesRegex(ValueError,'禁止扩量'):workflow.require_submission(self.root,self.p,self.data,self.data['shots'][2],False,'.1')

    def test_new_media_bytes_invalidate_cut_review(self):
        self.configure_four();c=self.pilot();(self.root/c['file']).write_bytes(b'changed-cut')
        self.assertFalse(workflow.summary(self.root,self.p,self.data)['pilot_confirmed'])

    def test_batch_cannot_advance_before_actual_adjacent_pair_is_reviewed(self):
        self.configure_four();self.pilot()
        workflow.require_submission(self.root,self.p,self.data,self.data['shots'][2],False,'.1')
        self.take(3)
        with self.assertRaisesRegex(ValueError,'S002→S003'):workflow.require_submission(self.root,self.p,self.data,self.data['shots'][3],False,'.1')
        self.cut([2,3])
        workflow.require_submission(self.root,self.p,self.data,self.data['shots'][3],False,'.1')

    def test_retake_flag_and_total_budget_are_insufficient(self):
        self.configure_four();self.pilot();s=self.data['shots'][0]
        with self.assertRaisesRegex(ValueError,'一次性重拍'):workflow.require_submission(self.root,self.p,self.data,s,True,'.1')
        grant=workflow.authorize(self.root,self.p,self.data,['S001'],'.1','synthetic user explicitly authorizes one new S001 take','retake','T1')
        self.assertEqual(workflow.require_submission(self.root,self.p,self.data,s,True,'.1'),grant['id'])
        workflow.consume(self.root,grant['id'],'S001','T-new','.1')
        with self.assertRaisesRegex(ValueError,'一次性重拍'):workflow.require_submission(self.root,self.p,self.data,s,True,'.1')

    def test_retake_grant_is_stale_after_another_request_even_if_failed(self):
        self.configure_four();self.pilot();s=self.data['shots'][0]
        workflow.authorize(self.root,self.p,self.data,['S001'],'.1','one specific retake','retake','T1')
        tasks=read(self.root/'tasks.json');tasks['takes'].append({'id':'T-new','shot_id':'S001','status':'failed'});save(self.root/'tasks.json',tasks)
        with self.assertRaisesRegex(ValueError,'一次性重拍'):workflow.require_submission(self.root,self.p,self.data,s,True,'.1')

    def test_failure_receipt_stops_expansion_and_does_not_auto_retake(self):
        self.configure_four();self.take(1);self.take(2);c=self.cut([1,2],'pilot',False)
        report=self.report('pilot',c['file'],cut=c['id']);report.update(verdict='fail',note='pilot fails character drama')
        workflow.inspect(self.root,self.p,self.data,report)
        with self.assertRaisesRegex(ValueError,'制作已停止'):workflow.require_submission(self.root,self.p,self.data,self.data['shots'][0],True,'.1')
        self.assertEqual(len(read(self.root/'tasks.json')['takes']),2)
        self.assertIn('制作停止',status.progress(self.root,self.p,self.data)['next_action'])

    def test_project_specific_panel_limit_blocks_ppt_masking(self):
        self.configure_four();plan=copy.deepcopy(self.plan);plan['graphics_limits']={'max_fullscreen_fraction':.1}
        workflow.configure(self.root,self.p,self.data,plan)
        self.data['shots'][0]['graphics']=[dict(kind='rect',start=0,end=1,x=0,y=0,width=1,height=1,background='#000000')]
        with self.assertRaisesRegex(ValueError,'遮罩'):workflow.check_graphics(self.data,workflow.state(self.root))

    def test_formal_export_needs_pair_checks_and_final_pass_needs_actual_full_review(self):
        self.configure_four();self.pilot();self.take(3);self.take(4)
        with self.assertRaisesRegex(ValueError,'实际连续拼接'):workflow.require_delivery(self.root,self.p,self.data)
        self.cut([2,3,4]);workflow.require_delivery(self.root,self.p,self.data)
        out=self.root/'outputs/final-999.mp4';out.write_bytes(b'synthetic offline full export')
        save(out.with_suffix('.json'),{'preview':False,'inputs_fingerprint':review.post_inputs(self.root,self.p,self.data)})
        with self.assertRaisesRegex(ValueError,'完整视听'):review.record(self.root,self.p,self.data,'post','pass','just dimensions and ASR',[])
        workflow.inspect(self.root,self.p,self.data,self.report('final',str(out.relative_to(self.root))))
        review.record(self.root,self.p,self.data,'post','pass','synthetic full-check fixture',[])
        self.assertEqual(review.stage_status(self.root,self.p,self.data,'post'),'pass')

    def test_fully_downloaded_status_does_not_propose_new_generation(self):
        self.configure_four()
        for i in range(1,5):self.take(i,False)
        self.assertIn('审查已有素材',status.progress(self.root,self.p,self.data)['next_action'])

    def test_rejected_manifest_cannot_receive_post_pass(self):
        self.configure_four();out=self.root/'outputs/final-999.mp4';out.write_bytes(b'rejected')
        save(out.with_suffix('.json'),{'preview':False,'qc':'rejected_by_user','inputs_fingerprint':review.post_inputs(self.root,self.p,self.data)})
        with self.assertRaisesRegex(ValueError,'已被否定'):review.record(self.root,self.p,self.data,'post','pass','override with note',[])

    def test_handoff_edit_invalidates_existing_pilot_confirmation(self):
        self.configure_four();self.pilot();plan=copy.deepcopy(self.plan)
        plan['handoffs'][0]['visual_bridge']='a different place needs a new establishing shot'
        workflow.configure(self.root,self.p,self.data,plan)
        self.assertFalse(workflow.summary(self.root,self.p,self.data)['pilot_confirmed'])

    def test_submit_consumes_scope_even_on_network_timeout(self):
        self.configure_four()
        with patch.dict('os.environ',{'TEST_VIDEO_KEY':'fake'}),patch.object(video,'request',side_effect=TimeoutError),patch.object(sys,'argv',['video.py','submit',str(self.root),'S001']):
            with self.assertRaises(ValueError):video.main()
        t=read(self.root/'tasks.json')['takes'][0]
        self.assertEqual(t['status'],'submission_unknown')
        grant=next(g for g in workflow.state(self.root)['grants'] if g['id']==t['workflow_grant'])
        self.assertIn('S001',grant['consumed'])

    @unittest.skipUnless(__import__('os').environ.get('FFMPEG_BIN') and __import__('os').environ.get('FFPROBE_BIN'),'real FFmpeg paths required')
    def test_adjacent_cut_really_contains_both_clips_and_native_audio(self):
        from common import run,binary,probe
        import subprocess
        self.configure_four();self.p.update(width=160,height=284);save(self.root/'project.json',self.p)
        tasks=[]
        for index,color,tone in [(1,'red',440),(2,'blue',880)]:
            s=self.data['shots'][index-1];path=self.root/'videos'/f'T{index}.mp4'
            run([binary('ffmpeg'),'-v','error','-y','-f','lavfi','-i',f'color={color}:s=160x284:r=24:d=2','-f','lavfi','-i',f'sine=frequency={tone}:duration=2','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac','-shortest',str(path)])
            tasks.append({'id':f'T{index}','shot_id':s['id'],'file':str(path.relative_to(self.root)),'status':'downloaded','sha256':file_hash(path),'fingerprint':inputs(self.root,self.p,s)})
        save(self.root/'tasks.json',{'takes':tasks})
        review.record(self.root,self.p,self.data,'preflight','pass','offline actual-render fixture',[])
        with contextlib.redirect_stdout(io.StringIO()):c=workflow.assemble(self.root,self.p,self.data,'pilot',['S001','S002'],['T1','T2'])
        out=self.root/c['file'];meta=probe(out)
        self.assertTrue(meta['audio']);self.assertAlmostEqual(meta['duration'],4,delta=.1)
        def center(at):
            pixels=subprocess.run([binary('ffmpeg'),'-v','error','-ss',str(at),'-i',str(out),'-frames:v','1','-pix_fmt','rgb24','-f','rawvideo','-'],capture_output=True,check=True).stdout
            i=(142*160+80)*3;return pixels[i:i+3]
        first,second=center(.5),center(2.5)
        self.assertGreater(first[0],first[2]+100);self.assertGreater(second[2],second[0]+100)
        self.assertEqual(c['shots'],['S001','S002'])
        self.assertFalse(workflow.pilot_confirmed(self.root,self.p,self.data,workflow.state(self.root)))

    def test_changed_background_audio_invalidates_pilot(self):
        self.configure_four();bgm=self.root/'audio/music.wav';bgm.write_bytes(b'synthetic first audio')
        self.p['bgm']={'file':'audio/music.wav','gain':.1};save(self.root/'project.json',self.p)
        self.pilot();self.assertTrue(workflow.summary(self.root,self.p,self.data)['pilot_confirmed'])
        bgm.write_bytes(b'changed background audio')
        self.assertFalse(workflow.summary(self.root,self.p,self.data)['pilot_confirmed'])

    def test_changed_source_requires_new_take_review_scope(self):
        self.configure_four();t=self.take(1)
        (self.root/'source.md').write_text('user changed the creative requirements')
        with self.assertRaisesRegex(ValueError,'制作约定'):workflow.require_take_review(self.root,self.p,self.data['shots'][0],t)

    def test_changed_handoff_stales_director_and_preflight_but_not_script(self):
        self.configure_four();plan=copy.deepcopy(self.plan);plan['handoffs'][1]['visual_bridge']='new establishing bridge'
        workflow.configure(self.root,self.p,self.data,plan)
        self.assertEqual(review.stage_status(self.root,self.p,self.data,'director'),'stale')
        self.assertEqual(review.stage_status(self.root,self.p,self.data,'preflight'),'stale')
        self.assertEqual(review.stage_status(self.root,self.p,self.data,'script'),'pass')

    def test_changed_creative_brief_stales_script_review(self):
        self.configure_four();plan=copy.deepcopy(self.plan);plan['brief']['promise']='a different emotional ending'
        workflow.configure(self.root,self.p,self.data,plan)
        self.assertEqual(review.stage_status(self.root,self.p,self.data,'script'),'stale')
