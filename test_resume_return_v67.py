import json,unittest,tempfile
from pathlib import Path
from unittest.mock import Mock,patch
from PIL import Image
from core import write_json
from test_fixed_send_v61 import UnsentHistoryTests as Fixture, CID,TOKEN
from batch_workflow import image_history,NativeOps,BatchStopped
from original_slot_baseline import normalize_original_rows
from erp_return import orange_border,assess_slots
from task04a import write

UID='a'*32
class ResumeReturn(unittest.TestCase):
    def setUp(self):
        self.f=Fixture();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.root=self.f.root;self.c=self.f.c;self.job=self.f.f.job;self.pid=self.f.f.pid
        self.d={'run_id':UID,'job_id':self.job.name,'product_id':self.pid,'count':3,'platform':'豆包','status':'download_file_observed'}
        write(self.job/'visual_download.json',self.d)
        self.r={'job_id':self.job.name,'product_id':self.pid,'count':3,'platform':'豆包','status':'stopped_before_dispatch','upload_dispatched':False,'erp_modified':False,'save_clicked':False}
        write(self.job/'erp_return'/'return.json',self.r)
    def route(self,r=None,d=None):
        if d is not None:write(self.job/'visual_download.json',d)
        if r is not None:write(self.job/'erp_return'/'return.json',r)
        with patch('return_handoff.automatic_paths',return_value=(1,2,3)),patch('erp_return.current',return_value=r or self.r),patch('erp_return.checked_paths',return_value=(1,2,3)):
            return image_history(self.root,self.pid,allow_current_sent=True)
    def test_original_downloaded_handoff_continues(self):
        out=self.route();self.assertTrue(out['resume_downloaded_return']);self.assertEqual(out['run_id'],UID)
    def test_uncertain_click_or_changed_task_stops(self):
        for changes in ({'add_slot_click_intent':True},{'add_slot_clicked':True},{'dialog_hwnd':23},{'filename_verified':True},{'upload_dispatched':True},{'erp_modified':True},{'status':'dispatch_intent'},{'job_id':'other'}):
            with self.subTest(changes=changes):
                with self.assertRaises(BatchStopped):self.route(r={**self.r,**changes})
    def test_corrupt_download_stops(self):
        with patch('return_handoff.automatic_paths',side_effect=ValueError('bad hash')):
            with self.assertRaises(BatchStopped):image_history(self.root,self.pid,allow_current_sent=True)
    def test_controller_reuses_download_without_send_or_download(self):
        old=self.route();ops=Mock();ops.root=self.root
        result={'stage':'erp_submit','product_id':self.pid,'job_id':self.job.name,'count':3,'status':'submission_ui_completed',
                'ui_completion_observed':True,'submit_intent':True,'save_clicked':True,'observed_saved_image_count':6,'originals_deleted':False,'marketplace_publish_clicked':False}
        added={'status':'addition_count_observed'}
        ops.step.side_effect=[added,result]
        with patch('batch_workflow.image_history',return_value=old),patch('workflow_integrated.run') as archive,patch('return_handoff.prepare_automatic') as prepare,patch('erp_return.current',return_value=added),patch('erp_submit.latest',return_value=result):
            self.assertEqual(NativeOps.image(ops,self.pid,Mock()),result)
        archive.assert_not_called();prepare.assert_called_once()
        self.assertEqual([c.args[0].name for c in ops.step.call_args_list],['image_return','image_submit'])

class OriginalBaseline(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.data=self.root/'data';self.data.mkdir()
        self.n=3;self.pid='988475822';self.files=[{'sha256':str(i)} for i in range(3)]
        self.ctx={'root':self.root,'product_id':self.pid,'count':3,'files':self.files}
        self.src=Image.open(Path(__file__).parent/'test_fixtures'/'original_orange_slots_v67.png').convert('RGB')
        self.src.save(self.data/'task03abc_epic.png')
        self.slots=[{'state':'image_candidate','rect':[1218+i*137,172,1345+i*137,282]} for i in range(3)]
        self.slots.append({'state':'placeholder','rect':[1629,172,1756,282]})
        self.copy={'status':'clipboard_file_count_matched','product_id':self.pid,'visible_image_candidates':3,'epic':{'rect':[1218,172,1896,282]},'slots':self.slots}
        self.archive={'status':'originals_saved','product_id':self.pid,'count':3,'files':self.files,'folder':'abc'}
        self.prep={'product_id':self.pid,'files':self.files,'source_folder':'abc'}
        write_json(self.data/'task03abc_result.json',self.copy);write_json(self.data/'task03e_result.json',self.archive);write_json(self.data/'task04a_result.json',self.prep)
        self.captures=[self.src.crop((i*137+7,0,i*137+120,110)) for i in range(3)]+[self.src.crop((411,0,538,110))]
        self.rows=[{'state':'image_candidate','orange_border':orange_border(a),'reference_difference':30} for a in self.captures[:3]]+[{'state':'placeholder','orange_border':False,'reference_difference':0}]
    def test_real_original_orange_background_does_not_count_as_new_frame(self):
        self.assertTrue(self.rows[0]['orange_border']);self.assertTrue(self.rows[2]['orange_border'])
        rows,digest=normalize_original_rows(self.ctx,self.rows,self.captures)
        self.assertEqual(assess_slots(rows,3),'ready_to_add')
        self.assertTrue(rows[0]['raw_orange_border']);self.assertFalse(rows[0]['orange_border']);self.assertEqual(len(digest),64)
    def test_changed_product_or_thumbnail_stops(self):
        for bad in [Image.new('RGB',(113,110),'white'),self.captures[1]]:
            captures=self.captures.copy();captures[0]=bad
            with self.assertRaises(Exception):normalize_original_rows(self.ctx,self.rows,captures)
        write_json(self.data/'task03abc_result.json',{**self.copy,'product_id':'111111111'})
        with self.assertRaises(Exception):normalize_original_rows(self.ctx,self.rows,self.captures)
    def test_changed_archive_or_snapshot_digest_stops(self):
        with self.assertRaises(Exception):normalize_original_rows(self.ctx,self.rows,self.captures,'b'*64)
        write_json(self.data/'task03e_result.json',{**self.archive,'folder':'other'})
        with self.assertRaises(Exception):normalize_original_rows(self.ctx,self.rows,self.captures)
    def test_old_original_orange_frame_never_accepted(self):
        from PIL import ImageDraw
        im=self.src.copy();ImageDraw.Draw(im).rectangle((0,0,126,109),outline='#df892e')
        im.save(self.data/'task03abc_epic.png')
        with self.assertRaises(Exception):normalize_original_rows(self.ctx,self.rows,self.captures)

if __name__=='__main__':unittest.main()
