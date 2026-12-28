import sys,types,unittest
from unittest.mock import Mock,patch
from pathlib import Path
import numpy as np
from auto_send import SendCheck,ROOT,inspect_frame
from image_stage import StageError
from test_send_evidence_v28 import actual

class ScrollTests(unittest.TestCase):
    def setUp(self):
        self.a=Mock();self.a.root=ROOT;self.a.empty_address.return_value=True
        self.c=SendCheck(self.a);self.c.ensure_foreground=Mock(return_value=False)
        self.mouse=Mock();self.p=types.ModuleType('pywinauto');self.p.mouse=self.mouse
    def test_scroll_is_not_click_and_max_two(self):
        with patch.dict(sys.modules,{'pywinauto':self.p}):
            for _ in range(2):
                self.c.scroll_candidate=(100,200)
                self.assertTrue(self.c.reveal_footer())
            self.c.scroll_candidate=(100,200);self.assertFalse(self.c.reveal_footer())
        self.assertEqual(self.mouse.scroll.call_count,2)
        self.mouse.scroll.assert_called_with(coords=(100,200),wheel_dist=-3)
        self.a.click.assert_not_called()
    def test_address_change_prevents_scroll(self):
        self.a.empty_address.return_value=False;self.c.scroll_candidate=(100,200)
        with patch.dict(sys.modules,{'pywinauto':self.p}):
            with self.assertRaises(StageError):self.c.reveal_footer()
        self.mouse.scroll.assert_not_called()
    def test_no_candidate_no_scroll(self):
        self.assertFalse(self.c.reveal_footer());self.mouse.scroll.assert_not_called()
    def test_clipped_prompt_scroll_then_two_stable_frames(self):
        ready=((10,20),np.zeros((20,30,3),np.uint8),{})
        attempts=iter([None,ready,ready])
        def observed(count):
            r=next(attempts)
            self.c.last_diagnostic={'gate':'prompt_footer_not_matched' if r is None else 'send_ready'}
            if r is None:self.c.scroll_candidate=(100,200)
            return r
        self.c.observe=Mock(side_effect=observed)
        with patch.dict(sys.modules,{'pywinauto':self.p}),patch('auto_send.time.sleep'):
            self.assertIs(self.c.wait_ready(1),ready)
        self.mouse.scroll.assert_called_once();self.assertEqual(self.c.observe.call_count,3)
        self.a.click.assert_not_called()
    def test_real_draft_missing_footer_requests_safe_point(self):
        a,v,*_=actual();v={**v,'count':1,'point':(1632,942),'toolbar_score':.999,'send_score':.999}
        self.c.capture=Mock(return_value=(a,(0,0)))
        with patch('auto_send.inspect_frame',return_value=v),patch('auto_send.verify_footer',return_value=None):
            self.assertIsNone(self.c.observe(1))
        self.assertEqual(self.c.last_diagnostic['gate'],'prompt_footer_not_matched')
        self.assertEqual(self.c.scroll_candidate,(984,844))
        self.a.click.assert_not_called()
    def test_actual_windows_cv_locator(self):
        import cv2
        if 'COLOR_RGB2GRAY' not in vars(cv2):self.skipTest('OpenCV not installed here')
        a,_,*_=actual();diagnostics={}
        v=inspect_frame(a,ROOT/'send_templates',diagnostics)
        self.assertIsNotNone(v,diagnostics)
        self.assertEqual(v['count'],1)
        self.assertGreater(v['send_score'],.98)
        from send_evidence import footer_scroll_point
        self.assertIsNotNone(footer_scroll_point(v,a.shape))
    def test_post_scroll_dispatch_does_not_scroll(self):
        a,v,*_=actual();v={**v,'count':1,'point':(1632,942),'toolbar_score':.999,'send_score':.999}
        self.c.capture=Mock(return_value=(a,(0,0)))
        with patch('auto_send.inspect_frame',return_value=v),patch('auto_send.verify_footer',return_value=None),patch.dict(sys.modules,{'pywinauto':self.p}):
            with self.assertRaises(StageError):self.c.dispatch(1,((1632,942),np.zeros((20,30,3),np.uint8),{}))
        self.mouse.scroll.assert_not_called();self.a.click.assert_not_called()

if __name__=='__main__':unittest.main()
