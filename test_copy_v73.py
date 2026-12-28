import unittest,json,tempfile,zipfile
from pathlib import Path
from unittest.mock import Mock,patch
from copy_contract_v39 import extract_reply,require_v2,field_values,prompt_for,reply_markers
from copy_native_v39 import ERP
from amazon_copy_flow import commit
from test_amazon_copy_v39 import FakeERP,PID,URL,SOURCE,TOKEN,reply,text_reply

class NewRules(unittest.TestCase):
 def test_keywords_and_title_mapping(self):
  result=extract_reply(text_reply(),PID,TOKEN,allow_json=False);require_v2(result)
  fields=field_values(result)
  self.assertEqual(fields['txtTitle'],result['short_title']);self.assertEqual(fields['txtBrief'],result['long_title'])
  self.assertEqual(fields['txtKeys'],'TF229C thermal cutoff\nG4A01229C fuse')
  prompt,_=prompt_for(PID,URL,SOURCE,'rules',TOKEN)
  self.assertIn('Keywords:',prompt);self.assertIn('产品标题的字符数必须严格少于短标题',prompt)
 def test_missing_keywords_rejected_by_v2(self):
  raw=text_reply().replace('\n\nKeywords:\nTF229C thermal cutoff\nG4A01229C fuse','')
  r=extract_reply(raw,PID,TOKEN,allow_json=False)
  with self.assertRaises(ValueError):require_v2(r)
 def test_extra_and_duplicate_keywords(self):
  def parse(keys):
   raw=text_reply().replace('TF229C thermal cutoff\nG4A01229C fuse',keys)
   return extract_reply(raw,PID,TOKEN,allow_json=False)['keywords']
  self.assertEqual(parse('x\nx\ny'),'x\ny')
  self.assertEqual(parse('a\nb\nc\nd\ne\nf'),'a\nb\nc\nd\ne')
  self.assertEqual(parse('Part 123\nPART 123\nFuse'),'Part 123\nFuse')
  with self.assertRaises(ValueError):parse('x\n中文')
 def test_bad_title_rejected(self):
  r=extract_reply(text_reply(),PID,TOKEN,allow_json=False);r['long_title']=r['short_title']
  with self.assertRaises(ValueError):require_v2(r)

class Reflow(unittest.TestCase):
 def node(self,rect=(1,2,200,40),hwnd=10):return {'aid':'txtBullet','type':'ZYing.UI.ETextAreaMulti','hwnd':hwnd,'visible':True,'enabled':True,'sale_child':True,'rect':list(rect)}
 def make(self,sequence):
  e=ERP.__new__(ERP);e.specific=Mock(side_effect=[(n,{}) for n in sequence]);e.focused=Mock(return_value=10);e.field_event=Mock();return e
 def test_stable_same_control_can_resize(self):
  a=self.node();b=self.node((1,2,200,80));e=self.make([b,b])
  with patch('copy_native_v39.time.sleep'):
   self.assertEqual(e.field_binding(a),10)
  self.assertEqual(a['rect'],b['rect'])
 def test_other_control_forbidden(self):
  a=self.node();b=self.node(hwnd=99);e=self.make([b])
  with self.assertRaises(ValueError):e.field_binding(a)
 def test_unstable_resize_forbidden(self):
  a=self.node();b=self.node((1,2,200,80));c=self.node((1,2,200,100));e=self.make([b,c])
  with patch('copy_native_v39.time.sleep'):
   with self.assertRaises(ValueError):e.field_binding(a)

class OldCopyMigration(unittest.TestCase):
 def test_old_five_field_checkpoint_migrates_without_sending(self):
  result=reply();result.pop('product_id');result.pop('task_token')
  old={'txtTitle':result['long_title'],'txtBrief':result['short_title'],'txtKeys':'TF229C Thermal Cutoff G4A01229C','txtBullet':'\n'.join(result['bullet_points']),'txtIntro':result['product_description']}
  erp=FakeERP();erp.values.update({k:old[k] for k in ('txtTitle','txtBrief','txtKeys')})
  r={'write_started':True,'submit_intent':False,'before_fields':{k:'' for k in old},'expected_fields':old,'written_fields':['txtTitle','txtBrief','txtKeys']}
  def update(**kw):r.update(kw)
  commit(erp,PID,URL,result,r,update)
  self.assertTrue(r['title_mapping_migrated']);self.assertEqual(erp.values,field_values(result));self.assertEqual(erp.clicks,1)
 def test_unexpected_partial_content_is_not_overwritten(self):
  result=reply();result.pop('product_id');result.pop('task_token')
  old={'txtTitle':result['long_title'],'txtBrief':result['short_title'],'txtKeys':'TF229C Thermal Cutoff G4A01229C','txtBullet':'\n'.join(result['bullet_points']),'txtIntro':result['product_description']}
  erp=FakeERP();erp.values['txtBullet']='partially pasted unknown text'
  r={'write_started':True,'submit_intent':False,'before_fields':{k:'' for k in old},'expected_fields':old}
  with self.assertRaises(RuntimeError):commit(erp,PID,URL,result,r,lambda **kw:r.update(kw))
  self.assertEqual(erp.clicks,0);self.assertEqual(erp.writes,[])
if __name__=='__main__':unittest.main()
