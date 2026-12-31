import unittest,tempfile
from pathlib import Path
from unittest.mock import Mock
import test_doubao_draft_v48 as draft
from doubao_draft_bridge import normalized, fingerprint
from copy_native_v39 import Browser
from test_batch_v56 import FakeOps,UID,PIDS,co
from batch_workflow import run_batch,isolated_skip
from core import write_json
identity='123456789 '+'a'*32
text='Generic Test Fixture W201 W211 2000-2021 2022 2023 2024 2025\n'+'\n'.join('- '+v for v in ('Product name: sample component','Product material: ABS','Product color: as the picture shows','Package includes：1 × sample component','The installation position is approximately 7cm','Surface cleaning','Product pasting','After the product','Regarding color','About size: 1-2cm','If you are unsure'))+'\n文案开始：'+identity+'\nShort Title:\nKeywords:\n文案结束：'+identity
text=text.replace('Surface cleaning','Surface cleaning'+'x'*(3621-len(normalized(text))))
clean=text.replace('\n- ','\n')
class Tests(unittest.TestCase):
 def setUp(self):
  self.t=draft.DraftTests();self.t.setUp();self.addCleanup(self.t.doCleanups)
 def match(self,value,expected=text):
  s=self.t.session(expected);self.t.job(s)
  return self.t.result(s,text=value)[1]['accepted']
 def test_22(self):
  self.assertEqual([len(normalized(x)) for x in (text,clean)],[3621,3599])
  self.assertTrue(self.match(clean))
  self.assertTrue(self.match(text.replace('\n- ','\n• ')))
 def test_wrong(self):
  for v in ['W211','1-2cm','2000-2021','123456789','ABS','a'*32]:
   self.assertFalse(self.match(clean.replace(v,'')))
 def test_repair(self):
  b=Browser.__new__(Browser);b.fixed_chat_id='123';b.check_copy=Mock();b.keyboard=Mock();b.clip=Mock()
  b.clip.set.side_effect=lambda v:setattr(b.clip,'value',v) or 1
  b.clip.get.side_effect=lambda:b.clip.value;b.clip.seq.return_value=1
  b.draft_diagnostics={}
  def verify(k,v):
   actual=clean.replace('ABS','AB') if k=='after_paste' else v
   from doubao_draft_bridge import CopyProbe
   p=CopyProbe();p.observed=actual;b.draft_diagnostics[k]=p
   if k=='after_paste':
    p.update(actual_sha256=fingerprint(normalized(actual)),expected_sha256=fingerprint(normalized(v)),state='text_mismatch')
    raise RuntimeError('diff')
  b.verify_doubao_draft=verify
  with self.assertRaisesRegex(RuntimeError,'清空'):b.verify_copy_paste('after_paste',text)
  self.assertEqual(b.clip.set.call_count,2)
 def test_batch(self):
  root=self.t.root;ops=FakeOps(root)
  def copy(pid,progress):
   uid='c'*32;progress(phase='copy',copy_run_id=uid)
   if pid!=PIDS[0]:return co(pid)
   write_json(root/'data'/'copy_history'/uid/'report.json',dict(stage='amazon_copy',status='stopped_before_send',phase='paste_ai',run_id=uid,product_id=pid,platform='豆包',send_intent=False,submit_intent=False,write_started=False,marketplace_publish=False,doubao_draft_diagnostics=dict(mismatch_cleared=True,repair_attempts=2,repair_empty=dict(verified=True,actual_normalized_chars=0))))
   raise RuntimeError('diff')
  ops.copy=copy
  r=run_batch(root,UID,2,ops=ops)
  self.assertEqual(r['completed_count'],1,r.get('error'))
  self.assertTrue(isolated_skip(root,r['products'][0]))
  self.assertEqual(r['products'][1]['status'],'completed')
