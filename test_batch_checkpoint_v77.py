import tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from PIL import Image,ImageDraw
from core import write_json
from next_product import GridNavigator,Plan,Card,tile_bytes,NavigationStopped
from batch_workflow import run_batch
from batch_checkpoint_recovery import candidate
from test_batch_v56 import FakeOps,PIDS

class Checkpoint(unittest.TestCase):
 def setUp(self):
  t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
  self.first,self.second=PIDS[:2];self.uid='b'*32
  img=Image.new('RGB',(400,200),'white');d=ImageDraw.Draw(img)
  d.rectangle((6,6,164,138),fill=(120,40,20));d.ellipse((24,20,130,120),fill=(20,40,90))
  d.rectangle((186,6,344,138),fill=(20,140,80));d.ellipse((205,20,310,120),fill=(220,180,30))
  self.img=img;self.s=Card(0,0,170,146);self.t=Card(180,0,170,146)
  self.plan={'product_id':self.first,'window':[1,2],'grid':[3,[0,0,400,200]],'selected':vars(self.s),'target':vars(self.t),'target_hash':tile_bytes(img,self.t),'size':[400,200]}
  self.rows=[{'product_id':self.first,'index':1,'status':'completed','plan':self.plan,'navigation_verified':True,'navigation_intent':True,'next_product_id':self.second},
             {'product_id':self.second,'index':2,'status':'stopped','plan':{},'image':'pending','copy':'pending'}]
  self.checkpoint={'stage':'batch_workflow','run_id':self.uid,'status':'stopped','limit':2,'started_at':'2026-01-01T00:00:00Z','current_product_id':self.second,
     'first_product_id':self.first,'current_index':2,'completed_count':1,'list_total':3,'target_count':2,'products':self.rows}
  folder=self.root/'data/batch_history'/self.uid;write_json(folder/'report.json',self.checkpoint)
  write_json(folder/'first_locator.json',{'status':'reused_first_detail','product_id':self.first,'grid':{'hwnd':3,'rect':[0,0,400,200]},'image_size':[400,200],'red_selection':[0,0,170,146]})
  img.save(folder/'first_grid.png')
  self.nav=GridNavigator(self.root,sleep=lambda _:None);self.nav.total=Mock(return_value=3);self.nav.page_size=Mock(return_value=60)
  self.nav._paging=Mock(return_value=({},1,{}));self.current=Plan(self.first,(1,2),(3,(0,0,400,200)),self.s,self.t,tile_bytes(img,self.t),(400,200))
  self.nav._snapshot=Mock(return_value=(self.current,img));self.nav.resume_current=Mock(return_value=(self.second,3))
  self.erp=Mock();self.erp.product_id=self.first;self.intents=[]
 def test_snapshot_and_single_safe_navigation(self):
  def advance(pid,plan,seen,intent,stop):intent();return self.second
  self.nav.advance=Mock(side_effect=advance)
  with patch('copy_native_v39.ERP',return_value=self.erp):
   self.assertEqual(self.nav.resume_checkpoint(self.second,3,2,1,{},lambda:False,self.checkpoint,lambda:self.intents.append(True)),(self.second,3))
  self.assertEqual(self.intents,[True]);self.nav.advance.assert_called_once()
 def test_wrong_thumbnail_never_click(self):
  changed=self.img.copy();ImageDraw.Draw(changed).rectangle((186,6,344,138),fill='black')
  self.nav._snapshot=Mock(return_value=(self.current,changed));self.nav.advance=Mock()
  with patch('copy_native_v39.ERP',return_value=self.erp):
   with self.assertRaises(NavigationStopped):self.nav.resume_checkpoint(self.second,3,2,1,{},lambda:False,self.checkpoint,lambda:self.intents.append(True))
  self.nav.advance.assert_not_called();self.assertFalse(self.intents)
 def test_unknown_previous_restore_click_never_repeats(self):
  self.checkpoint['resume_navigation_intent']=True;self.checkpoint['resume_navigation_verified']=False;self.nav.advance=Mock()
  with patch('copy_native_v39.ERP',return_value=self.erp):
   with self.assertRaises(NavigationStopped):self.nav.resume_checkpoint(self.second,3,2,1,{},lambda:False,self.checkpoint,lambda:self.intents.append(True))
  self.nav.advance.assert_not_called()
 def test_current_second_never_clicks(self):
  self.erp.product_id=self.second;self.nav.advance=Mock()
  with patch('copy_native_v39.ERP',return_value=self.erp):
   self.assertEqual(self.nav.resume_checkpoint(self.second,3,2,1,{},lambda:False,self.checkpoint,lambda:None),(self.second,3))
  self.nav.advance.assert_not_called()
 def test_quantity_switch_finds_correct_prior_checkpoint(self):
  latest={'stage':'batch_workflow','limit':0,'first_product_id':self.first,'list_total':3}
  self.assertEqual(candidate(self.root,latest,2)['run_id'],self.uid)
  latest['first_product_id']='999999999';self.assertIsNone(candidate(self.root,latest,2))
 def test_failed_plan_retains_pending_product(self):
  write_json(self.root/'data/batch_workflow_result.json',self.checkpoint)
  ops=FakeOps(self.root);ops.idx=1;ops.resume_current=lambda *args:(self.second,3);ops.plan=Mock(side_effect=ValueError('当前商品编号或详情已改变'))
  r=run_batch(self.root,'a'*32,2,ops=ops,stop=lambda:False)
  self.assertEqual(r['status'],'stopped');self.assertEqual(len(r['products']),2);self.assertEqual(r['products'][-1]['product_id'],self.second)
class RetrySafety(unittest.TestCase):
 def test_transient_detail_rebinds_without_click(self):
  nav=GridNavigator(Path('/tmp'),sleep=lambda _:None)
  nav._resume_current_once=Mock(side_effect=[ValueError('当前商品编号或详情已改变'),('123456789',3)])
  self.assertEqual(nav.resume_current('123456789',3,2,1,{},lambda:False),('123456789',3))
  self.assertEqual(nav._resume_current_once.call_count,2)
 def test_nontransient_error_not_retried(self):
  nav=GridNavigator(Path('/tmp'),sleep=lambda _:None)
  nav._resume_current_once=Mock(side_effect=ValueError('不同商品'))
  with self.assertRaises(ValueError):nav.resume_current('123456789',3,2,1,{},lambda:False)
  self.assertEqual(nav._resume_current_once.call_count,1)
 def test_changing_quantity_does_not_erase_unverified_click(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);prior={'stage':'batch_workflow','run_id':'b'*32,'status':'stopped','limit':2,'completed_count':1,
    'first_product_id':PIDS[0],'current_product_id':PIDS[1],'current_index':2,'list_total':3,'target_count':2,
    'resume_navigation_intent':True,'resume_navigation_verified':False,
    'products':[{'product_id':PIDS[0],'status':'completed','index':1},{'product_id':PIDS[1],'status':'stopped','index':2}]}
   write_json(root/'data/batch_workflow_result.json',prior);ops=FakeOps(root)
   r=run_batch(root,'a'*32,0,ops=ops,stop=lambda:False)
   self.assertEqual(r['status'],'stopped');self.assertEqual(r['limit'],2);self.assertTrue(r['resume_navigation_intent']);self.assertFalse(ops.log)
 def test_completed_latest_does_not_resurrect_old_checkpoint(self):
  with tempfile.TemporaryDirectory() as d:
   self.assertIsNone(candidate(Path(d),{'stage':'batch_workflow','status':'completed','first_product_id':PIDS[0],'list_total':3},2))

if __name__=='__main__':unittest.main()
