"""Offline regression tests. No real clicks, network requests or user files."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import amazon_copy_flow
import batch_workflow as batch
import generation_watch as generation
import test_recovery_v65 as sent_fixture
from copy_contract_v39 import field_values
from copy_native_v39 import ERP
from copy_saved_recovery import reopen_evidence, review_key
from core import write_json
from test_amazon_copy_v39 import PID, URL, FakeERP, Clock, reply
from test_batch_v56 import FakeOps, PIDS, UID, im
from test_copy_task_router_v51 import task, ID1, ID2, U2
from test_fixed_send_v61 import CID


class SaveSignals(unittest.TestCase):
    def setUp(self):
        e=self.e=ERP.__new__(ERP)
        e.h=1;e.g=Mock();e.guard=Mock();e.product_id=PID;e.sale_hwnd=2
        e.g.GetForegroundWindow.return_value=1;e.g.IsWindowEnabled.return_value=True
        e.g.GetWindowRect.return_value=(0,0,1600,1030)
        e.submit_window_rect=(0,0,1600,1030);e.submit_pane_rect=(520,100,1510,1020)
        e.submit_button_rect=(546,983,643,1008)
        e.receipt=Mock(return_value='修改成功！')
        e._save_crop=Mock(side_effect=lambda rect:rect)
        e._save_ocr=Mock(return_value='unknown')
        e.before_save_signal='success'
        e.save_diagnostics={'loading_observed':False,'foreground_wait_count':0}
        e.nodes=Mock(return_value=({'aid':PID},[],{'rect':list(e.submit_pane_rect)}))
        e.inspect_all=Mock(side_effect=AssertionError('unexpected field scan'))
        e.submit_button=Mock()
    def observe(self):
        c=Clock()
        with patch('copy_native_v39.time.monotonic',c.now),patch('copy_native_v39.time.sleep',c.sleep):
            return self.e.observe_saved(field_values(reply()))
    def test_old_native_success_cannot_hide_new_loading(self):
        self.e._save_ocr.side_effect=['loading','unknown']
        self.assertTrue(self.observe())
        self.assertTrue(self.e.save_diagnostics['loading_observed'])
        self.e.inspect_all.assert_not_called()
    def test_old_ocr_success_cannot_hide_new_loading(self):
        self.e.receipt.return_value=''
        self.e._save_ocr.side_effect=['loading','success','unknown','success']
        self.assertTrue(self.observe())
        self.assertEqual(self.e.save_diagnostics['verification_method'],'new_success_receipt')
    def test_error_wins_over_old_success(self):
        self.e._save_ocr.return_value='error'
        self.assertFalse(self.observe())
        self.assertEqual(self.e.save_diagnostics['state'],'save_error')
    def test_unreadable_and_same_success_are_not_a_transition(self):
        self.e._save_crop.side_effect=RuntimeError('covered')
        self.assertFalse(self.observe())
        self.e.inspect_all.assert_not_called()
    def test_missing_baseline_cannot_make_a_stale_message_new(self):
        self.e.before_save_signal='unreadable'
        self.assertFalse(self.observe())
    def test_changed_product_blocks_new_success(self):
        self.e.before_save_signal='unknown';self.e.nodes.return_value=({'aid':PIDS[1]},[],{})
        self.assertFalse(self.observe())
    def test_first_capture_before_disk_writes_is_retained(self):
        e=self.e;button={'aid':'btnBottom','hwnd':4,'rect':list(e.submit_button_rect)}
        e.submit_button.return_value=button;e.specific=Mock(return_value=(button,e.nodes.return_value[2]))
        e.editor_identity=Mock(return_value={'product_id':PID});e.mouse=Mock()
        e.g.WindowFromPoint.return_value=4;e.g.GetCursorPos.return_value=(594,995)
        e._save_ocr.side_effect=['unknown','loading','unknown']
        e.submit(button)
        self.assertEqual(e.first_save_signal,'loading')
        self.assertTrue(self.observe())
        e.mouse.click.assert_called_once()
    def test_reopen_requires_a_new_native_detail(self):
        e=self.e
        old={'product_id':PID,'main':1,'pid':11,'created':2.0,'detail':42}
        e.editor_identity=Mock(return_value=old.copy())
        self.assertFalse(e.detail_reopened(PID,old))
        e.editor_identity.return_value['detail']=91
        e.g.IsWindow.return_value=True
        self.assertFalse(e.detail_reopened(PID,old))
        e.g.IsWindow.return_value=False
        self.assertTrue(e.detail_reopened(PID,old))
        self.assertFalse(e.detail_reopened(PIDS[1],old))
        e.editor_identity.return_value.update(pid=14,created=3.0)
        self.assertTrue(e.detail_reopened(PID,old))


class CopyRecovery(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name)
        self.e=FakeERP();self.e.values=field_values(reply())
        self.r=task(status='submit_dispatched_unverified',phase='await_save_confirmation',
            write_started=True,submit_intent=True,submit_clicked=True,fields_verified=True,
            expected_fields=self.e.values.copy(),marketplace_publish=False,
            save_diagnostics={'state':'timeout_unverified','loading_observed':False,
                              'backend_receipt_verified':False,'before_signal':'success'})
        self.path=self.root/'data'/'copy_history'/ID1
        self.receipts=self.root/'copy_review_receipts.json'
        self.store()
        write_json(self.receipts,{review_key(self.r):{'method':'operator_verified_after_reopen'}})
        self.ops=batch.NativeOps(self.root,self.root)
        self.ops.erp=Mock(return_value=self.e);self.ops.verify_product=Mock()
        self.ops.step=Mock(side_effect=AssertionError('unexpected worker'))
        pause=patch('batch_workflow.time.sleep');pause.start();self.addCleanup(pause.stop)
    def store(self):
        for name in ('report.json','completion.json'):write_json(self.path/name,self.r)
    def copy(self):return self.ops.copy(PID,Mock())
    def tearDown(self):
        self.assertEqual(self.e.clicks,0);self.assertEqual(self.e.writes,[])
        self.ops.step.assert_not_called()
    def test_reviewed_run_preserved_without_submit(self):
        r=self.copy()
        self.assertTrue(batch.confirmed_copy(r,PID));self.assertEqual(r['prior_submit_run_id'],ID1)
        self.assertFalse(r['backend_receipt_verified']);self.assertFalse(r['submit_intent'])
    def test_edited_keywords_preserved(self):
        self.e.values['txtKeys']='carefully edited'
        self.assertEqual(self.copy()['existing_fields']['txtKeys'],'carefully edited')
    def test_same_uncertain_editor_is_not_enough(self):
        self.receipts.unlink()
        with self.assertRaises(batch.BatchStopped):self.copy()
    def test_future_product_recovers_without_receipt_file(self):
        self.receipts.unlink();self.e.detail_reopened=Mock(return_value=True)
        r=self.copy()
        self.assertEqual(r['reopen_evidence']['method'],'verified_new_product_detail')
    def test_partial_content_blocks(self):
        self.e.values['txtKeys']=''
        with self.assertRaises(batch.BatchStopped):self.copy()
    def test_changed_url_blocks(self):
        self.e.url=U2
        with self.assertRaises(batch.BatchStopped):self.copy()
    def test_changed_history_digest_blocks(self):
        self.r['expected_fields']['txtTitle']='different';self.store()
        with self.assertRaises(batch.BatchStopped):self.copy()
    def test_receipt_cannot_authorize_unconfirmed_click(self):
        self.r['submit_clicked']=False;self.store()
        self.assertIsNone(reopen_evidence(self.root,PID,self.r,self.e))
    def test_inconsistent_readbacks_block(self):
        self.e.inspect_all=Mock(side_effect=[self.e.values,{**self.e.values,'txtKeys':'new'}])
        with self.assertRaises(batch.BatchStopped):self.copy()
    def test_missing_or_conflicting_completion_blocks(self):
        write_json(self.path/'completion.json',{**self.r,'submit_clicked':False})
        with self.assertRaises(batch.BatchStopped):self.copy()
        (self.path/'completion.json').unlink()
        with self.assertRaises(batch.BatchStopped):self.copy()
    def test_read_only_receipt_never_triggers_empty_refill(self):
        self.e.values={k:'' for k in self.e.values}
        never=Mock(side_effect=AssertionError('unexpected AI'))
        r=amazon_copy_flow.run(self.root,ID2,erp_factory=lambda _:self.e,browser_factory=never)
        self.assertEqual(r['status'],'blocked_previous_task')
        never.assert_not_called()
    def test_standalone_recovery_uses_same_proof(self):
        never=Mock(side_effect=AssertionError('unexpected AI'))
        r=amazon_copy_flow.run(self.root,ID2,erp_factory=lambda _:self.e,browser_factory=never)
        self.assertEqual(r['status'],'submission_ui_completed')
        self.assertTrue(r['reused_saved_copy']);never.assert_not_called()
    def test_manual_edit_during_ai_wait_protected(self):
        self.e.values={k:'' for k in self.e.values};self.e.values['txtTitle']='manual edit'
        with self.assertRaisesRegex(RuntimeError,'已有新内容'):
            amazon_copy_flow.commit(self.e,PID,URL,reply(),{},Mock(),require_empty=True)
        self.assertEqual(self.e.values['txtTitle'],'manual edit')


class FastFixedReply(unittest.TestCase):
    def setUp(self):
        s=self.s=sent_fixture.SentRecovery();s.setUp();self.addCleanup(s.doCleanups)
        self.path=s.job/'generation.json';self.path.unlink()
        self.v={'state':'completion_candidate','current_turn_verified':True,
                'completion_evidence':'gallery_system_marker','result_marker_rect':[590,310,130,18],
                'result_actions_rect':[592,696,137,20],'turn_proof':{'method':'uia_footer','uia_matches':1}}
    def watch(self,seq,resume=False):
        ob=Mock();ob.observe.side_effect=seq;c=Clock();s=self.s
        with patch('generation_watch.JobLock'),patch('generation_watch.resume_target',return_value={'pid':1}):
            return generation.run(s.root,s.job.name,sent_fixture.UID,lambda *a,**kw:ob,
                timeout=4,clock=c.now,sleep=c.sleep,resume=resume)
    def test_two_exact_checks_without_busy(self):
        r=self.watch([(CID,self.v)]*2)
        self.assertTrue(generation.automatic_completion(r))
        self.assertEqual(r['completion_basis'],'verified_fixed_turn_twice')
        self.assertFalse(r['busy_seen'])
        self.assertTrue(self.s.route()['resume_sent_generation'])
        self.assertTrue(generation.automatic_completion(self.watch([(CID,self.v)]*2,resume=True)))
    def test_cached_exact_ocr_and_marker_are_accepted(self):
        samples=[(CID,{**self.v,'turn_proof':{'method':method,'ocr_matches':1}}) for method in ('ocr_exact_footer','ocr_exact_cached')]
        self.assertTrue(generation.automatic_completion(self.watch(samples)))
    def test_single_good_frame_cannot_trigger_download(self):
        r=self.watch([(CID,self.v)]+[(CID,{'state':'unknown'})]*8)
        self.assertFalse(generation.automatic_completion(r))
    def test_mismatched_unverified_token_blocks(self):
        r=self.watch([(CID,{**self.v,'current_turn_verified':False})]*8)
        self.assertFalse(generation.automatic_completion(r))
    def test_conflicting_marker_blocks(self):
        r=self.watch([(CID,{**self.v,'turn_proof':{'method':'ocr_exact_footer','ocr_matches':1,'ocr_conflict':True}})]*8)
        self.assertFalse(generation.automatic_completion(r))
    def test_prior_click_or_other_turn_never_replayed(self):
        r=self.watch([(CID,self.v)]*2)
        self.assertFalse(generation.can_reobserve_completed(self.s.c,{**r,'image_turn_token':'f'*20}))
        write_json(self.s.job/'visual_download.json',{'click_intent':True})
        self.assertFalse(generation.can_reobserve_completed(self.s.c,r))
        with self.assertRaises(batch.BatchStopped):self.s.route()


class WorkbenchStatus(unittest.TestCase):
    def test_resume_shows_latest_checkpoint_and_not_old_preparation(self):
        from workflow_console import relevant_checkpoint
        saved={'stage':'batch_workflow','status':'stopped','products':[{'product_id':PID}],
               'updated_at':'2026-12-22T09:15:19+00:00'}
        self.assertTrue(relevant_checkpoint(saved,{'finished_at':'2026-12-22T08:55:18+00:00'}))
        self.assertFalse(relevant_checkpoint(saved,{'finished_at':'2026-12-22T09:25:18+00:00'}))
        self.assertFalse(relevant_checkpoint({**saved,'products':[]},{}))
        self.assertFalse(relevant_checkpoint({**saved,'status':'completed'},{}))


class BatchContinuation(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name)
        self.ops=ops=FakeOps(self.root);ops.idx=1
        self.pid=PIDS[1];self.im=im(self.pid)
        ops.resume_current=Mock(return_value=(self.pid,3))
        self.native=batch.NativeOps(self.root,self.root);self.native.verify_product=Mock()
        self.native.verify_old_images=Mock()
        ops.reuse_checkpoint_image=self.native.reuse_checkpoint_image
        ops.image=Mock(side_effect=AssertionError('unexpected image operation'))
        write_json(self.root/'data/config.json',{'output':str(self.root/'absent')})
        write_json(self.root/'data/erp_submit_result.json',self.im)
        self.first={'product_id':PIDS[0],'index':1,'status':'completed','image':'completed','copy':'completed',
                    'image_count':2,'image_job_id':'old','copy_run_id':ID1,'navigation_intent':True,
                    'navigation_verified':True,'next_product_id':self.pid}
        self.second={'product_id':self.pid,'index':2,'status':'stopped','image':'completed','copy':'pending',
                     'image_job_id':self.im['job_id'],'image_count':2,'plan':{}}
        self.state={'stage':'batch_workflow','run_id':'b'*32,'status':'stopped','limit':0,'list_total':3,'target_count':3,
                    'first_product_id':PIDS[0],'completed_count':1,'products':[self.first,self.second]}
        write_json(self.root/'data'/batch.REPORT,self.state)
    def go(self):return batch.run_batch(self.root,UID,0,ops=self.ops,stop=lambda:self.ops.stopflag)
    def test_resume_one_switch_after_verification(self):
        advance=self.ops.advance
        def next_item(*args):
            pid=advance(*args);self.ops.stopflag=True;return pid
        self.ops.advance=next_item
        r=self.go()
        self.assertEqual(r['status'],'operator_stopped',r.get('error'))
        self.assertEqual(r['completed_count'],2);self.assertEqual(self.ops.log.count(('click',self.pid)),1)
        self.assertEqual(r['products'][-1]['next_product_id'],PIDS[2])
        self.native.verify_old_images.assert_called_once()
        self.ops.image.assert_not_called()
    def test_mismatched_image_job_blocks_and_keeps_checkpoint(self):
        write_json(self.root/'data/erp_submit_result.json',{**self.im,'job_id':'wrong'})
        r=self.go();self.assertEqual(r['status'],'stopped')
        self.ops.image.assert_not_called();self.assertEqual(r['products'][-1]['image_job_id'],self.im['job_id'])
        self.assertNotIn(('copy',self.pid),self.ops.log)
    def test_wrong_resume_product_never_runs(self):
        self.ops.resume_current.return_value=(PIDS[2],3)
        r=self.go();self.assertEqual(r['status'],'stopped');self.ops.image.assert_not_called()
        self.assertNotIn(('copy',self.pid),self.ops.log)
    def test_inserted_first_item_same_completed_id_skipped(self):
        folder=self.root/'data'/'batch_history'/('b'*32)
        write_json(folder/'report.json',{**self.state,'marketplace_publish_clicked':False,'products':[self.first]})
        (self.root/'data'/batch.REPORT).unlink()
        ops=FakeOps(self.root);ops.pids=[PIDS[2],PIDS[0]]
        r=batch.run_batch(self.root,UID,0,ops=ops,stop=lambda:False)
        self.assertEqual(r['status'],'completed',r.get('error'))
        self.assertIn(('image',PIDS[2]),ops.log);self.assertNotIn(('image',PIDS[0]),ops.log)
        self.assertNotIn(('copy',PIDS[0]),ops.log)

if __name__=='__main__':unittest.main()
