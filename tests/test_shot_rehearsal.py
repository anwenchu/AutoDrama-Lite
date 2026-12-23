"""Exercise actual prompt transport and creative checks, never generate media."""
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/nc-drama/scripts'))
import common, grok, quality
from rehearsal import cuts


class RehearsalTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.p = dict(creative_version=2, creative_policy='enterprise-v1', ratio='9:16',fps=24,
                      characters=[dict(id='C1',name='甲'),dict(id='C2',name='乙')],
                      style='下场才有的夜雨', audio_mode='native')
        self.s = dict(id='S1',seconds=5,characters=['C1','C2'],prompt='甲问“谁？”乙推开门，乙说“是我。”',
                      execution=dict(cues=[dict(at=2,until=3,cue='乙推开门')]),
                      dialogue=[dict(speaker='C1',text='谁？',at=.6,until=1.6),
                                dict(speaker='C2',text='是我。',at=3.2,until=4.2)])
        self.provider = dict(kind='grok',model='fixture')
        common.save(self.root/'provider.json',self.provider)

    def prompt(self):
        return grok.build_body(self.root,self.p,self.s,self.provider)['prompt']

    def test_first_frame_isolates_future_plot_in_global_style(self):
        self.s['first_frame']='attached.png'
        with patch.object(grok,'data_uri',return_value='offline'):
            self.assertEqual(self.prompt(), self.s['prompt'])
            self.assertEqual(quality.audit_prompts(self.root,self.p,{'shots':[self.s]})['shots'][0]['prompt'],self.prompt())
            del self.p['creative_version']
            self.assertEqual(self.prompt(), self.p['style']+'\n'+self.s['prompt'])
        del self.s['first_frame']
        old=common.inputs(self.root,self.p,self.s)
        self.p['creative_version']=2
        self.assertNotEqual(old,common.inputs(self.root,self.p,self.s))
        self.assertIn(self.p['style'],self.prompt())

    def test_action_must_be_directed_not_merely_spoken(self):
        line=self.s['dialogue'][0]
        line['text']='乙推开门'
        self.s['prompt']='甲念“乙推开门”，乙说“是我。”'
        with self.assertRaisesRegex(ValueError,'模型正文'):
            self.prompt()

    def test_overlap_or_truncated_action_is_not_executable(self):
        self.s['execution']['cues'].append(dict(at=2.8,until=4,cue='乙说'))
        with self.assertRaisesRegex(ValueError,'前一个独立动作'):
            self.prompt()
        self.s['execution']['cues'].pop()
        self.s['edit']={'in':2.5,'out':5}
        with self.assertRaisesRegex(ValueError,'截断'):
            self.prompt()

    def test_dialogue_clock_and_cuts(self):
        self.s['dialogue']=self.s['dialogue'][1:]
        self.s['execution']['cues']=[]
        self.s['edit']={'in':3,'out':5}
        self.assertIn('是我。',self.prompt())
        self.s['edit']['out']=4
        with self.assertRaisesRegex(ValueError,'截断'):
            self.prompt()

    def test_repeated_line_must_exist_twice_and_speaker_cannot_overlap_self(self):
        self.s['dialogue'][1].update(speaker='C1',text='谁？')
        with self.assertRaisesRegex(ValueError,'重复次数'):
            self.prompt()
        self.s['prompt']+='甲追问“谁？”'
        self.s['dialogue'][1]['at']=1.0
        with self.assertRaisesRegex(ValueError,'同时说'):
            self.prompt()

    def test_reasoned_interruptions_not_prohibited(self):
        self.s['dialogue'][1]['at']=1.0
        self.assertIn('谁？',self.prompt())
        result=quality.audit_prompts(self.root,self.p,{'shots':[self.s]})
        self.assertEqual([r['at'] for r in result['shots'][0]['timeline']],[.6,1,2])
        self.assertIn('cross_talk',{f['code'] for f in result['findings']})

    def test_silent_static_image_is_valid(self):
        self.s.update(characters=[],dialogue=[],execution=dict(cues=[]),prompt='空走廊，固定镜头，远处传来脚步。')
        self.assertIn('空走廊',self.prompt())

    def test_match_only_checks_owned_sides_of_continuous_cuts(self):
        edge={'type':'continuous','from':'S1','to':'S2','match':'门开一半'}
        plan=dict(handoffs=[edge])
        a,b=dict(id='S1',end_state='门开一半，手停住'),dict(id='S2',start_state='门关着')
        self.assertEqual(cuts(dict(shots=[a]),plan)[0],[])
        self.assertEqual(cuts(dict(shots=[a,b]),plan)[0][0]['code'],'continuity')
        edge['type']='time_jump'
        edge.pop('match')
        self.assertEqual(cuts(dict(shots=[a,b]),plan)[0],[])

    def test_state_change_cannot_vanish_from_request(self):
        self.s.update(start_state='灯灭',end_state='灯亮',dialogue=[],prompt='空走廊。')
        self.s['execution']['cues']=[]
        with self.assertRaisesRegex(ValueError,'没有排演动作'):self.prompt()
        self.s['execution']['hold']='门始终合上'
        with self.assertRaisesRegex(ValueError,'没有排演动作'):self.prompt()
        self.s.update(start_state='门关着',end_state='门仍关着',prompt='空走廊，门始终合上。')
        self.assertIn('门始终合上',self.prompt())

    def test_dialogue_and_action_share_one_clock(self):
        self.s['prompt']='乙推开门，甲问“谁？”乙说“是我。”'
        with self.assertRaisesRegex(ValueError,'先后'):self.prompt()
        self.s['prompt']='甲问“谁？”乙说“是我。”乙推开门。'
        with self.assertRaisesRegex(ValueError,'先后'):self.prompt()
        self.s['execution']['cues'][0].update(at=3.5,until=4.5)
        self.assertIn('乙推开门',self.prompt())  # Intentionally overlapping.

    def test_external_lines_do_not_share_native_clock(self):
        self.p['audio_mode']='external'
        self.s['prompt']='乙推开门，甲问“谁？”乙说“是我。”'
        self.assertIn('乙推开门',self.prompt())

    def test_explicit_swapped_speakers_do_not_pass_by_both_names_being_present(self):
        self.s['prompt']='乙问“谁？”乙推开门，甲说“是我。”'
        with self.assertRaisesRegex(ValueError,'提示词却明确写成了 C2'):self.prompt()
        self.s['prompt']='甲问“谁？”乙推开门，甲低声答“是我。”'
        with self.assertRaisesRegex(ValueError,'提示词却明确写成了 C1'):self.prompt()
        self.s['prompt']='甲对乙问“谁？”乙推开门，乙对甲说“是我。”'
        self.assertIn('甲对乙',self.prompt())  # An addressee is not a speech tag.
        self.s['prompt']='C2 asks, “谁？”乙推开门。C1: “是我。”'
        with self.assertRaisesRegex(ValueError,'提示词却明确写成了 C2'):self.prompt()

    def test_mention_and_quoted_line_are_distinct(self):
        self.s['dialogue'][1]['text']='乙推开门'
        self.s['prompt']='甲问“谁？”乙推开门，乙说“乙推开门”'
        self.assertIn('乙推开门',self.prompt())

    def test_match_only_in_local_fields_or_dialogue_is_not_instructions(self):
        common.save(self.root/'workflow.json',dict(plan=dict(handoffs=[
            {'type':'continuous','from':'S1','to':'S2','match':'门开一半'}])))
        self.s['end_state']='门开一半'
        self.s['dialogue'][1]['text']='门开一半'
        self.s['prompt']='甲问“谁？”乙推开门。乙说“门开一半”。'
        with self.assertRaisesRegex(ValueError,'实际画面指令'):self.prompt()
        audit=quality.audit_prompts(self.root,self.p,dict(shots=[self.s]))
        self.assertIn('continuity',{f['code'] for f in audit['findings']})
        self.s['prompt']+='门开一半便停。'
        self.assertIn('门开一半便停',self.prompt())
        self.s.update(id='S2',start_state='门开一半',prompt='甲问“谁？”乙推开门。乙说“门开一半”。')
        with self.assertRaisesRegex(ValueError,'S2 的实际画面指令'):self.prompt()
        self.s['prompt']+='门开一半才停。'
        with self.assertRaisesRegex(ValueError,'第一个动作'):self.prompt()
        self.s['prompt']='开场门开一半。'+self.s['prompt']
        self.assertIn('开场门开一半',self.prompt())
        self.p.pop('creative_version')
        self.assertIn('乙推开门',self.prompt())

    def test_grok_duration_before_frame_production(self):
        self.s['seconds']=5.25
        report=quality.audit_prompts(self.root,self.p,dict(shots=[self.s]))
        self.assertTrue(any('整数秒' in f['evidence'] for f in report['findings']))
        self.assertIsNone(report['shots'][0]['prompt'])
        with self.assertRaisesRegex(ValueError,'整数秒'):self.prompt()

    def test_fail_closed_on_missing_v2_policy(self):
        with self.assertRaisesRegex(ValueError,'creative_policy'):
            quality.enabled({'creative_version':2})
        self.assertFalse(quality.enabled({}))

    def test_director_uses_real_plan_before_pass(self):
        common.save(self.root/'workflow.json',dict(plan=dict(handoffs=[{
            'type':'continuous','from':'S1','to':'S2','match':'门开一半'}])))
        self.p['characters']=[]
        self.s.update(characters=[],dialogue=[],execution=dict(risk='low',strategy='停住',fallback='切黑',
                      capability_evidence='测试',cues=[]),performance=[],prompt='门没开',
                      sound={k:'测试' for k in quality.SOUND_FIELDS},cinema={k:'测试' for k in (
                      'scene','dramatic_change','staging','camera_motivation','cut_motivation','reaction_time','screen_treatment')})
        with self.assertRaisesRegex(ValueError,'S1→S2'):
            quality.validate_direction(self.p,dict(shots=[self.s]),root=self.root)
