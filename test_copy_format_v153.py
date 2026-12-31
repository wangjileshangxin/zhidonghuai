import unittest,json
import test_doubao_draft_v48 as draft
from doubao_draft_bridge import format_source,CopyProbe,DraftSession
class FormatTests(unittest.TestCase):
 def test_source(self):
  self.assertEqual(format_source('标题：\n🚗 **Model** SN74HC390N (A-2)\n\n五点描述：\n- ABS 1-2cm\n- 12V\n产品描述：\n-20 °C'), '标题：Model SN74HC390N (A-2)\n五点描述：ABS 1-2cm\n- 12V\n产品描述：-20 °C')
 def test_two(self):
  t=draft.DraftTests();t.setUp();self.addCleanup(t.doCleanups)
  footer='文案开始：123456789 '+'b'*32+' 文案结束：123456789 '+'b'*32
  raw='x'*1523+' *Model* A-12 24V '+footer
  raw=raw.ljust(2450,'z')
  for value,ok in [(raw.replace('*',''),True),(raw.replace('12',''),False),(raw.replace('24',''),False)]:
   diag=CopyProbe();s=DraftSession(t.root,draft.URL,raw,diag);t.job(s)
   self.assertEqual(t.result(s,text=value)[1]['accepted'],ok)
   self.assertNotIn('Model',json.dumps(diag))
