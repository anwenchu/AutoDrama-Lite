"""Offline validation of contiguous explicit script-beat splits."""
import copy
import unittest
from test_workflow import WorkflowTest
import check

class BeatSplit(unittest.TestCase):
    setUp = WorkflowTest.setUp
    tearDown = WorkflowTest.tearDown
    review = WorkflowTest.review

    def split(self):
        self.p['target_seconds']=4
        a=copy.deepcopy(self.s);b=copy.deepcopy(self.s)
        b['id']='S002'
        a['beat_part']={'index':1,'count':2}
        b['beat_part']={'index':2,'count':2}
        self.data['shots']=[a,b]
        return a,b

    def test_legacy_single_beat_still_valid(self):
        self.assertEqual(check.validate(self.root,self.p,self.data),[])

    def test_complete_contiguous_split(self):
        self.split()
        self.assertEqual(check.validate(self.root,self.p,self.data),[])

    def test_duplicate_without_contract_rejected(self):
        a,b=self.split();a.pop('beat_part');b.pop('beat_part')
        self.assertTrue(any('拆镜契约' in e for e in check.validate(self.root,self.p,self.data)))

    def test_missing_or_reversed_part_rejected(self):
        for parts in ([1,3],[2,1],[True,2]):
            a,b=self.split();a['beat_part']['index']=parts[0];b['beat_part']['index']=parts[1]
            self.assertTrue(any('拆镜契约' in e for e in check.validate(self.root,self.p,self.data)))

    def test_noncontiguous_beat_rejected(self):
        a,b=self.split();middle=copy.deepcopy(a);middle.update(id='S003',beat_refs=['B002'],beat_part={'index':1,'count':1})
        self.data['shots']=[a,middle,b];self.data['required_beats']=['B001','B002']
        (self.root/'script.md').write_text('B001 first\nB002 next\n')
        self.assertTrue(any('节拍覆盖' in e for e in check.validate(self.root,self.p,self.data)))
