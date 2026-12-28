import unittest
from unittest.mock import Mock,patch
from pathlib import Path
import numpy as np
from auto_send import SendCheck
from auto_draft import execute,resume_send,can_resume_send,load_state,resume_target
from batch_paste import marker,read
from core import write_json
from image_stage import StageError
import test_image_stage as fixture

class FocusTests(unittest.TestCase):
    def setUp(self):
        self.a=Mock();self.a.target={'hwnd':123,'pid':456,'browser_exe':'SunBrowser.exe'};self.a.h=123;self.a.select.return_value=self.a.target;self.a.g.GetForegroundWindow.return_value=123;self.a.g.IsIconic.return_value=False
        self.c=SendCheck(self.a)
    def test_foreground_no_change(self):
        with patch('task04_focus.bring_browser') as b:
            self.assertFalse(self.c.ensure_foreground());b.assert_not_called()
    def test_same_window_recovers(self):
        self.a.g.GetForegroundWindow.return_value=999
        with patch('task04_focus.bring_browser',return_value=True) as b:
            self.assertTrue(self.c.ensure_foreground());b.assert_called_once();self.a.identity_guard.assert_called_once();self.assertEqual(self.c.focus_events[0]['foreground_before'],999)
    def test_changed_identity_never_activates(self):
        self.a.select.return_value={**self.a.target,'pid':789}
        with patch('task04_focus.bring_browser') as b:
            with self.assertRaises(StageError):self.c.ensure_foreground()
            b.assert_not_called()
    def test_recovery_limit(self):
        self.a.g.GetForegroundWindow.return_value=999
        with patch('task04_focus.bring_browser',return_value=True) as b:
            for _ in range(3):self.c.ensure_foreground()
            with self.assertRaises(StageError):self.c.ensure_foreground()
            self.assertEqual(b.call_count,3)
    def test_failed_activation(self):
        self.a.g.GetForegroundWindow.return_value=999
        with patch('task04_focus.bring_browser',return_value=False):
            with self.assertRaises(StageError):self.c.ensure_foreground()
            self.assertFalse(self.c.focus_events[0]['restored'])
    def test_loss_resets_streak(self):
        frame=np.zeros((20,30,3),dtype=np.uint8);r=((1,2),frame,{})
        self.c.ensure_foreground=Mock(side_effect=[False,True,False]);self.c.observe=Mock(return_value=r)
        with patch('auto_send.time.sleep'):
            self.assertIs(self.c.wait_ready(6),r)
        self.assertEqual(self.c.observe.call_count,3)
    def test_observation_error_retries(self):
        frame=np.zeros((20,30,3),dtype=np.uint8);r=((1,2),frame,{})
        self.c.ensure_foreground=Mock(return_value=False);self.c.observe=Mock(side_effect=[RuntimeError('temporary focus'),r,r])
        with patch('auto_send.time.sleep'):
            self.assertIs(self.c.wait_ready(6),r)
        self.assertEqual(len(self.c.observations),3);self.assertIn('temporary focus',self.c.observations[0]['error'])

class ResumeTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.ImageStageTests();self.f.setUp();self.c=self.f.ctx;self.a=Mock();self.a.target={'hwnd':123,'pid':456,'browser_exe':'SunBrowser.exe'};self.a.preflight.return_value=((600,800),{'placeholder_score':.99});self.a.wait_for_prompt.return_value=((600,800),{'attachment_preview_verified':True,'upload_ui_clear':True,'visible_thumbnail_count':self.c['count']});self.a.empty_address.return_value=True;self.a.prepare_image_clipboard.side_effect=lambda c,p:{'source':'windows_shell_ole','paths':tuple(p),'formats':['CF_HDROP','Shell IDList Array'],'sequence':101};self.a.focus_for_paste.return_value={'method':'visible_text_caret'};self.a.set_text.return_value=102;self.a.composer_band.return_value=np.zeros((20,30,3),dtype=np.uint8)
        self.check=Mock();self.check.wait_ready.side_effect=RuntimeError('focus lost')
        self.r=execute(self.f.root,self.c['job'].name,'first',lambda root:self.a,auto_send=True,send_factory=lambda a:self.check)
    def tearDown(self):self.f.tearDown()
    def resume(self):
        self.check.wait_ready.side_effect=None;self.check.wait_ready.return_value=((10,20),np.zeros((20,30,3),dtype=np.uint8),{'visible_thumbnail_count':3})
        self.factory=Mock(return_value=self.a)
        return resume_send(self.f.root,self.c['job'].name,'second',self.factory,lambda a:self.check)
    def test_resume_no_repaste(self):
        self.assertTrue(can_resume_send(self.r));r=self.resume();self.assertEqual(r['status'],'send_dispatched_unverified');self.assertEqual(self.a.paste.call_count,2);self.a.open_fresh.assert_called_once();self.check.dispatch.assert_called_once();self.factory.assert_called_once_with(self.c['root'],expected=self.a.target)
    def test_no_resume_after_intent(self):
        for field in ('send_intent','send_dispatched','return_authorized','manual_submission_confirmed','generation_submitted'):
            self.assertFalse(can_resume_send({**self.r,field:True}))
        self.resume()
        with self.assertRaises(StageError):self.resume()
        self.check.dispatch.assert_called_once()
    def test_mismatched_marker_stops(self):
        write_json(marker(self.c),{**self.r,'run_id':'wrong'})
        with self.assertRaises(StageError):self.resume()
        self.check.dispatch.assert_not_called()
    def test_legacy_report_binding(self):
        legacy={k:v for k,v in self.r.items() if k!='browser_target'};d=self.c['root']/'data'
        w={'product_id':self.c['product_id'],'count':self.c['count'],'status':'local_workflow_complete','started_at':'2020','steps':{'prepare':{'job_folder':'C:\\jobs\\'+self.c['job'].name}}}
        b={'product_id':self.c['product_id'],'count':self.c['count'],'platform':'豆包','foreground_verified':True,'started_at':'2021','finished_at':'2021','ads_target':self.a.target}
        write_json(d/'workflow_integrated_result.json',w);write_json(d/'task04b86_result.json',b)
        self.assertEqual(resume_target(self.c,legacy),self.a.target)
        w['steps']['prepare']['job_folder']='C:\\jobs\\other';write_json(d/'workflow_integrated_result.json',w)
        with self.assertRaises(StageError):resume_target(self.c,legacy)
    def test_ambiguous_old_state(self):
        self.assertFalse(can_resume_send({k:v for k,v in self.r.items() if k!='send_intent'}))

if __name__=='__main__':unittest.main()
