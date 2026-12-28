import json,unittest
from unittest.mock import Mock
from amazon_copy_flow import run
from test_copy_saved_recovery_v74 import SaveRecovery

class EmptyRefill(SaveRecovery):
 def blank(self):self.erp.values={k:'' for k in self.r['expected_fields']}
 def test_all_empty_refills_and_submits_once_without_ai(self):
  self.blank();r=self.execute()
  self.assertEqual(r['status'],'submission_ui_completed');self.assertTrue(r['empty_refill_used'])
  self.assertEqual(self.erp.values,self.r['expected_fields']);self.assertEqual(len(self.erp.writes),5);self.assertEqual(self.erp.clicks,1)
  self.browser.assert_not_called()
  archive=self.root/'data/copy_history'/('a'*32)/'before_empty_refill.json'
  self.assertTrue(json.loads(archive.read_text())['submit_clicked'])
  r2=run(self.root,'e'*32,erp_factory=lambda _:self.erp,browser_factory=self.browser,sleep=lambda _:None)
  self.assertEqual(r2['status'],'already_saved');self.assertEqual(self.erp.clicks,1)
 def test_partial_content_never_overwritten(self):
  self.blank();self.erp.values['txtTitle']=self.r['expected_fields']['txtTitle']
  r=self.execute();self.assertEqual(r['status'],'blocked_previous_task');self.assertEqual(self.erp.writes,[]);self.assertEqual(self.erp.clicks,0)
 def test_user_change_before_write_is_preserved(self):
  self.blank();base=self.erp.inspect_all;calls=[0]
  def inspect():
   calls[0]+=1
   if calls[0]==3:self.erp.values['txtTitle']='user change'
   return base()
  self.erp.inspect_all=inspect;r=self.execute()
  self.assertEqual(self.erp.values['txtTitle'],'user change');self.assertEqual(self.erp.writes,[]);self.assertEqual(self.erp.clicks,0)
  self.assertIn('不再全为空',r['error'])
 def test_partial_refill_recovers_without_new_ai(self):
  self.blank();self.erp.fail='txtBullet';r=self.execute()
  self.assertEqual(r['status'],'erp_write_incomplete');self.assertEqual(self.erp.clicks,0)
  self.erp.fail=None;r=run(self.root,'e'*32,erp_factory=lambda _:self.erp,browser_factory=self.browser,sleep=lambda _:None)
  self.assertEqual(r['status'],'submission_ui_completed');self.assertEqual(self.erp.clicks,1);self.browser.assert_not_called()
 def test_uncertain_second_submit_is_never_repeated(self):
  self.blank();self.erp.saved=False;r=self.execute();self.assertEqual(r['status'],'submit_dispatched_unverified');self.assertEqual(self.erp.clicks,1)
  self.blank();r=run(self.root,'e'*32,erp_factory=lambda _:self.erp,browser_factory=self.browser,sleep=lambda _:None)
  self.assertEqual(r['status'],'blocked_previous_task');self.assertEqual(self.erp.clicks,1)
if __name__=='__main__':unittest.main()
