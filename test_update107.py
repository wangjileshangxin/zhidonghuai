import unittest,tempfile,hashlib
from pathlib import Path
from unittest.mock import patch,Mock
from original_mirror import sync
from test_fixed_send_v61 import prompt,TOKEN,CID
from auto_send import SendCheck
from test_amazon_copy_v39 import PID,text_reply
from copy_contract_v39 import extract_reply
class Update107(unittest.TestCase):
 def test_sync(self):
  with tempfile.TemporaryDirectory() as t:
   a=Path(t);d=a/PID/'originals'/'job';d.mkdir(parents=True)
   p=d/'01.jpg';p.write_bytes(b'abc')
   r=dict(product_id=PID,folder=str(d),count=1,status='originals_saved',files=[dict(index=1,filename=p.name,bytes=3,sha256=hashlib.sha256(b'abc').hexdigest())])
   self.assertEqual(sync(r,a,a/'image')[1],1)
   self.assertEqual(sync(r,a,a/'image')[1],0)
   p.write_bytes(b'bad')
   with self.assertRaises(ValueError):sync(r,a,a/'image')
 def test_dom(self):
  c=SendCheck(Mock(fixed_chat_id=CID));c.image_turn_token=TOKEN;c.expected_draft=prompt()
  with patch('doubao_draft_bridge.verify_draft',return_value=True):
   self.assertTrue(c.check_editor(3))
   with self.assertRaises(Exception):c.check_editor(2)
  with patch('doubao_draft_bridge.verify_draft',side_effect=RuntimeError):
   self.assertIs(c.check_editor(3),False)
 def test_keyword(self):
  s=text_reply().replace('Keywords:\nTF','Keywords:\n1. TF').replace('\nG4','\n2. G4')
  self.assertEqual(extract_reply(s,PID,'a'*32)['keywords'],'TF229C thermal cutoff\nG4A01229C fuse')
 def test_changed_region(self):
  from copy_native_v39 import ERP
  e=ERP.__new__(ERP);e.h=1;e.product_id=PID;e.guard=Mock();e.g=Mock()
  e.g.GetForegroundWindow.return_value=1;e.g.IsWindowEnabled.return_value=True
  e.before_save_signal='success'
  e.save_diagnostics=dict(before_regions=dict(center='unknown',native='success'),loading_observed=False,foreground_wait_count=0)
  e.last_save_regions=dict(center='success',native='success')
  e.first_save_signal='success';e.nodes=Mock(return_value=({'aid':PID},[],{}))
  self.assertTrue(e.observe_saved({}))
  self.assertEqual(e.save_diagnostics['verification_method'],'new_success_receipt')
 def test_early_read(self):
  from copy_native_v39 import ERP
  e=ERP.__new__(ERP);e.focused=Mock();e.park_pointer=Mock();e.field_binding=Mock()
  e.uia_value=Mock(return_value='A01 motor')
  with patch('copy_native_v39.time.sleep') as sleep:
   e.guarded_wait({},1.2,'A01 motor')
   self.assertEqual(sleep.call_count,1)
  e.field_binding.assert_called_once()
 def test_wrong_text_blocks_fallback(self):
  c=SendCheck(Mock(fixed_chat_id=CID));c.image_turn_token=TOKEN;c.expected_draft=prompt()
  def mismatch(root,url,text,diag,timeout):
   diag.update(state='text_mismatch')
   raise RuntimeError
  with patch('doubao_draft_bridge.verify_draft',side_effect=mismatch):
   self.assertIs(c.check_editor(3),False)
