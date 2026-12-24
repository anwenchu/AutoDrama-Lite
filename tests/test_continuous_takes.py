"""Exercise the director, captions and real-source timings without provider calls."""
import unittest
from unittest.mock import patch

import test_source_cut
import art
import captions
import dialogue_edit
import quality


class ContinuousTakeTests(unittest.TestCase):
    def test_anchor_order_and_only_one_copy_of_the_line(self):
        p = dict(continuous_takes=1, shot_design=1, creative_version=2, style='自然光')
        item = dict(kind='frame', references=['R', 'A'], prompt='门边一人，票还在手里。')
        with patch.object(art, 'item_for', side_effect=[dict(kind='location'), dict(kind='character')]):
            brief = art.image_prompt(None, p, item)
        self.assertLess(brief.index('图1 R'), brief.index('图2 A'))
        self.assertEqual(brief.count(item['prompt']), 1)
        shot = dict(characters=[], dialogue=[dict(text='晚了。', delivery='offscreen_in_scene')])
        body = quality._stage(p, shot, '门链一紧。门外答“晚了。”')
        self.assertIn('不切镜', body)
        self.assertIn('无人空镜', body)
        self.assertEqual(body.count('晚了。'), 1)

    def test_adapt_only_to_a_bounded_tail_and_real_room(self):
        shots = [dict(seconds=4, dialogue=[dict(until=1.9)]), dict(seconds=4)]
        sources = [('a', {'duration':4, 'audio':True}), ('b', {'duration':4, 'audio':True})]
        voice, quiet = [-23]*50 + [-58]*25, [-56]*75
        for levels, expected in (([voice,quiet], [55,41]), ([voice,voice], [48,48]),
                                 ([[-22]*75,quiet], [48,48])):
            with patch.object(dialogue_edit, '_levels', side_effect=levels):
                self.assertEqual(dialogue_edit.balance('ff',shots,sources,[48,48],24,96), expected)
        shots[1]['execution'] = dict(cues=[dict(until=2)])
        with patch.object(dialogue_edit, '_levels', side_effect=[voice,quiet]):
            self.assertEqual(dialogue_edit.balance('ff',shots,sources,[48,48],24,96), [48,48])

    def test_title_card_is_independent_of_dialogue(self):
        import tempfile
        from pathlib import Path
        import graphics
        with tempfile.TemporaryDirectory() as temp:
            f = graphics.compile_graphics(dict(width=1280,height=720),
                 {'id':'T','seconds':4,'edit':{'title':dict(text='门里门外',episode='第二集',at=1)}},
                 Path(temp)/'title.ass', 3)
            self.assertIn('第二集', f.read_text())
            self.assertIn('0:00:01.00,0:00:03.00', f.read_text())

    def test_caption_uses_audio_in_and_skips_background(self):
        shot = dict(id='S',dialogue=[dict(text='远处有人说话'),dict(text='先听我说')])
        clip = {'shot':'S','in':3,'duration':2,'audio_in':.25,
                'decision':dict(lines=[dict(start=.25,end=.45,caption=False),
                                       dict(start=.50,end=1.1,caption='听我说')])}
        self.assertEqual(list(captions.dialogue_events([shot], [clip], 10)), [(250,850,'听我说')])

    def test_cut_v2_uses_actual_beats_and_total_not_rehearsal(self):
        f = test_source_cut.CutPlanTest()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.p.update(api_seconds=3, target_seconds=3.75, creative_version=2)
        a,b = f.data['shots']
        a.update(edit={'in':0,'out':2.25}, execution={'cues':[dict(at=.01,until=.10,cue='握住')]})
        b.update(seconds=3, edit={'in':0,'out':1.5},execution={'cues':[]})
        f.rebind()
        f.dec['version'] = 2
        x,y = f.dec['clips']
        x.update(out=2.625, lines=[dict(start=.5,end=2.57)])
        y.update(out=1.625)
        self.assertEqual([c['frame_count'] for c in f.strict()['clips']], [57,33])
        x['lines'][0]['end'] = 2.8
        with self.assertRaisesRegex(ValueError, '实听窗口'):
            f.strict()
        x['lines'][0]['end'] = 2.57
        y['out'] += 1/24
        with self.assertRaisesRegex(ValueError, '相差 1 帧'):
            f.strict()
