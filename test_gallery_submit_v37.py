"""Regression for 20261218 reports: carousel lazy loading and transient
ERP foreground change after a single confirmed submit click."""
import unittest
from unittest.mock import Mock
import numpy as np
from PIL import Image
from pathlib import Path
import gallery_vision as gv
import gallery_download as gd
import erp_submit as es
from image_stage import StageError
import test_gallery_v33 as gallery
import test_erp_submit_v35 as submit

class PlaceholderTests(unittest.TestCase):
    def test_actual_gray_and_shimmer(self):
        for name in ('gallery_gray_v37.png','gallery_shimmer_v37.png'):
            with self.subTest(name=name):
                a=np.asarray(Image.open(Path(__file__).parent/'test_fixtures'/name).convert('RGB'))
                self.assertTrue(gv.placeholder_tile(a,(0,0,a.shape[1],a.shape[0])))
    def test_loaded_real_tiles_and_white_not_placeholder(self):
        ob=gallery.SimGallery(None)
        for a in ob.tiles:
            self.assertFalse(gv.placeholder_tile(a,(0,0,a.shape[1],a.shape[0])))
        a=np.full((260,260,3),255,dtype=np.uint8)
        self.assertFalse(gv.placeholder_tile(a,(0,0,260,260)))

class GalleryLoadingTests(unittest.TestCase):
    def setUp(self):
        self.f=gallery.GallerySessionTests();self.f.setUp()
        self.calls=0
    def tearDown(self):self.f.tearDown()
    def delayed(self,persistent=False):
        ob=self.f.ob
        frame=ob.frame
        def render(cid):
            if ob.turns:self.calls+=1
            if ob.turns and self.calls>=3 and (persistent or self.calls<=9):
                real=ob.strip
                ob.strip=real.copy()
                # Only the newly presented tile is pending. The overlapping
                # already-downloaded tile remains an independent anchor.
                ob.strip[:,4*ob.pitch:4*ob.pitch+ob.w]=204
                try:return frame(cid)
                finally:ob.strip=real
            return frame(cid)
        ob.frame=render
    def test_loading_after_pan_recovers_without_duplicate_click(self):
        self.delayed()
        r=self.f.run_gallery()
        self.assertEqual(r['status'],'download_file_observed')
        self.assertEqual(self.f.ob.clicks,list(range(6)))
        self.assertEqual(len(self.f.ob.turns),1)
        self.assertTrue(r['gallery_waits'])
    def test_persistent_gray_stops_no_repeat_no_handoff(self):
        from unittest.mock import patch
        self.delayed(True)
        with patch.object(gd,'MAX_PAGE_WAIT',3),self.assertRaises(RuntimeError):
            self.f.run_gallery()
        self.assertEqual(self.f.ob.clicks,[0,1,2])
        self.assertEqual(len(self.f.ob.turns),1)
        self.assertEqual(self.f.out['downloaded_count'],3)
        self.assertFalse(self.f.out.get('actual_result_count_verified',False))
        self.assertIn('gray_placeholder',[x['reason'] for x in self.f.out['gallery_waits']])

class SubmitWaitTests(unittest.TestCase):
    def setUp(self):
        self.f=submit.ExecuteTests();self.f.setUp()
    def tearDown(self):self.f.tearDown()
    def test_foreground_temporarily_lost_after_loading(self):
        f=self.f
        f.a.observe.side_effect=[{'state':'loading'},{'state':'foreground_wait'},f.saved,f.saved]
        r=f.runit(timeout=5)
        self.assertEqual(r['status'],'submission_ui_completed')
        self.assertTrue(r['foreground_wait_observed']);f.a.click.assert_called_once()
    def test_foreground_wait_timeout_no_repeat(self):
        f=self.f;f.a.observe.return_value={'state':'foreground_wait'}
        r=f.runit()
        self.assertEqual(r['status'],'submit_dispatched_unverified')
        self.assertTrue(r['save_clicked']);self.assertFalse(r['ui_completion_observed'])
        self.assertEqual(f.runit(),r);f.a.click.assert_called_once()
    def adapter(self):
        a=es.NativeAdapter.__new__(es.NativeAdapter)
        a.hwnd=123;a.g=Mock();a.guard=Mock();a.sample=Mock()
        return a
    def test_native_observation_never_samples_foreign_window(self):
        a=self.adapter();a.g.GetForegroundWindow.return_value=456
        self.assertEqual(a.observe(),{'state':'foreground_wait'})
        a.guard.assert_called_once_with(foreground=False);a.sample.assert_not_called()
    def test_native_foreground_changes_mid_capture(self):
        a=self.adapter();a.g.GetForegroundWindow.return_value=123
        a.sample.side_effect=es.ForegroundPending('focus lost')
        self.assertEqual(a.observe(),{'state':'foreground_wait'})
    def test_identity_loss_not_treated_as_loading(self):
        a=self.adapter();a.guard.side_effect=StageError('wrong process')
        with self.assertRaises(StageError):a.observe()
    def test_other_product_not_treated_as_loading(self):
        a=self.adapter();a.g.GetForegroundWindow.return_value=123
        a.sample.side_effect=StageError('wrong product')
        with self.assertRaises(StageError):a.observe()

if __name__=='__main__':unittest.main()
