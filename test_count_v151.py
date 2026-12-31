import tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from contextlib import nullcontext
from image_saved_recovery import stable_total,recover_by_count
from image_stage import StageError
from workflow_integrated import read
class CountTests(unittest.TestCase):
 def setUp(self):
  t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
  self.ctx=dict(root=Path(t.name),job=Path(t.name)/'job',product_id='123456789',count=3)
  self.ob=Mock()
  self.ok=dict(state='count_candidate',product_id='123456789',image_count=6)
 def run_samples(self,*samples):
  self.ob.sample_count.side_effect=samples
  return stable_total(self.ctx,self.ob,sleep=lambda _:None,attempts=len(samples))
 def test_wait(self):
  self.assertEqual(self.run_samples(dict(state='loading'),self.ok,dict(state='unknown'),self.ok,self.ok),6)
  self.assertEqual(self.ob.sample_count.call_count,5)
 def test_wrong(self):
  with self.assertRaises(StageError):self.run_samples(self.ok,dict(self.ok,product_id='987654321'))
 def test_partial(self):
  for n in (3,4,5,7):
   sample=dict(self.ok,state='count_pending',image_count=n)
   with self.assertRaisesRegex(RuntimeError,f'实读 {n} 张'):self.run_samples(sample,sample)
   self.assertEqual(read(self.ctx['root']/'data/image_count_probe.json')['observations'][-1]['image_count'],n)
 def test_plus(self):
  with self.assertRaisesRegex(RuntimeError,'占位框'):self.run_samples(dict(state='unknown',reason='plus_unverified'))
 def test_saved(self):
  old=dict(status='submit_outcome_unverified',submit_intent=True,save_clicked=True)
  self.ob.sample_count.side_effect=[dict(state='loading'),self.ok,self.ok]
  with patch('image_saved_recovery.JobLock',return_value=nullcontext()),patch('image_saved_recovery.latest',return_value=old),patch('image_saved_recovery.publish',side_effect=lambda c,r:r):
   r=recover_by_count(self.ctx,lambda *_:self.ob,sleep=lambda _:None)
  self.assertEqual(r['status'],'submission_count_accepted')
  self.assertFalse(r['backend_receipt_verified'])
  self.ob.click.assert_not_called()
