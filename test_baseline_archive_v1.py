"""Job-scoped baseline survives later products and rejects tampering."""
import json,unittest
from pathlib import Path
from original_slot_baseline import archive_baseline,read_baseline
from image_stage import StageError
import test_resume_return_v67 as fixtures

class BaselineArchiveTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.OriginalBaseline();self.f.setUp();self.addCleanup(self.f.doCleanups)
  self.c=self.f.ctx;self.job=self.f.root/'20261220-161004-07b460c6-988671d1335f';self.job.mkdir();self.c['job']=self.job
  self.prep={**self.f.prep,'job_folder':str(self.job)}
 def test_later_product_cannot_replace_old_baseline(self):
  digest=archive_baseline(self.c,self.prep)
  (self.f.data/'task03abc_result.json').write_text('{}',encoding='utf8')
  (self.f.data/'task03abc_epic.png').write_bytes(b'new product')
  actual,images=read_baseline(self.c,digest)
  self.assertEqual(actual,digest);self.assertEqual(len(images),3)
 def test_missing_or_changed_archived_photo_stops(self):
  digest=archive_baseline(self.c,self.prep);saved=self.f.data/'image_baselines'/self.job.name/'task03abc_epic.png'
  saved.write_bytes(b'bad')
  with self.assertRaises(StageError):read_baseline(self.c,digest)
 def test_wrong_product_or_wrong_job_stops(self):
  archive_baseline(self.c,self.prep);old=self.c['product_id'];self.c['product_id']='123456789'
  with self.assertRaises(StageError):read_baseline(self.c)
  self.c['product_id']=old;p=self.f.data/'image_baselines'/self.job.name/'task04a_result.json'
  data=json.loads(p.read_text(encoding='utf8'));data['job_folder']='other';p.write_text(json.dumps(data),encoding='utf8')
  with self.assertRaises(StageError):read_baseline(self.c)
 def test_never_overwrites_existing_baseline(self):
  archive_baseline(self.c,self.prep)
  from PIL import Image
  Image.new('RGB',(678,110),'white').save(self.f.data/'task03abc_epic.png')
  with self.assertRaises(StageError):archive_baseline(self.c,self.prep)
if __name__=='__main__':unittest.main()
