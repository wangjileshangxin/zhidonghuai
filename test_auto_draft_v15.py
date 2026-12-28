import unittest
from unittest.mock import Mock
import numpy as np
import test_image_stage as fixture
from image_stage import StageError
from auto_draft import execute,load_state,authorize_return,band_change,REPORT
from batch_paste import marker,read,report_base,persist
from draft_flow import status
from erp_return import replace_filename,can_reuse_dialog

class AutoDraftTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.ImageStageTests();self.f.setUp();self.c=self.f.ctx;self.a=Mock();self.a.preflight.return_value=((600,800),{'placeholder_score':.99});self.a.wait_for_prompt.return_value=((600,800),{'attachment_preview_verified':True,'upload_ui_clear':True,'visible_thumbnail_count':self.c['count']});self.a.empty_address.return_value=True;self.a.prepare_image_clipboard.side_effect=lambda c,p:{'source':'windows_shell_ole','paths':tuple(p),'formats':['CF_HDROP','Shell IDList Array'],'sequence':101};self.a.focus_for_paste.return_value={'method':'visible_text_caret'};self.a.set_text.return_value=102;self.a.composer_band.return_value=np.zeros((20,30,3),dtype=np.uint8)
    def tearDown(self):self.f.tearDown()
    def runit(self,uid='a'):
        return execute(self.f.root,self.c['job'].name,uid,lambda root:self.a)
    def test_single_chain(self):
        r=self.runit();self.assertEqual(r['status'],'draft_input_dispatched_unverified');self.assertEqual(self.a.paste.call_count,2);self.a.open_fresh.assert_called_once();self.a.set_text.assert_called_once_with(self.c['prompt']);self.assertFalse(r['attachment_count_verified']);self.assertFalse(r['prompt_verified']);self.assertFalse(r['generation_submitted']);self.assertEqual(status(self.c)['next_action'],'collect');self.assertTrue(r['prompt_paste_dispatched'])
    def test_order(self):
        self.runit();calls=[c[0] for c in self.a.mock_calls];self.assertLess(calls.index('prepare_image_clipboard'),calls.index('paste'));self.assertLess(calls.index('paste'),calls.index('wait_for_prompt'));self.assertLess(calls.index('wait_for_prompt'),calls.index('set_text'));self.assertGreater(len(calls)-1-calls[::-1].index('paste'),calls.index('set_text'))
    def test_no_repeat(self):
        self.runit();self.assertEqual(self.runit('b')['status'],'existing_attempt_no_repeat');self.assertEqual(self.a.paste.call_count,2);self.assertEqual(load_state(self.c)['status'],'draft_input_dispatched_unverified')
    def test_legacy_record_blocks(self):
        persist(self.c,report_base(self.c,'old'),True);self.assertEqual(self.runit()['status'],'existing_attempt_no_repeat');self.a.open_fresh.assert_not_called();self.a.paste.assert_not_called()
    def test_failed_image_paste(self):
        self.a.paste.side_effect=RuntimeError('unknown');r=self.runit();self.assertEqual(r['status'],'auto_draft_outcome_unverified');self.assertTrue(marker(self.c).exists());self.a.set_text.assert_not_called();self.runit('b');self.a.paste.assert_called_once()
    def test_visual_not_ready(self):
        self.a.wait_for_prompt.side_effect=RuntimeError('no stable change');r=self.runit();self.assertEqual(r['status'],'auto_draft_outcome_unverified');self.assertTrue(r['paste_dispatched']);self.a.set_text.assert_not_called()
    def test_prompt_failure(self):
        self.a.paste.side_effect=[None,RuntimeError('unknown')];r=self.runit();self.assertFalse(r.get('prompt_paste_dispatched',False));self.assertTrue(r['prompt_paste_intent']);self.assertEqual(self.runit('b')['status'],'existing_attempt_no_repeat');self.assertEqual(self.a.paste.call_count,2)
    def test_before_dispatch_retry(self):
        self.a.open_fresh.side_effect=RuntimeError('no browser');self.assertEqual(self.runit()['status'],'stopped_before_paste');self.assertIsNone(load_state(self.c));self.a.open_fresh.side_effect=None;self.assertEqual(self.runit('b')['status'],'draft_input_dispatched_unverified')
    def test_authorize_return_no_false_send(self):
        self.runit();authorize_return(self.c);s=status(self.c);self.assertTrue(s['return_authorized']);self.assertFalse(s['manual_submission_confirmed']);self.assertFalse(s['generation_submitted_by_program'])
    def test_return_without_draft_fails(self):
        with self.assertRaises(StageError):authorize_return(self.c)
    def test_job_changed(self):
        with self.assertRaises(StageError):execute(self.f.root,'wrong','a',lambda root:self.a)
        self.a.open_fresh.assert_not_called()
    def test_visual_change_fraction(self):
        a=np.zeros((10,10,3),dtype=np.uint8);b=a.copy();b[:3]=255;self.assertAlmostEqual(band_change(a,b),.3);self.assertEqual(band_change(a,a),0)

class FilenameTests(unittest.TestCase):
    def test_overwrite_prefilled(self):
        e=Mock();e.window_text.side_effect=['"old.png"','"new.png"'];guard=Mock();self.assertTrue(replace_filename(e,'"new.png"',guard));e.set_edit_text.assert_called_once_with('"new.png"');self.assertEqual(guard.call_count,2)
    def test_blank(self):
        e=Mock();e.window_text.side_effect=['','"new.png"'];self.assertFalse(replace_filename(e,'"new.png"',lambda:None))
    def test_mismatch(self):
        e=Mock();e.window_text.side_effect=['old','bad'];
        with self.assertRaises(StageError):replace_filename(e,'new',lambda:None)
    def test_guard(self):
        e=Mock();guard=Mock(side_effect=StageError('wrong dialog'))
        with self.assertRaises(StageError):replace_filename(e,'new',guard)
        e.set_edit_text.assert_not_called()
    def test_reuse(self):
        r={'status':'stopped_before_dispatch','upload_dispatched':False,'target_hwnd':1,'target_pid':2,'dialog_hwnd':3,'add_slot_clicked':True,'before_image_count':6,'before_orange_count':0}
        self.assertTrue(can_reuse_dialog(r,1,2,6));self.assertFalse(can_reuse_dialog(r,1,9,6));self.assertFalse(can_reuse_dialog({**r,'upload_dispatched':True},1,2,6));self.assertFalse(can_reuse_dialog({**r,'before_orange_count':1},1,2,6));self.assertFalse(can_reuse_dialog({**r,'status':'dispatch_intent'},1,2,6))
