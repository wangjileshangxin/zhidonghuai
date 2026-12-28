"""One-shot Send regression tests; Windows interaction is mocked."""
import unittest
from unittest.mock import Mock
import numpy as np
from PIL import Image
from pathlib import Path
from auto_send import inspect_frame, footer_matches, verify_footer, stable, SendCheck, ROOT
from auto_draft import execute,load_state,authorize_return
from draft_flow import status
from image_stage import StageError
import test_image_stage as fixture

class SendTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.ImageStageTests();self.f.setUp();self.c=self.f.ctx
        self.a=Mock();self.a.preflight.return_value=((600,800),{'placeholder_score':.99});self.a.wait_for_prompt.return_value=((600,800),{'attachment_preview_verified':True,'upload_ui_clear':True,'visible_thumbnail_count':self.c['count']});self.a.empty_address.return_value=True;self.a.prepare_image_clipboard.side_effect=lambda c,p:{'source':'windows_shell_ole','paths':tuple(p),'formats':['CF_HDROP','Shell IDList Array'],'sequence':101};self.a.focus_for_paste.return_value={'method':'visible_text_caret'};self.a.set_text.return_value=102;self.a.composer_band.return_value=np.zeros((20,30,3),dtype=np.uint8)
        self.check=Mock();self.check.wait_ready.return_value=((100,200),np.zeros((20,30,3),dtype=np.uint8),{'visible_thumbnail_count':3,'full_prompt_verified':False})
    def tearDown(self):self.f.tearDown()
    def runit(self,uid='new'):
        return execute(self.f.root,self.c['job'].name,uid,lambda root:self.a,auto_send=True,send_factory=lambda a:self.check)
    def test_click_once_after_prompt(self):
        r=self.runit();self.assertEqual(r['status'],'send_dispatched_unverified');self.assertTrue(r['send_dispatched']);self.assertFalse(r['generation_submitted']);self.assertEqual(self.a.paste.call_count,2);self.check.dispatch.assert_called_once();self.assertEqual(status(self.c)['next_action'],'collect')
    def test_send_intent_written_before_click(self):
        def check(*args):self.assertEqual(load_state(self.c)['status'],'send_intent_recorded')
        self.check.dispatch.side_effect=check;self.runit();self.check.dispatch.assert_called_once()
    def test_no_repeat_after_success(self):
        self.runit();self.assertEqual(self.runit('other')['status'],'existing_attempt_no_repeat');self.check.dispatch.assert_called_once();self.assertEqual(self.a.paste.call_count,2)
    def test_not_ready(self):
        self.check.wait_ready.side_effect=RuntimeError('no button');r=self.runit();self.assertEqual(r['phase'],'send_not_ready');self.assertFalse(r['send_intent']);self.check.dispatch.assert_not_called();self.assertTrue(r['prompt_paste_dispatched'])
    def test_unknown_dispatch(self):
        self.check.dispatch.side_effect=RuntimeError('focus loss');r=self.runit();self.assertEqual(r['status'],'send_outcome_unverified');self.assertTrue(r['send_intent']);self.assertFalse(r['send_dispatched']);self.runit('other');self.check.dispatch.assert_called_once()
    def test_return_compatible(self):
        self.runit();authorize_return(self.c);self.assertTrue(status(self.c)['return_authorized'])
    def test_prompt_error_no_send(self):
        self.a.paste.side_effect=[None,RuntimeError('failed')];self.runit();self.check.wait_ready.assert_not_called()

class VisualTests(unittest.TestCase):
    def test_footer(self):
        self.assertTrue(footer_matches('本次任务共 6 张原始图片，仅处理本批，按顺序一图一结果，不拼图、不漏图、不重复。',6));self.assertFalse(footer_matches('本次任务共 5 张原始图片，仅处理本批，按顺序一图一结果，不拼图、不漏图、不重复。',6));self.assertFalse(footer_matches('已按顺序完成 6 张白底精修图。',6))
    def test_stable(self):
        a=np.zeros((30,30,3),dtype=np.uint8);b=a.copy();b[0:2]=255;self.assertTrue(stable(a,a));self.assertFalse(stable(a,b));self.assertFalse(stable(a,b[:2]))
    def test_blank(self):self.assertIsNone(inspect_frame(np.full((400,1100,3),255,dtype=np.uint8)))
    def test_preclick_guard(self):
        a=Mock();c=SendCheck(a);f=np.zeros((20,20,3),dtype=np.uint8);c.observe=Mock(return_value=None)
        with self.assertRaises(StageError):c.dispatch(3,((100,200),f,{}))
        a.click.assert_not_called()
    def test_preclick_changed(self):
        a=Mock();c=SendCheck(a);f=np.zeros((20,20,3),dtype=np.uint8);c.observe=Mock(return_value=((100,201),f,{}))
        with self.assertRaises(StageError):c.dispatch(3,((100,200),f,{}))
        a.click.assert_not_called()
    def test_preclick_exact(self):
        a=Mock();c=SendCheck(a);r=((100,200),np.zeros((20,20,3),dtype=np.uint8),{});c.observe=Mock(return_value=r);c.dispatch(3,r);a.click.assert_called_once_with((100,200))
    def test_footer_ocr_adapter(self):
        a=np.zeros((40,80,3),dtype=np.uint8);v={'footer6_score':0,'footer_box':(0,0,80,40)};ocr=Mock(return_value=([([], '本次任务共 3 张原始图片，仅处理本批，按顺序一图一结果，不拼图、不漏图、不重复。',.99)],0))
        self.assertEqual(verify_footer(a,v,3,ocr),'footer_ocr');self.assertIsNone(verify_footer(a,v,4,ocr))

class UploadSendTests(unittest.TestCase):
    def observed(self,name):
        # Mock only the existing CV send/footer locator to isolate the newly
        # added upload gate. Pixel data and progress recognition are real.
        from test_upload_v23 import state
        from unittest.mock import patch
        from auto_send import SendCheck
        rgb,_,cards=state(name);a=Mock();a.root=ROOT
        check=SendCheck(a);check.capture=Mock(return_value=(rgb,(0,0)))
        v={'count':1,'cards':cards,'point':(1000,220),'composer_rect':(50,20,1100,250),'toolbar_score':.99,'send_score':.99}
        with patch('auto_send.inspect_frame',return_value=v),patch('auto_send.verify_footer',return_value='footer_ocr') as footer:
            ready=check.observe(1)
            return ready,footer.call_count
    def test_loading_ring_blocks_blue_send_even_with_footer(self):
        ready,n=self.observed('loading');self.assertIsNone(ready);self.assertEqual(n,0)
    def test_clear_ring_allows_existing_footer_check(self):
        ready,n=self.observed('clear');self.assertIsNotNone(ready);self.assertEqual(n,1)
        self.assertTrue(ready[2]['upload_ui_clear']);self.assertFalse(ready[2]['upload_completion_verified'])

if __name__=='__main__':unittest.main()
