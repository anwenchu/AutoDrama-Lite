"""Pilot art may pass without completing future art, without widening paid authorization."""
import contextlib,io,os,sys,unittest
from unittest.mock import patch
from pathlib import Path
import test_workflow as fixtures
import test_production_gates as production_fixtures
from common import read,save,file_hash,preflight,inputs,binary,run,probe
import review,workflow,video

class ScopedArtTest(unittest.TestCase):
    setUp=fixtures.WorkflowTest.setUp
    tearDown=fixtures.WorkflowTest.tearDown
    review=fixtures.WorkflowTest.review
    configure_four=production_fixtures.ProductionGates.configure_four

    def prepare(self):
        self.configure_four()
        for s in self.data['shots'][:2]:
            f=self.root/'assets'/(s['id']+'.png');f.write_bytes(b'synthetic art fixture '+s['id'].encode())
            s['first_frame']=str(f.relative_to(self.root))
        save(self.root/'shots.json',self.data)
        save(self.root/'assets.json',{'items':[{'id':'FUTURE','kind':'prop','description':'future not generated','prompt':'not generated','references':[],'candidates':[],'selected':None}]})
        review.record(self.root,self.p,self.data,'director','pass','synthetic director check after frame binding',[])
        workflow.authorize(self.root,self.p,self.data,['S001','S002','S003','S004'],'synthetic existing explicit initial scope')

    def scoped(self):
        review.record(self.root,self.p,self.data,'art','pass','synthetic two-frame review, not future art',[],shot_ids=['S001','S002'])
        review.record(self.root,self.p,self.data,'preflight','pass','synthetic two-frame preflight only',[],shot_ids=['S001','S002'])

    def test_pilot_art_does_not_require_or_mark_future_art_pass(self):
        self.prepare();self.scoped()
        self.assertEqual(review.scoped_status(self.root,self.p,self.data,'art',['S001','S002']),'pass')
        self.assertNotEqual(review.stage_status(self.root,self.p,self.data,'art'),'pass')
        self.assertNotEqual(review.stage_status(self.root,self.p,self.data,'preflight'),'pass')
        preflight(self.root,self.p,self.data,shot_ids=['S001','S002'])

    def test_scope_does_not_authorize_future_shot(self):
        self.prepare();self.scoped()
        with self.assertRaises(ValueError):preflight(self.root,self.p,self.data,shot_ids=['S003'])

    def test_global_preflight_still_requires_all_art(self):
        self.prepare();self.scoped()
        with self.assertRaises(ValueError):preflight(self.root,self.p,self.data)

    def test_scoped_preflight_requires_scoped_art_first(self):
        self.prepare()
        with self.assertRaisesRegex(ValueError,'范围的美术'):review.record(self.root,self.p,self.data,'preflight','pass','not enough evidence',[],shot_ids=['S001','S002'])

    def test_missing_frame_cannot_pass_scoped_art(self):
        self.prepare();self.data['shots'][1].pop('first_frame')
        with self.assertRaisesRegex(ValueError,'首帧尚未绑定'):review.record(self.root,self.p,self.data,'art','pass','missing image',[],shot_ids=['S001','S002'])

    def test_changed_pilot_frame_stales_scope(self):
        self.prepare();self.scoped();(self.root/self.data['shots'][0]['first_frame']).write_bytes(b'different synthetic frame')
        self.assertEqual(review.scoped_status(self.root,self.p,self.data,'art',['S001','S002']),'stale')
        with self.assertRaises(ValueError):preflight(self.root,self.p,self.data,shot_ids=['S001'])

    def test_scope_review_preserves_grants_and_tasks(self):
        self.prepare();before=read(self.root/'workflow.json')['grants'];self.scoped()
        self.assertEqual(read(self.root/'workflow.json')['grants'],before)
        self.assertEqual(read(self.root/'tasks.json')['takes'],[])
        self.assertFalse((self.root/'charges.json').exists())

    def test_scoped_preflight_does_not_bypass_missing_authorization(self):
        self.prepare();self.scoped()
        state = read(self.root/'workflow.json')
        state['grants'] = []
        save(self.root/'workflow.json',state)
        with patch.dict('os.environ',{'TEST_VIDEO_KEY':'fake'}),patch.object(video,'request') as request,patch.object(sys,'argv',['video.py','submit',str(self.root),'S001']):
            with self.assertRaisesRegex(ValueError,'范围授权'):video.main()
        request.assert_not_called();self.assertFalse((self.root/'charges.json').exists())

    @unittest.skipUnless(os.environ.get('FFMPEG_BIN') and os.environ.get('FFPROBE_BIN'),'real FFmpeg required')
    def test_real_pilot_assembly_works_while_future_art_pending(self):
        self.prepare();self.p.update(width=160,height=284);save(self.root/'project.json',self.p);self.scoped()
        tasks=[]
        for i,color in [(1,'red'),(2,'blue')]:
            s=self.data['shots'][i-1];path=self.root/'videos'/f'T{i}.mp4'
            run([binary('ffmpeg'),'-v','error','-y','-f','lavfi','-i',f'color={color}:s=160x284:r=24:d=2','-f','lavfi','-i','sine=frequency=440:duration=2','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac','-shortest',str(path)])
            tasks.append({'id':f'T{i}','shot_id':s['id'],'file':str(path.relative_to(self.root)),'status':'downloaded','sha256':file_hash(path),'fingerprint':inputs(self.root,self.p,s)})
        save(self.root/'tasks.json',{'takes':tasks})
        with contextlib.redirect_stdout(io.StringIO()):c=workflow.assemble(self.root,self.p,self.data,'pilot',['S001','S002'],['T1','T2'])
        meta=probe(self.root/c['file']);self.assertAlmostEqual(meta['duration'],4,delta=.1);self.assertTrue(meta['audio'])
        self.assertNotEqual(review.stage_status(self.root,self.p,self.data,'art'),'pass')

    def test_formal_export_cannot_use_local_scope_to_skip_global_preflight(self):
        import edit
        self.prepare();self.scoped()
        with self.assertRaisesRegex(ValueError,'全片预审'):
            edit.render(self.root,self.p,self.data,preview=False,preflight_shots=['S001','S002'])
