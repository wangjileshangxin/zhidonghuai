"""Regression for observed new completion badge and no-resend batch recovery."""
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import numpy as np
from PIL import Image
from generation_watch import inspect_frame, Observer, run
from gallery_vision import layout
from fixed_dialogs import exact_completion_text,verify_turn_rect
from batch_workflow import image_history,NativeOps,BatchStopped
from test_fixed_send_v61 import UnsentHistoryTests as Fixture, CID, TOKEN
from task04a import write
from auto_draft import load_state
ROOT=Path(__file__).resolve().parent
T=ROOT/'generation_templates'
UID='a'*32
class NewBadge(unittest.TestCase):
    def test_actual_frame_and_gallery_layout(self):
        frame=np.array(Image.open(ROOT/'test_fixtures/gallery_idle_v65.png').convert('RGB'))
        v=inspect_frame(frame,3,T,force_marker=True)
        self.assertEqual(v['state'],'completion_candidate')
        self.assertEqual(v['result_marker_rect'][:2],(590,310))
        self.assertEqual(v['result_actions_rect'][:2],(592,696))
        l,t,r,b=layout(frame,v,T)['strip']
        self.assertTrue(l<=590 and t<=363 and r>=1400 and b>=628)
        self.assertTrue(verify_turn_rect((590,656,882,676),v,(0,0)))
    def test_token_exact_even_display_space(self):
        for msg in ['本批完成：'+TOKEN,'本批完成： '+TOKEN,'本批完成: '+TOKEN]:
            self.assertTrue(exact_completion_text(msg,TOKEN))
        for msg in ['本批完成：'+TOKEN[:-1],'本批完成：'+TOKEN+'1','本批完成：'+'b'*20,'引用 本批完成：'+TOKEN]:
            self.assertFalse(exact_completion_text(msg,TOKEN))
    def test_multiple_visible_markers_are_not_accepted(self):
        frame=np.array(Image.open(ROOT/'test_fixtures/gallery_idle_v65.png').convert('RGB'))
        frame[150:168,590:722]=frame[310:328,590:722]
        self.assertEqual(inspect_frame(frame,3,T,force_marker=True)['state'],'idle_unconfirmed')
    def test_select_fixed_resume_only_original(self):
        o=Mock();o.root=ROOT;o.target={'pid':1};o.address.return_value='https://doubao.com/chat/'+CID
        with patch('fixed_dialogs.select_image',return_value=CID) as select:
            Observer.select_fixed_resume(o,CID);select.assert_called_once_with(ROOT,o.target)
        with patch('fixed_dialogs.select_image',return_value='38459492191987714'):
            with self.assertRaises(Exception):Observer.select_fixed_resume(o,CID)
class SentRecovery(unittest.TestCase):
    def setUp(self):
        self.f=Fixture();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.root=self.f.root;self.c=self.f.c;self.job=self.f.f.job;self.pid=self.f.f.pid
        self.a={**self.f.a,'run_id':UID,'status':'send_dispatched_unverified','phase':'await_generation',
                'send_intent':True,'send_dispatched':True}
        self.f.record(self.a)
        self.g={'job_id':self.job.name,'product_id':self.pid,'count':3,'platform':'豆包','run_id':UID,
                'stage':'generation_watch','status':'generation_unconfirmed','finished_at':'2026-12-20T08:12:35+00:00',
                'downloaded_count':0,'erp_modified':False,'conversation_id':CID,'fixed_chat_id':CID,
                'image_turn_token':TOKEN,'busy_seen':True}
        write(self.job/'generation.json',self.g)
    def route(self):
        return image_history(self.root,self.pid,allow_current_unsent=True,allow_current_sent=True)
    def test_resume_exact_dispatched_job(self):
        self.assertEqual(self.route(),{'resume_sent_generation':True,'job_id':self.job.name,'product_id':self.pid,'count':3,'run_id':UID})
    def test_no_download_replay(self):
        write(self.job/'visual_download.json',{'click_intent':True})
        with self.assertRaises(BatchStopped):self.route()
    def test_wrong_token_or_run_or_status_stops(self):
        for delta in ({'image_turn_token':'b'*20},{'run_id':'b'*32},{'status':'watching'},{'downloaded_count':1},{'conversation_id':'38459492191987714'}):
            with self.subTest(delta=delta):
                write(self.job/'generation.json',{**self.g,**delta})
                with self.assertRaises(BatchStopped):self.route()
    def test_ambiguous_click_marker_stops(self):
        self.f.record(self.a,{**self.a,'send_dispatched':False})
        with self.assertRaises(BatchStopped):self.route()
    def test_resume_watch_selects_original_and_verifies_current(self):
        ob=Mock();ob.observe.side_effect=[(CID,{'state':'completion_candidate','current_turn_verified':True,'completion_evidence':'gallery_system_marker'})]*2
        t=[0]
        with patch('generation_watch.JobLock'),patch('generation_watch.resume_target',return_value={'pid':1}):
            r=run(self.root,self.job.name,UID,lambda *args,**kw:ob,timeout=8,clock=lambda:t[0],sleep=lambda n:t.__setitem__(0,t[0]+n),resume=True)
        self.assertEqual(r['status'],'completion_observed');ob.select_fixed_resume.assert_called_once_with(CID)
        self.assertEqual(load_state(self.c),self.a)
    def test_total_controller_never_archives_or_sends_again(self):
        ops=Mock();ops.root=self.root
        g={**self.g,'status':'completion_observed','current_turn_verified':True}
        d={'status':'download_file_observed','downloaded_count':3,'count':3}
        returned={'status':'addition_count_observed'}
        final={'stage':'erp_submit','product_id':self.pid,'job_id':self.job.name,'count':3,'status':'submission_ui_completed',
               'ui_completion_observed':True,'submit_intent':True,'save_clicked':True,'observed_saved_image_count':6,
               'originals_deleted':False,'marketplace_publish_clicked':False}
        ops.step.side_effect=[g,d,returned,final]
        with patch('workflow_integrated.run') as archive,patch('return_handoff.prepare_automatic'),patch('erp_return.current',return_value=returned),patch('erp_submit.latest',return_value=final):
            self.assertEqual(NativeOps.image(ops,self.pid,Mock()),final)
        archive.assert_not_called()
        req=[call.args[0] for call in ops.step.call_args_list]
        self.assertEqual([r.name for r in req],['image_generate','image_download','image_return','image_submit'])
        self.assertIn('--resume',req[0].args);self.assertEqual(req[0].run_id,UID);self.assertEqual(req[1].run_id,UID)

if __name__=='__main__':unittest.main()
