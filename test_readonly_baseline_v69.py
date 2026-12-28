import unittest,tempfile
from pathlib import Path
from unittest.mock import patch
from image_stage import StageError
from erp_submit import normalize_saved_originals,write_verification_result
from product_steps import image_request
import test_resume_return_v67 as fixture

class ReadOnlyBaseline(unittest.TestCase):
    def setUp(self):
        self.f=fixture.OriginalBaseline();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.c=self.f.ctx;self.rows=self.f.rows;self.images=self.f.captures
    def test_unhashed_old_snapshot_permitted_only_readonly(self):
        rows=normalize_saved_originals(self.c,{'allow_unrecorded_baseline':True},self.rows,self.images,True)
        self.assertEqual(sum(x['orange_border'] for x in rows),0)
        self.assertTrue(rows[0]['original_baseline_matched'])
        with self.assertRaises(StageError):normalize_saved_originals(self.c,{'allow_unrecorded_baseline':True},self.rows,self.images,False)
        with self.assertRaises(StageError):normalize_saved_originals(self.c,{},self.rows,self.images,True)
    def test_unhashed_snapshot_still_rejects_changed_product(self):
        images=self.images.copy();images[0]=images[1]
        with self.assertRaises(StageError):normalize_saved_originals(self.c,{'allow_unrecorded_baseline':True},self.rows,images,True)
    def test_existing_hash_still_checked(self):
        with self.assertRaises(StageError):normalize_saved_originals(self.c,{'original_baseline_sha256':'b'*64},self.rows,self.images,True)
    def test_worker_diagnostic_is_separate_from_prior_submit(self):
        self.c.update(job=self.root_job(),platform='豆包')
        original=self.c['job']/'erp_submit.json';original.write_text('ORIGINAL',encoding='utf8')
        result=write_verification_result(self.c,{'status':'verification_stopped','error':'原图不一致','submit_clicked_again':False})
        self.assertEqual(original.read_text(encoding='utf8'),'ORIGINAL')
        import json
        data=json.loads((self.f.data/'image_saved_recovery_result.json').read_text(encoding='utf8'))
        self.assertEqual(data,result);self.assertEqual(data['product_id'],self.f.pid);self.assertEqual(data['error'],'原图不一致')
    def root_job(self):
        p=self.f.root/'job';p.mkdir();return p
    def test_worker_watches_dedicated_fresh_report(self):
        req=image_request('image_verify_saved',{'job_id':'job','product_id':self.f.pid,'count':3,'platform':'豆包','run_id':None})
        self.assertEqual(req.report,'data/image_saved_recovery_result.json')
        self.assertIn('--verify-saved',req.args)

if __name__=='__main__':unittest.main()
