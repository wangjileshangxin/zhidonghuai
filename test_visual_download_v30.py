"""Real screenshots supplied December 17, plus guarded download regression."""
import tempfile,unittest,shutil
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image
import visual_download as d
from generation_watch import inspect_frame
from result_card_vision import overlay_bottom,interior_point,button_candidates
from image_stage import StageError
from core import migrate_confirmed_download_dir,write_json
from batch_paste import read
import test_visual_download_v27 as old

class MarkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t=d.ROOT/'generation_templates'
        cls.idle=np.asarray(Image.open(d.ROOT/'test_fixtures/download_idle_v30.png').convert('RGB'))
        cls.hover=np.asarray(Image.open(d.ROOT/'test_fixtures/download_hover_v30.png').convert('RGB'))
        cls.saved=np.asarray(Image.open(d.ROOT/'test_fixtures/download_saved_v30.png').convert('RGB'))
        cls.i=d.geometry(cls.idle,cls.t);cls.h=d.geometry(cls.hover,cls.t)
    def test_new_caption_no_fixed_phrase(self):
        self.assertEqual(self.i['completion_evidence'],'single_image_system_marker')
        self.assertGreater(self.i['marker_score'],.99)
        self.assertGreater(self.i['action_score'],.99)
    def test_real_hover_tooltip(self):
        self.assertGreater(d.tooltip_proof(self.hover,self.h,(652,675),self.t)['tooltip_score'],.98)
    def test_before_hover_has_no_tooltip(self):
        self.assertIsNone(d.tooltip_proof(self.idle,self.i,(652,679),self.t))
    def test_wrong_icon_not_authorized(self):
        self.assertIsNone(d.tooltip_proof(self.hover,self.h,(691,675),self.t))
    def test_dynamic_gradient_bottom(self):
        aligned=self.idle.copy();aligned[4:4+self.hover.shape[0],:self.hover.shape[1]]=self.hover
        bottom=overlay_bottom(self.idle,aligned,self.i)
        self.assertEqual(bottom,703);self.assertEqual(button_candidates(self.i,self.idle.shape,bottom)[0],(652,679))
        self.assertEqual(interior_point(self.i,self.idle.shape),(674,490))
    def test_no_gradient_fallback(self):
        self.assertIsNone(overlay_bottom(self.idle,self.idle,self.i))
        self.assertIn((652,676),button_candidates(self.i,self.idle.shape))
    def test_completed_marker_without_reaction_row_rejected(self):
        a=self.idle.copy();a[762:800,580:820]=255
        with self.assertRaises(StageError):d.geometry(a,self.t)
    def test_two_markers_rejected(self):
        a=self.idle.copy();a[200:218,590:722]=a[385:403,590:722]
        with self.assertRaises(StageError):d.geometry(a,self.t)
    def test_mic_still_required(self):
        a=self.idle.copy();a[916:958,1605:1655]=255
        self.assertNotEqual(inspect_frame(a,1,self.t)['state'],'completion_candidate')
    def test_different_width_and_vertical_position(self):
        h=d.geometry(self.saved,self.t);self.assertEqual(h['completion_evidence'],'single_image_system_marker')
        self.assertEqual(h['result_marker_rect'][:2],(586,389))
    def test_shifted_window_layout(self):
        a=np.full_like(self.idle,255);a[12:,35:]=self.idle[:-12,:-35]
        v=d.geometry(a,self.t);self.assertEqual(v['result_marker_rect'][:2],(625,397))
    def test_not_multi_image_completion(self):
        self.assertEqual(inspect_frame(self.idle,2,self.t)['state'],'idle_unconfirmed')

class FlowTests(unittest.TestCase):
    def test_real_screenshot_sequence_hover_before_click(self):
        f=old.DispatchTests();f.setUp();shutil.copytree(d.ROOT/'generation_templates',f.root/'generation_templates')
        try:
            a=np.asarray(Image.open(d.ROOT/'test_fixtures/download_idle_v30.png').convert('RGB'))
            b=np.asarray(Image.open(d.ROOT/'test_fixtures/download_hover_v30.png').convert('RGB'))
            aligned=a.copy();aligned[4:4+b.shape[0],:b.shape[1]]=b
            f.ob.frame.side_effect=[(a,(0,0)),(a,(0,0)),(aligned,(0,0)),(aligned,(0,0)),(aligned,(0,0))]
            with patch.object(d,'load_job',return_value=f.ctx),patch.object(d,'load_state',return_value=f.state),patch.object(d.time,'sleep'):
                r=d.run(f.root,'job','run',observer_factory=lambda *a,**k:f.ob,wait=f.wait)
            self.assertEqual(r['status'],'download_file_observed',r.get('error'));self.assertEqual(r['hover_strategy'],'result_marker_and_action_row')
            self.assertEqual(f.ob.move.call_args_list[1].args[0],(674,490))
            f.ob.click_download.assert_called_once_with((652,679),'12345678')
            self.assertEqual(r['download_directory'],str(f.dl))
        finally:f.tearDown()
    def test_marker_path_never_clicks_without_tooltip(self):
        f=old.DispatchTests();f.setUp();shutil.copytree(d.ROOT/'generation_templates',f.root/'generation_templates')
        try:
            a=np.asarray(Image.open(d.ROOT/'test_fixtures/download_idle_v30.png').convert('RGB'));f.ob.frame.return_value=(a,(0,0))
            with patch.object(d,'load_job',return_value=f.ctx),patch.object(d,'load_state',return_value=f.state),patch.object(d.time,'sleep'):
                r=d.run(f.root,'job','run',observer_factory=lambda *a,**k:f.ob,wait=f.wait)
            self.assertEqual(r['status'],'stopped_before_click');self.assertGreater(r.get('hover_trials',0),0);f.ob.click_download.assert_not_called()
        finally:f.tearDown()

class DirectoryTests(unittest.TestCase):
    def test_migrate_default_preserves_other_values(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);preferred=root/'浏览器下载';preferred.mkdir();legacy=root/'Downloads';p=root/'config.json'
            old={'download':str(legacy),'exe':'example','output':'my archive','image_ai':'豆包','custom':'keep'}
            write_json(p,old);self.assertTrue(migrate_confirmed_download_dir(p,preferred,legacy))
            self.assertEqual(read(p),{**old,'download':str(preferred)})
            self.assertFalse(migrate_confirmed_download_dir(p,preferred,legacy))
    def test_no_override_custom_or_missing_folder(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);preferred=root/'浏览器下载';legacy=root/'Downloads';p=root/'config.json'
            old={'download':str(legacy),'exe':'example'};write_json(p,old)
            self.assertFalse(migrate_confirmed_download_dir(p,preferred,legacy));self.assertEqual(read(p),old)
            preferred.mkdir();old['download']=str(root/'custom');write_json(p,old)
            self.assertFalse(migrate_confirmed_download_dir(p,preferred,legacy));self.assertEqual(read(p),old)
    def test_unique_new_chinese_filename_with_suffix(self):
        f=old.FileTests();f.setUp()
        try:
            f.photo('电商白底产品图精修 (7).png');before=d.snapshot(f.folder)
            actual=f.photo('电商白底产品图精修 (8).png')
            self.assertEqual(f.wait(before)[0],actual)
        finally:f.tearDown()
