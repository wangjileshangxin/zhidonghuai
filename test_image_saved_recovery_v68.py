"""Tests use a real browser preview and the user's later saved-looking UI."""
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from PIL import Image
from image_stage import StageError
from image_saved_recovery import matching_slot,inspect_saved,recover_saved
from test_erp_submit_v35 import rows
from test_fixed_send_v61 import UnsentHistoryTests as Fixture
from batch_workflow import image_history,NativeOps,BatchStopped
from task04a import write

ROOT=Path(__file__).parent
FIX=ROOT/'test_fixtures'

class ImageMatch(unittest.TestCase):
    def test_actual_previews_match_corresponding_saved_looking_slots(self):
        for i in range(3):
            with Image.open(FIX/f'recovery_source_{i}.png') as a,Image.open(FIX/f'recovery_slot_{i}.png') as b:
                score=matching_slot(b,a)
            self.assertLessEqual(score['mean'],9);self.assertLessEqual(score['large_fraction'],.08)
    def test_mismatched_or_missing_pictures_rejected(self):
        with Image.open(FIX/'recovery_source_0.png') as a,Image.open(FIX/'recovery_slot_1.png') as b:
            score=matching_slot(b,a)
        self.assertGreater(score['mean'],9)
        self.assertIsNone(matching_slot(Image.new('RGB',(10,10)),Image.new('RGB',(10,10))))

class Recovery(unittest.TestCase):
    def setUp(self):
        self.f=Fixture();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.ctx=self.f.c;self.job=self.f.f.job;self.root=self.f.root;self.pid=self.f.f.pid
        self.images=[Image.new('RGB',(127,110),'white')]*3+[Image.open(FIX/f'recovery_slot_{i}.png').copy() for i in range(3)]+[Image.new('RGB',(127,110),'white')]
        self.paths=[FIX/f'recovery_source_{i}.png' for i in range(3)]
        self.live={'state':'saved_candidate','rows':rows(3,False),'images':self.images,'thumbs':[]}
        self.added={'job_id':self.job.name,'product_id':self.pid,'count':3,'platform':'豆包','after_slots':rows(3,True)}
        self.old={'stage':'erp_submit','job_id':self.job.name,'product_id':self.pid,'count':3,'platform':'豆包','status':'submit_dispatched_unverified','submit_intent':True,'save_clicked':True,'loading_observed':True,'ui_completion_observed':False,'before_slots':rows(3,True),'originals_deleted':False,'marketplace_publish_clicked':False}
        self.ob=Mock();self.ob.sample.return_value=self.live
        baseline=[(Image.new('RGB',(127,110),'white'),False)]*3
        patcher=patch('image_saved_recovery.read_baseline',return_value=('baseline',baseline))
        patcher.start();self.addCleanup(patcher.stop)
    def test_saved_observation_reads_original_and_exact_result(self):
        with patch('image_saved_recovery.normalize_original_rows',return_value=(self.live['rows'],'baseline')):
            s=inspect_saved(self.ctx,self.ob,self.paths)
        self.assertEqual(len(s['scores']),3);self.ob.sample.assert_called_once_with(False,return_images=True)
    def test_recovery_does_not_click_and_preserves_ui_not_server_semantics(self):
        write(self.job/'erp_submit.json',self.old)
        with patch('image_saved_recovery.verified_addition',return_value=self.added),patch('image_saved_recovery.automatic_paths',return_value=self.paths),patch('image_saved_recovery.normalize_original_rows',return_value=(self.live['rows'],'baseline')):
            result=recover_saved(self.ctx,lambda c,a:self.ob,sleep=lambda _:None)
        self.assertEqual(result['status'],'submission_ui_completed')
        self.assertTrue(result['ui_completion_observed']);self.assertFalse(result['backend_receipt_verified'])
        self.ob.click.assert_not_called();self.assertEqual(self.ob.sample.call_count,2)
    def test_missing_images_or_unsaved_never_recover(self):
        for change in ({'state':'pending_local'},{'rows':rows(3,True)},{'images':self.images[:-1]}):
            self.ob.sample.return_value={**self.live,**change}
            with patch('image_saved_recovery.normalize_original_rows',return_value=(self.live['rows'],'baseline')):
                with self.assertRaises(StageError):inspect_saved(self.ctx,self.ob,self.paths)
    def test_wrong_generated_photo_blocks_progress(self):
        images=self.images.copy();images[3]=self.images[4]
        self.ob.sample.return_value={**self.live,'images':images}
        with patch('image_saved_recovery.normalize_original_rows',return_value=(self.live['rows'],'baseline')):
            with self.assertRaises(StageError):inspect_saved(self.ctx,self.ob,self.paths)
    def test_ambiguous_duplicate_files_stop(self):
        with patch('image_saved_recovery.normalize_original_rows',return_value=(self.live['rows'],'baseline')):
            with self.assertRaises(StageError):inspect_saved(self.ctx,self.ob,[self.paths[0],self.paths[0],self.paths[2]])
    def test_unstable_observation_does_not_publish_success(self):
        write(self.job/'erp_submit.json',self.old)
        self.ob.sample.side_effect=[self.live,{**self.live,'images':self.images[:-1]}]
        with patch('image_saved_recovery.verified_addition',return_value=self.added),patch('image_saved_recovery.automatic_paths',return_value=self.paths),patch('image_saved_recovery.normalize_original_rows',return_value=(self.live['rows'],'baseline')):
            with self.assertRaises(StageError):recover_saved(self.ctx,lambda c,a:self.ob,sleep=lambda _:None)
        from erp_submit import latest
        self.assertEqual(latest(self.ctx)['status'],'submit_dispatched_unverified')
        self.ob.click.assert_not_called()
    def test_old_click_without_loading_not_auto_recovered(self):
        write(self.job/'erp_submit.json',{**self.old,'loading_observed':False})
        with self.assertRaises(StageError):recover_saved(self.ctx,lambda c,a:self.ob,sleep=lambda _:None)
        self.ob.click.assert_not_called()
    def test_batch_routes_old_submission_to_read_only_verification(self):
        write(self.job/'erp_submit.json',self.old)
        with patch('erp_submit.verified_addition',return_value=self.added):
            r=image_history(self.root,self.pid,allow_current_sent=True)
        self.assertTrue(r['resume_saved_verification'])
    def test_batch_never_sends_downloads_or_clicks_again(self):
        old={'resume_saved_verification':True,'job_id':self.job.name,'product_id':self.pid,'count':3}
        result={**self.old,'status':'submission_ui_completed','ui_completion_observed':True,'observed_saved_image_count':6}
        ops=Mock();ops.root=self.root;ops.step.return_value=result;ops._image=NativeOps._image.__get__(ops,NativeOps)
        with patch('batch_workflow.image_history',return_value=old),patch('erp_submit.latest',return_value=result),patch('workflow_integrated.run') as archive:
            self.assertEqual(NativeOps.image(ops,self.pid,Mock()),result)
        archive.assert_not_called()
        self.assertEqual([c.args[0].name for c in ops.step.call_args_list],['image_verify_saved'])
        self.assertIn('--verify-saved',ops.step.call_args.args[0].args)

if __name__=='__main__':unittest.main()
