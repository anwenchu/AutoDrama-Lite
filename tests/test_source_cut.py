"""Source-only tests. Never launch a video generation or encoding job."""
import copy
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/nc-drama/scripts'))
import source_cut as cut
import edit
from common import file_hash, inputs, save


class CutPlanTest(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.p={'fps':24,'audio_mode':'native','ratio':'9:16','auto_flow':{'authorized':True,'version':1}}
        self.data={'shots':[{'id':'A','seconds':3,'dialogue':[{'at':.4,'until':2.0}]},
                            {'id':'B','seconds':2,'dialogue':[]}]}
        self.tasks=[]
        self.dec={'version':1,'clips':[]}
        for i,shot in enumerate(self.data['shots']):
            f=self.root/('take'+str(i))
            f.write_bytes(('opaque bytes '+str(i)).encode())
            t={'id':'T'+str(i),'shot_id':shot['id'],'status':'downloaded','file':f.name,
               'sha256':file_hash(f),'fingerprint':inputs(self.root,self.p,shot)}
            self.tasks.append(t)
            self.dec['clips'].append({'shot':shot['id'],'take':t['id'],'source_sha256':t['sha256'],
                       'in':.25,'out':2.5 if i==0 else 1.75,'reason':'关门后留出听者的反应',
                       'keep':[{'start':.35,'end':1.5,'action':'门合上直到听者抬眼'}]})
        self.meta={'streams':[{'codec_type':'video','duration':'3.0'},
                              {'codec_type':'audio','duration':'3.04'}]}
        p=patch.object(cut,'media_info',return_value=self.meta)
        p.start()
        self.addCleanup(p.stop)

    def strict(self):
        return cut.plan(self.root,self.p,self.data,self.tasks,self.dec)

    def rebind(self):
        for item, shot in zip(self.tasks,self.data['shots']):
            item['fingerprint'] = inputs(self.root,self.p,shot)

    def test_fixed_source_slides_without_swapping_frames_or_clipping_actions(self):
        self.p.update(api_seconds=3, target_seconds=3.75, creative_version=2)
        a,b = self.data['shots']
        a.update(edit={'in':0,'out':2.25}, execution={'cues':[dict(at=.3, until=.5, cue='关门')]})
        b.update(seconds=3, edit={'in':0, 'out':1.5}, execution={'cues':[]})
        self.rebind()
        self.assertEqual([c['frame_count'] for c in self.strict()['clips']], [54,36])
        first,second = self.dec['clips']
        first.update({'in':1/3,'out':1/3+2.25})
        with self.assertRaisesRegex(ValueError, '排演动作'):
            self.strict()
        first.update({'in':.25, 'out':2.5-1/24})
        second['out'] += 1/24
        with self.assertRaisesRegex(ValueError, '保留登记时长'):
            self.strict()

    def test_dynamic_cut_cannot_slide_beyond_the_requested_source_even_with_extra_media(self):
        self.p.update(duration_mode='dynamic', api_seconds=15, max_shot_seconds=15, target_seconds=3.75)
        a,b = self.data['shots']
        a.update(edit={'out':2.25}, execution={'cues':[dict(at=.3, until=.5, cue='关门')]})
        b.update(edit={'out':1.5})
        self.rebind()
        self.assertEqual([c['frame_count'] for c in self.strict()['clips']], [54,36])
        first,second = self.dec['clips']
        first.update({'in':1/3, 'out':1/3 + 2.25})
        with self.assertRaisesRegex(ValueError, '排演动作'):
            self.strict()
        first.update({'in':.25, 'out':2.5})
        # B only requested two seconds. The mocked stream reports three.
        second.update({'in':.75, 'out':2.25, 'keep':[{'start':.8, 'end':1.5, 'action':'抬眼'}]})
        with self.assertRaisesRegex(ValueError, '出点不得超过原片'):
            self.strict()

    def test_fixed_source_too_short_is_missing_in_rough_cut_and_never_padded(self):
        self.p.update(api_seconds=3, target_seconds=4)
        self.data['shots'][0].update(edit={'out':2})
        self.data['shots'][1].update(seconds=3, edit={'out':2})
        self.rebind()
        self.meta['streams'][0]['duration']='1.99'
        result = cut.plan(self.root,self.p,self.data,self.tasks)
        self.assertTrue(all(c['take'] is None and any('不能补帧' in r for r in c['issues'])
                            for c in result['clips']))
        with self.assertRaisesRegex(ValueError, '不补帧'):
            self.strict()

    def test_fixed_preview_skips_short_sources_before_decode(self):
        with patch.object(edit, 'probe', return_value={'duration':1.99}), patch.object(edit,'run',side_effect=AssertionError):
            result = edit.preview_source(self.root,self.tasks,'A',None,0,2,'unused',require_full=True)
            self.assertIsNone(result[0])
            self.assertEqual(result[3], {'short_source'})
            with self.assertRaisesRegex(ValueError, '禁止补帧'):
                edit.preview_source(self.root,self.tasks,'A','T0',0,2,'unused',require_full=True)

    def test_rehearsal_protects_unlisted_late_and_early_motion(self):
        self.p['creative_version']=2
        self.meta['streams'][0]['duration']='4.0'
        self.data['shots'][0].update(seconds=4,execution={'cues':[
            dict(at=.5,until=.9,cue='关门'),dict(at=3.2,until=4,cue='露出钥匙')]})
        self.data['shots'][1]['execution']={'cues':[]}
        self.rebind()
        first=self.dec['clips'][0]
        first['out']=3
        with self.assertRaisesRegex(ValueError,'第 2 个排演动作'):self.strict()
        first['out']=4
        self.assertEqual(self.strict()['clips'][0]['out'],4)
        first['in']=.75
        first['keep']=[dict(start=3.2,end=4,action='露出钥匙')]
        self.data['shots'][0]['dialogue']=[]
        self.rebind()
        with self.assertRaisesRegex(ValueError,'第 1 个排演动作'):self.strict()

    def test_trial_length_and_missing_hearing_are_not_review_verdicts(self):
        self.p['target_seconds']=4.5
        precise=self.strict()
        rough=cut.plan(self.root,self.p,self.data,self.tasks)
        self.assertEqual(precise['target_seconds'],4.5)
        self.assertEqual(precise['target_delta_frames'],-18)
        self.assertEqual(rough['target_delta_frames'],12)
        for report in (precise,rough):
            self.assertIn('实听窗口',''.join(report['clips'][0]['issues']))
        self.dec['clips'][0]['lines']=[dict(start=.45,end=2.12)]
        self.assertFalse(self.strict()['clips'][0]['issues'])

    def test_external_mix_and_narration_cannot_ripple_or_shift(self):
        for mode in ('external','narration'):
            self.p['audio_mode']=mode
            self.rebind()
            with self.assertRaisesRegex(ValueError,'对齐'):self.strict()
            for row,shot in zip(self.dec['clips'],self.data['shots']):
                row.update({'in':0,'out':shot['seconds']})
            self.assertEqual(self.strict()['timeline_duration'],5)
            self.dec['clips'][1].update({'in':.25,'out':2.25})

    def test_seq_positions_trim_and_binding_do_not_change_inputs(self):
        old=copy.deepcopy(self.data)
        self.tasks.append(dict(self.tasks[0],id='newer'))
        r=self.strict()
        self.assertEqual([x['take'] for x in r['clips']],['T0','T1'])
        self.assertEqual([x['frame_count'] for x in r['clips']],[54,36])
        self.assertEqual(r['cuts'],[dict(from_shot='A',to_shot='B',time=2.25,source_in=.25,source_out=2.5)])
        self.assertEqual(r['cut_mode'],'source_decisions')
        self.assertEqual(r['qc'],'pending')
        self.assertEqual(r['cut_decisions_sha256'],cut.signature(self.dec))
        self.assertEqual(old,self.data)
        self.assertEqual(cut.plan(self.root,self.p,self.data,self.tasks)['cut_mode'],'rough')

    def test_partial_dialogue_cut_and_actual_late_word(self):
        for change in ({'out':1.75},{'lines':[{'start':.4,'end':2.6}]},{'lines':[]}):
            with self.subTest(change=change):
                first=copy.deepcopy(self.dec['clips'][0])
                self.dec['clips'][0].update(change)
                with self.assertRaises(ValueError):self.strict()
                self.dec['clips'][0]=first

    def test_limits_use_actual_stream_not_container_and_protect_reaction(self):
        self.meta['streams'][1]['duration']='1.90'
        with self.assertRaisesRegex(ValueError,'对白'):self.strict()
        self.meta['streams'][1]['duration']='3.04'
        self.meta['streams'][0]['duration']='2.40'
        with self.assertRaisesRegex(ValueError,'越界'):self.strict()
        self.meta['streams'][0]['duration']='3.00'
        self.dec['clips'][1]['keep'][0]['end']=1.8
        with self.assertRaisesRegex(ValueError,'反应'):self.strict()

    def test_bad_source_cannot_survive_as_a_different_take_or_padding(self):
        for change in ({'take':'T1'},{'take':None},{'source_sha256':'1'*64},{'out':3.5},
                       {'in':.002},{'out':float('nan')},{'keep':[]},{'reason':'  '}):
            with self.subTest(change=change):
                first=copy.deepcopy(self.dec['clips'][0])
                self.dec['clips'][0].update(change)
                with self.assertRaises(ValueError):self.strict()
                self.dec['clips'][0]=first
        self.tasks[0]['fingerprint']='old'
        with self.assertRaisesRegex(ValueError,'输入'):self.strict()
        self.tasks[0]['fingerprint']=inputs(self.root,self.p,self.data['shots'][0])
        self.tasks.append(self.tasks[0])
        with self.assertRaisesRegex(ValueError,'重复'):self.strict()
        self.tasks.pop()
        (self.root/'take0').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'摘要'):self.strict()
        rough=cut.plan(self.root,self.p,self.data,self.tasks)
        self.assertIsNone(rough['clips'][0]['take'])
        self.assertTrue(rough['clips'][0]['issues'])

    def test_read_only_cli_and_stdin_no_renderer_no_lock(self):
        for name,obj in [('shots',self.data),('tasks',{'takes':self.tasks}),('project',self.p)]:
            save(self.root/(name+'.json'),obj)
        stdin=io.TextIOWrapper(io.BytesIO(json.dumps(self.dec).encode()))
        with patch.object(sys,'stdin',stdin),patch.object(sys,'stdout',io.StringIO()) as out, \
                patch.object(sys,'argv',['edit.py',str(self.root),'--plan-only','--decisions','-']), \
                patch.object(edit,'render',side_effect=AssertionError),patch.object(edit,'lock',side_effect=AssertionError):
            edit.main()
        self.assertEqual(json.loads(out.getvalue())['timeline_duration'],3.75)

    def test_editor_routes_exact_take_and_source_window_before_any_encoding(self):
        save(self.root/'tasks.json',{'takes':self.tasks+[dict(self.tasks[0],id='newest')]})
        self.p.update(width=720,height=1280)
        with patch.object(edit,'run',side_effect=AssertionError), \
                patch.object(edit,'preview_source',side_effect=ValueError('stop before decode')) as select:
            with self.assertRaisesRegex(ValueError,'stop before decode'):
                edit.render(self.root,self.p,self.data,preview=True,decisions=self.dec)
        self.assertEqual(select.call_args.args[2:6],('A','T0',.25,2.25))
        self.assertFalse((self.root/'outputs').exists())

    def test_reordered_clips_and_non_preview_refused(self):
        self.dec['clips'].reverse()
        with self.assertRaisesRegex(ValueError,'原分镜顺序'):self.strict()
        with self.assertRaisesRegex(ValueError,'正式验收'):
            edit.render(self.root,self.p,self.data,preview=False,decisions=self.dec)

    def test_selection_copies_only_pinned_shots_and_rebases_timeline(self):
        self.data['shots'][1].update(selected_take='other', edit={'in':.25,'out':1.75})
        self.p['target_seconds'] = edit.sync_timeline(self.data)
        job = 'j' + '1'*32
        out = self.root/'outputs'/f'preview-{job}.mp4'
        for mode in ('native','narration','external'):
            self.p['audio_mode'] = mode
            original = copy.deepcopy((self.p, self.data, self.dec))
            with patch.object(edit,'render',return_value=out) as render:
                self.assertEqual(edit.render_selection(self.root,self.p,self.data,self.dec['clips'][1:],job),out)
            _,project,subset = render.call_args.args
            kwargs = render.call_args.kwargs
            self.assertEqual((project['audio_mode'],project['target_seconds']),(mode,1.5))
            self.assertEqual((kwargs['preflight_shots'],kwargs['preview'],kwargs['preview_job_id']),(['B'],True,job))
            shot, = subset['shots']
            self.assertEqual((shot['selected_take'],shot['timeline']),('T1',{'start':0,'end':1.5}))
            shot['edit']['in'] = 0
            project['auto_flow'].clear()
            self.assertEqual((self.p,self.data,self.dec),original)

    def test_selection_rejects_empty_missing_reordered_duplicate_or_changed_takes(self):
        a,b = self.dec['clips']
        self.p.update(width=720,height=1280)
        save(self.root/'tasks.json',{'takes':self.tasks})
        with patch.object(edit,'run',side_effect=AssertionError):
            for seq in ([],[dict(a,shot='unknown')],[b,a],[a,a],[dict(a,take='T1')],[dict(a,source_sha256='0'*64)]):
                with self.subTest(seq=seq), self.assertRaises(ValueError):
                    edit.render_selection(self.root,self.p,self.data,seq,'j'+'2'*32)
            with patch.object(edit,'probe',return_value={'duration':2.8,'audio':True}):
                with self.assertRaisesRegex(ValueError,'禁止补帧'):
                    edit.render_selection(self.root,self.p,self.data,[a],'j'+'3'*32)
        self.assertFalse((self.root/'outputs').exists())

    def test_selection_splices_external_mix_by_original_rendered_frames_without_touching_it(self):
        self.p.update(width=720,height=1280,audio_mode='external')
        self.data['shots'].insert(0,{'id':'intro','seconds':1.03})
        self.data['shots'].insert(2,{'id':'gap','seconds':2.03})
        save(self.root/'tasks.json',{'takes':self.tasks})
        mix = self.root/'audio/mix.wav'
        mix.parent.mkdir()
        mix.write_bytes(b'opaque mix')
        def stop_at_mix(args, **_):
            if args[-1].endswith('/mixed.mp4'):
                raise ValueError('stop at mix')
        with patch.object(edit,'run',side_effect=stop_at_mix) as command, \
                patch.object(edit,'compile_graphics',return_value=None), \
                patch.object(edit,'probe',return_value={'duration':3,'audio':True}), \
                patch.object(edit,'frame_count',side_effect=[72,48]), \
                patch.object(edit,'audio_duration',return_value=8):
            with self.assertRaisesRegex(ValueError,'stop at mix'):
                edit.render_selection(self.root,self.p,self.data,self.dec['clips'],'j'+'4'*32)
        args = command.call_args.args[0]
        graph = args[args.index('-filter_complex')+1]
        self.assertIn('atrim=start=1.000000000:duration=3.000000000',graph)
        self.assertIn('atrim=start=6.000000000:duration=2.000000000',graph)
        self.assertIn('concat=n=2:v=0:a=1[cut]',graph)
        self.assertEqual(mix.read_bytes(),b'opaque mix')
        self.assertFalse((self.root/'outputs').exists())
        with patch.object(edit,'audio_duration',return_value=7.5), self.assertRaisesRegex(ValueError,'未覆盖'):
            edit._mix_selection({'B':{'mix_start':6}},[{'shot':'B','duration':2}],mix)

if __name__=='__main__':unittest.main()
