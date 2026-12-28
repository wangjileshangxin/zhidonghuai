import unittest, tempfile
from pathlib import Path
from unittest.mock import patch, Mock
import numpy as np
from PIL import Image
from core import write_json
from image_stage import StageError, decode_image
import visual_download as d

class VisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t=d.ROOT/'generation_templates'
        cls.hover=np.asarray(Image.open(d.ROOT/'test_fixtures/download_hover_v27.png'))
        cls.idle=np.asarray(Image.open(d.ROOT/'test_fixtures/download_idle_v27.png'))
        cls.h=d.geometry(cls.hover,cls.t);cls.i=d.geometry(cls.idle,cls.t)
    def test_real_hover(self):
        point=d.hover_points(self.h,self.hover.shape)[0]
        self.assertEqual(point,(652,686));self.assertGreater(d.tooltip_proof(self.hover,self.h,point,self.t)['tooltip_score'],.98)
    def test_real_before_hover_no_click(self):
        self.assertIsNone(d.tooltip_proof(self.idle,self.i,d.hover_points(self.i,self.idle.shape)[0],self.t))
    def test_wrong_location_no_click(self):
        self.assertIsNone(d.tooltip_proof(self.hover,self.h,(690,686),self.t))
    def test_tooltip_shifted_no_click(self):
        a=self.hover.copy();a[639:665,619:685]=255
        a[639:665,709:775]=self.hover[639:665,619:685]
        self.assertIsNone(d.tooltip_proof(a,self.h,(652,686),self.t))
    def test_two_completion_captions_rejected(self):
        a=self.hover.copy();a[300:332,585:825]=a[731:763,585:825]
        with self.assertRaises(StageError):d.geometry(a,self.t)
    def test_blank_rejected(self):
        with self.assertRaises(StageError):d.geometry(np.full((600,900,3),255,np.uint8),self.t)

class FileTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.folder=Path(self.tmp.name);self.t=0
    def tearDown(self):self.tmp.cleanup()
    def sleep(self,s):self.t+=s
    def wait(self,before,originals=set()):return d.wait_file(self.folder,before,originals,timeout=3,clock=lambda:self.t,sleep=self.sleep)
    def photo(self,name='new.png'):
        p=self.folder/name;Image.new('RGB',(100,100),'red').save(p);return p
    def test_new_finished_file(self):
        before=d.snapshot(self.folder);p=self.photo()
        got,raw,meta=self.wait(before);self.assertEqual(got,p);self.assertEqual(meta['format'],'PNG')
    def test_no_new_file(self):
        self.photo();before=d.snapshot(self.folder)
        with self.assertRaises(RuntimeError):self.wait(before)
    def test_partial_file(self):
        before=d.snapshot(self.folder);self.photo();(self.folder/'new.crdownload').write_bytes(b'partial')
        with self.assertRaises(RuntimeError):self.wait(before)
    def test_multiple_new_files(self):
        before=d.snapshot(self.folder);self.photo();self.photo('other.png')
        with self.assertRaises(StageError):self.wait(before)
    def test_overwritten_file(self):
        p=self.photo();before=d.snapshot(self.folder);p.write_bytes(b'this changed')
        with self.assertRaises(StageError):self.wait(before)
    def test_reject_original(self):
        before=d.snapshot(self.folder);p=self.photo()
        with self.assertRaises(StageError):self.wait(before,{decode_image(p.read_bytes())['sha256']})
    def test_corrupt_file(self):
        before=d.snapshot(self.folder);(self.folder/'bad.png').write_bytes(b'not a png')
        with self.assertRaises(StageError):self.wait(before)

class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.job=self.root/'job';self.job.mkdir();self.dl=self.root/'downloads';self.dl.mkdir()
        self.ctx={'root':self.root,'job':self.job,'product_id':'123456789','count':1,'platform':'豆包','files':[{'sha256':'orig'}]}
        self.state={'job_id':'job','run_id':'run','product_id':'123456789','count':1,'platform':'豆包','send_dispatched':True,'status':'send_dispatched_unverified','browser_target':{'hwnd':1,'pid':1,'browser_exe':'test.exe'}}
        write_json(self.job/'generation.json',{**self.state,'status':'completion_observed','conversation_id':'12345678','busy_seen':True})
        write_json(self.root/'data/config.json',{'download':str(self.dl)})
        self.ob=Mock();self.ob.address.return_value='https://doubao.com/chat/12345678'
        self.frame=np.zeros((900,1500,3),np.uint8);self.ob.frame.return_value=(self.frame,(0,0))
        self.info={'scale':1,'footer_rect':(500,600,240,32)}
        self.ob.pointer.side_effect=lambda:self.ob.move.call_args.args[0]
        self.wait=Mock()
        p=self.dl/'output.png';Image.new('RGB',(100,100),'white').save(p);raw=p.read_bytes()
        self.wait.return_value=(p,raw,decode_image(raw))
    def tearDown(self):self.temp.cleanup()
    def execute(self,proof=True,manual=False):
        with patch.object(d,'load_job',return_value=self.ctx),patch.object(d,'load_state',return_value=self.state),patch.object(d,'geometry',return_value=self.info),patch.object(d,'tooltip_proof',return_value={'tooltip_score':.99} if proof else None),patch.object(d.time,'sleep'):
            return d.run(self.root,'job','run',manual,observer_factory=lambda *a,**k:self.ob,wait=self.wait)
    def test_one_click(self):
        r=self.execute();self.assertEqual(r['status'],'download_file_observed');self.ob.click_download.assert_called_once();self.assertTrue(Path(r['download_file']).is_file())
        with self.assertRaises(StageError):self.execute()
        self.ob.click_download.assert_called_once()
    def test_bound_download_return_path(self):
        r=self.execute()
        with patch.object(d,'load_state',return_value=self.state):
            self.assertEqual(d.verified_return_file(self.ctx),Path(r['download_file']))
            Path(r['download_file']).write_bytes(b'changed')
            with self.assertRaises(StageError):d.verified_return_file(self.ctx)
    def test_manual_unbound_no_auto_return_file(self):
        (self.job/'generation.json').unlink();self.execute(manual=True)
        self.assertIsNone(d.verified_return_file(self.ctx))
    def test_no_tooltip_never_click(self):
        r=self.execute(False);self.assertEqual(r['status'],'stopped_before_click');self.ob.click_download.assert_not_called()
    def test_wrong_chat_never_click(self):
        self.ob.address.return_value='https://doubao.com/chat/87654321'
        r=self.execute();self.assertEqual(r['status'],'stopped_before_click');self.ob.click_download.assert_not_called()
    def test_ambiguous_result_never_retry(self):
        self.wait.side_effect=RuntimeError('unknown')
        r=self.execute();self.assertEqual(r['status'],'download_outcome_unverified');self.assertTrue(r['click_intent'])
        with self.assertRaises(StageError):self.execute()
        self.ob.click_download.assert_called_once()
    def test_auto_requires_completion(self):
        (self.job/'generation.json').unlink();r=self.execute();self.assertEqual(r['status'],'stopped_before_click');self.ob.click_download.assert_not_called()
    def test_manual_current_chat_only(self):
        (self.job/'generation.json').unlink();r=self.execute(manual=True);self.assertEqual(r['conversation_binding'],'operator_selected_current_chat');self.assertFalse(r['erp_modified'])
    def test_mismatched_multicount_report_rejected(self):
        self.ctx['count']=3
        r=self.execute()
        self.assertEqual(r['status'],'stopped_before_click')
        self.ob.click_download.assert_not_called()

if __name__=='__main__':unittest.main()
