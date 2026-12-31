import unittest
import test_doubao_draft_v48 as draft
from doubao_draft_bridge import CopyProbe,DraftSession,minor_copy_difference
class Minor(unittest.TestCase):
 def setUp(self):
  t=draft.DraftTests();t.setUp();self.addCleanup(t.doCleanups);self.t=t
  k='123456789 '+'a'*32
  prefix='Part 16951-459-920 TRX70 28MM 3*4 Package Include: '
  body=prefix.rjust(1520,'q')+'1*Fuel Petcock Switch 1* gasket'
  self.a=body+'z'*(2447-len(body)-len(' 文案开始：'+k+' Short Title: 文案结束：'+k))+' 文案开始：'+k+' Short Title: 文案结束：'+k
  self.b=self.a.replace('1*','1')
 def test_send(self):
  self.assertEqual((len(self.a),len(self.b),self.a.index('*Fuel')),(2447,2445,1521))
  for v in [self.b,self.b.replace('1Fuel','1 Fuel'),self.a.replace('1*','1\\*')]:
   for phase in ['paste','send']:
    d=CopyProbe();s=DraftSession(self.t.root,draft.URL,self.a,d);self.t.job(s)
    self.assertTrue(self.t.result(s,text=v)[1]['accepted'],phase)
 def test_changes(self):
  for v in ['TRX70','28MM','16951-459-920','1Fuel','123456789','3*4','gasket','a'*32]:
   self.assertFalse(minor_copy_difference(self.a,self.b.replace(v,v[:-1])))
  self.assertFalse(minor_copy_difference(self.a,self.b.replace('3*4','34')))
