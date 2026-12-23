import unittest
from unittest.mock import patch
import test_workflow as fixtures
from common import read,save
import review
import status
from common import file_hash


class ProgressReview(unittest.TestCase):
    setUp=fixtures.WorkflowTest.setUp
    tearDown=fixtures.WorkflowTest.tearDown
    review=fixtures.WorkflowTest.review

    def test_status_is_read_only_and_does_not_count_preview_as_final(self):
        (self.root/'outputs/preview-demo.mp4').write_bytes(b'fixture')
        before=(self.root/'reviews.json').read_bytes()
        state=status.progress(self.root,self.p,self.data)
        self.assertIn('未正式导出',state['stages'][-1]['artifact'])
        self.assertIn('1 份',state['stages'][-1]['artifact'])
        self.assertEqual(before,(self.root/'reviews.json').read_bytes())

    def test_changed_script_invalidates_only_related_review(self):
        (self.root/'script.md').write_text('B001 灯灭了。',encoding='utf-8')
        self.assertEqual(review.stage_status(self.root,self.p,self.data,'script'),'stale')
        self.assertEqual(review.stage_status(self.root,self.p,self.data,'director'),'stale')
        self.assertEqual(review.stage_status(self.root,self.p,self.data,'art'),'pass')

    def test_unresolved_blocker_cannot_pass(self):
        with self.assertRaisesRegex(ValueError,'未解决'):
            review.record(self.root,self.p,self.data,'script','pass','已检查',
                          [{'severity':'blocker','message':'漏戏','status':'open'}])

    def test_preflight_needs_stage_reviews(self):
        save(self.root/'reviews.json',{'preflight':'pending','fingerprint':''})
        with self.assertRaisesRegex(ValueError,'分阶段'):
            review.record(self.root,self.p,self.data,'preflight','pass','审查',[])

    def test_unknown_task_has_priority_over_new_generation(self):
        save(self.root/'tasks.json',{'takes':[{'id':'T1','shot_id':'S001','status':'submission_unknown'}]})
        self.assertIn('禁止重复付费',status.progress(self.root,self.p,self.data)['next_action'])

    def test_previews_cannot_pass_post_review(self):
        (self.root/'outputs/preview-test.mp4').write_bytes(b'fixture')
        with self.assertRaisesRegex(ValueError,'正式导出'):
            review.record(self.root,self.p,self.data,'post','pass','只看了预演',[])

    def test_post_review_stales_on_edit_but_not_budget_note(self):
        out=self.root/'outputs/final-100.mp4';out.write_bytes(b'export-fixture')
        save(out.with_suffix('.json'),{'preview':False,'inputs_fingerprint':review.post_inputs(self.root,self.p,self.data)})
        with patch('workflow.require_final_review'):
            review.record(self.root,self.p,self.data,'post','pass','离线测试导出文件已核对',[])
            self.p['budget_note']='修改预算说明不影响媒体内容'
            self.assertEqual(review.stage_status(self.root,self.p,self.data,'post'),'pass')
            self.s['edit']['in']=.2
            self.assertEqual(review.stage_status(self.root,self.p,self.data,'post'),'stale')
        # An unmatched post record can no longer claim delivery outside this isolated fingerprint check.
        self.s['edit']['in']=0
        self.assertEqual(review.stage_status(self.root,self.p,self.data,'post'),'stale')

    def test_failed_director_is_repaired_before_producing_missing_frames(self):
        review.record(self.root,self.p,self.data,'director','fail','关键产品画面缺失',[{'severity':'major','status':'open'}])
        self.s.pop('first_frame',None)
        state=status.progress(self.root,self.p,self.data)
        self.assertIn('修复未通过的分镜',state['next_action'])
