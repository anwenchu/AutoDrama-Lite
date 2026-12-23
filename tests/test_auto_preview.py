import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/nc-drama/scripts'))
import check, edit
from auto_flow import configure
from common import save,read,file_hash,run,probe

FF=str(Path(__file__).resolve().parents[1]/'.venv/bin/ffmpeg')
FP=str(Path(__file__).resolve().parents[1]/'.venv/bin/ffprobe')

@unittest.skipUnless(Path(FF).is_file() and Path(FP).is_file(),'FFmpeg not available')
class AutoPreviewTests(unittest.TestCase):
    def test_preview_uses_latest_video_then_frame_then_label_without_pretending_review(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ,{'FFMPEG_BIN':FF,'FFPROBE_BIN':FP}):
            root=Path(temp)/'film';check.init(root,creative_policy=None)
            p=read(root/'project.json');p.update(width=160,height=284,target_seconds=3,audio_mode='native')
            configure(root,p,1,'用户授权自动模式')
            video=root/'videos'/'candidate.mp4';frame=root/'assets'/'frame.png'
            run([FF,'-v','error','-y','-f','lavfi','-i','color=red:s=160x284:r=24:d=0.5','-c:v','libx264','-pix_fmt','yuv420p',str(video)])
            run([FF,'-v','error','-y','-f','lavfi','-i','color=blue:s=160x284','-frames:v','1',str(frame)])
            shots=[{'id':'S001','seconds':1,'dialogue':[{'character':'C01','text':'你好'}],'edit':{'in':0,'out':1}},
                   {'id':'S002','seconds':1,'dialogue':[],'first_frame':'assets/frame.png','edit':{'in':0,'out':1}},
                   {'id':'S003','seconds':1,'dialogue':[],'edit':{'in':0,'out':1}}]
            data={'shots':shots};save(root/'tasks.json',{'takes':[{'id':'T1','shot_id':'S001','status':'downloaded','fingerprint':'stale','file':'videos/candidate.mp4','sha256':file_hash(video)}]})
            with contextlib.redirect_stdout(io.StringIO()): out=edit.render(root,p,data,preview=True)
            manifest=read(out.with_suffix('.json'))
            self.assertTrue(manifest['preview']);self.assertEqual([c['shot'] for c in manifest['clips']],['S001','S002','S003'])
            self.assertEqual([c['placeholder_kind'] for c in manifest['clips']],[None,'first_frame','missing'])
            self.assertTrue(all(c['review']=='uninspected' for c in manifest['clips']))
            self.assertIn('视频短于计划，预览以末帧占位补足',manifest['clips'][0]['issues'])
            self.assertIn('对白镜头没有原声音轨',manifest['clips'][0]['issues'])
            self.assertIn('视频缺失',manifest['clips'][1]['issues'])
            self.assertIn('素材缺失',manifest['clips'][2]['issues'])
            self.assertAlmostEqual(probe(out)['duration'],3,delta=.1)
