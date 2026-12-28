import os,tempfile,time,unittest
from pathlib import Path
from unittest.mock import Mock
from core import write_json
from copy_contract_v39 import field_values
from copy_saved_recovery import reopen_evidence
from amazon_copy_flow import run
from test_amazon_copy_v39 import FakeERP,PID,URL,TOKEN,reply

class SaveRecovery(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
  result=reply();result.pop('product_id');result.pop('task_token')
  self.r={'run_id':'a'*32,'resume_run_id':'b'*32,'product_id':PID,'amazon_url':URL,'task_token':TOKEN,
    'stage':'amazon_copy','status':'submit_dispatched_unverified','phase':'await_save_confirmation','submit_intent':True,
    'submit_clicked':True,'fields_verified':True,'write_started':True,'format_validated':True,'result':result,
    'expected_fields':field_values(result),'save_diagnostics':{'loading_observed':True,'last_check_error':'尚未打开商品详情'}}
  write_json(self.root/'data/copy_history'/('a'*32)/'report.json',self.r)
  self.comp=self.root/'data/copy_history'/('b'*32)/'completion.json';write_json(self.comp,self.r)
  self.folder=self.root/'data/batch_history'/('c'*32)
  self.before=self.folder/'first_before_click.json';self.after=self.folder/'first_locator.json';self.report=self.folder/'report.json'
  write_json(self.before,{'status':'first_click_prepared','red_selection':None,'grid':{'hwnd':9,'rect':[0,0,1760,500]}})
  write_json(self.after,{'status':'first_detail_verified','product_id':PID,'grid':{'hwnd':9,'rect':[0,0,1040,500]},
      'evidence':{k:True for k in ('red_match','photo_match','price_match','same_grid_control','same_list_total')}})
  write_json(self.report,{'run_id':'c'*32,'first_product_id':PID,'start_navigation_intent':'第一件商品'})
  t=time.time()-10
  for i,p in enumerate((self.comp,self.before,self.after,self.report)):os.utime(p,(t+i,t+i))
  self.erp=FakeERP();self.erp.values=dict(self.r['expected_fields']);self.browser=Mock(side_effect=AssertionError('never use browser'))
 def execute(self):return run(self.root,'d'*32,erp_factory=lambda _:self.erp,browser_factory=self.browser,sleep=lambda _:None)
 def test_readback_recovers_without_writes_or_clicks(self):
  r=self.execute();self.assertEqual(r['status'],'submission_ui_completed');self.assertTrue(r['reused_saved_copy'])
  self.assertFalse(r['backend_receipt_verified']);self.assertEqual(self.erp.clicks,0);self.assertEqual(self.erp.writes,[]);self.browser.assert_not_called()
 def test_field_mismatch_never_saves(self):
  self.erp.values['txtBullet']='other content';r=self.execute();self.assertEqual(r['status'],'blocked_previous_task')
  self.assertIn('只读核验未通过',r['error']);self.assertEqual(self.erp.clicks,0);self.assertEqual(self.erp.writes,[])
 def test_no_reopen_evidence_never_saves(self):
  self.after.unlink();r=self.execute();self.assertEqual(r['status'],'blocked_previous_task');self.assertEqual(self.erp.clicks,0)
 def test_older_reopen_cannot_prove_later_save(self):
  t=time.time();os.utime(self.comp,(t,t));self.assertIsNone(reopen_evidence(self.root,PID,self.r))
 def test_no_observed_loading_or_no_detail_cannot_recover(self):
  for d in ({'loading_observed':False,'last_check_error':'尚未打开商品详情'}, {'loading_observed':True,'last_check_error':'other'}):
   self.assertIsNone(reopen_evidence(self.root,PID,{**self.r,'save_diagnostics':d}))
 def test_other_product_reopen_never_authorizes(self):
  d={'status':'first_detail_verified','product_id':'999999999','grid':{'hwnd':9,'rect':[0,0,1040,500]},'evidence':{k:True for k in ('red_match','photo_match','price_match','same_grid_control','same_list_total')}}
  write_json(self.after,d);self.assertIsNone(reopen_evidence(self.root,PID,self.r))
if __name__=='__main__':unittest.main()
