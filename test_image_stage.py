import base64, io, json, tempfile, unittest
from pathlib import Path
from PIL import Image
from task04a import digest, write, read
from image_stage import (load_job, summary, import_result, run_ark, marker_path, single_prompt, StageError, JobLock, DEFAULT_MODEL, decode_image, get_record)

def pic(color,fmt='PNG'):
    b=io.BytesIO();Image.new('RGB',(32,32),color).save(b,fmt);return b.getvalue()
class ImageStageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.data=self.root/'data';self.data.mkdir();self.base=self.root/'output';self.pid='983515690';self.source=self.base/self.pid/'originals'/'20261215-094652-d0571852';self.source.mkdir(parents=True);self.job=self.base/self.pid/'image_jobs'/(self.source.name+'-aaf30d045872');self.job.mkdir(parents=True);inp=self.job/'input';inp.mkdir();items=[]
        for i,c in enumerate(['red','green','blue'],1):
            p=inp/f'{i:02d}.png';p.write_bytes(pic(c));items.append({'index':i,'filename':p.name,'format':'PNG','width':32,'height':32,'bytes':p.stat().st_size,'sha256':digest(p)})
        write(inp/'manifest.json',{'product_id':self.pid,'count':3,'files':items});prompt=self.job/'prompt.txt';prompt.write_bytes('原规则\n共3张'.encode());write(self.job/'job.json',{'job_id':self.job.name,'product_id':self.pid,'count':3,'platform':'豆包','status':'ready_for_ai','remote_submitted':False,'source_folder':str(self.source),'files':items,'prompt_sha256':digest(prompt)})
        self.report={'stage':'04A.2','status':'ready_for_ai','product_id':self.pid,'count':3,'platform':'豆包','source_folder':str(self.source),'job_folder':str(self.job),'input_folder':str(inp),'prompt_file':str(prompt),'files':items,'remote_submitted':False};write(self.data/'task04a_result.json',self.report);write(self.data/'config.json',{'output':str(self.base)});write(self.data/'task03e6_run.json',{'status':'complete','phase':'done','product_id':self.pid,'count':3,'folder':str(self.source)})
        self.ctx=load_job(self.root);self.download=self.root/'download.png';self.download.write_bytes(pic('white'));self.calls=[]
    def tearDown(self):self.tmp.cleanup()
    def call(self,payload,key):
        self.calls.append(payload);return {'data':[{'b64_json':base64.b64encode(pic('white')).decode()}]}
    def test_load(self):self.assertEqual(self.ctx['count'],3);self.assertEqual(summary(self.ctx)['collected_count'],0)
    def test_source_mismatch(self):
        self.report['product_id']='111111111';write(self.data/'task04a_result.json',self.report)
        with self.assertRaises(StageError):load_job(self.root)
    def test_prompt_tamper(self):
        (self.job/'prompt.txt').write_text('altered')
        with self.assertRaises(StageError):load_job(self.root)
    def test_original_tamper(self):
        (self.job/'input'/'01.png').write_bytes(pic('black'))
        with self.assertRaises(ValueError):load_job(self.root)
    def test_platform_changed(self):
        write(self.data/'task04_ai_settings.json',{'mode':'chatgpt','primary':'ChatGPT'})
        with self.assertRaises(StageError):load_job(self.root)
    def test_manual_import(self):
        r=import_result(self.ctx,1,self.download);self.assertEqual(r['origin'],'manual_web_import');self.assertFalse(r['quality_verified']);self.assertEqual(summary(self.ctx)['collected_count'],1);self.assertEqual(get_record(self.ctx,1),r)
    def test_no_overwrite(self):
        import_result(self.ctx,1,self.download);self.download.write_bytes(pic('yellow'))
        with self.assertRaises(StageError):import_result(self.ctx,1,self.download)
    def test_duplicate(self):
        import_result(self.ctx,1,self.download)
        with self.assertRaises(StageError):import_result(self.ctx,2,self.download)
    def test_reject_original(self):
        with self.assertRaises(StageError):import_result(self.ctx,1,self.job/'input'/'01.png')
    def test_invalid_image(self):
        self.download.write_text('not an image')
        with self.assertRaises(StageError):import_result(self.ctx,1,self.download)
    def test_all_collected(self):
        for i,c in enumerate(['white','black','yellow'],1):self.download.write_bytes(pic(c));import_result(self.ctx,i,self.download)
        r=summary(self.ctx);self.assertEqual(r['status'],'results_collected_review_required');self.assertFalse(r['erp_modified'])
    def test_api_single(self):
        r=run_ark(self.ctx,1,DEFAULT_MODEL,'secret-test-key',self.call);self.assertEqual(r['origin'],'ark_official_api');self.assertEqual(len(self.calls),1);p=self.calls[0];self.assertEqual(p['sequential_image_generation'],'disabled');self.assertEqual(p['response_format'],'b64_json');self.assertIn('单张测试优先',p['prompt']);self.assertEqual(base64.b64decode(p['image'].split(',',1)[1]),(self.job/'input'/'01.png').read_bytes());self.assertNotIn('secret-test-key',(self.data/'image_stage_result.json').read_text());self.assertEqual(read(marker_path(self.ctx,1))['status'],'result_saved')
    def test_api_no_duplicate(self):
        run_ark(self.ctx,1,DEFAULT_MODEL,'secret-test-key',self.call)
        with self.assertRaises(StageError):run_ark(self.ctx,1,DEFAULT_MODEL,'secret-test-key',self.call)
        self.assertEqual(len(self.calls),1)
    def test_api_unknown_not_retry(self):
        def fail(p,k):self.calls.append(p);raise TimeoutError('secret-test-key')
        with self.assertRaises(StageError):run_ark(self.ctx,1,DEFAULT_MODEL,'secret-test-key',fail)
        self.assertEqual(read(marker_path(self.ctx,1))['status'],'request_outcome_unverified');self.assertNotIn('secret-test-key',marker_path(self.ctx,1).read_text())
        with self.assertRaises(StageError):run_ark(self.ctx,1,DEFAULT_MODEL,'secret-test-key',self.call)
        self.assertEqual(len(self.calls),1)
    def test_api_bad_result(self):
        with self.assertRaises(StageError):run_ark(self.ctx,1,DEFAULT_MODEL,'secret-test-key',lambda p,k:{'data':[{},{}]})
        self.assertEqual(summary(self.ctx)['collected_count'],0)
    def test_api_wrong_platform(self):
        self.ctx['platform']='ChatGPT'
        with self.assertRaises(StageError):run_ark(self.ctx,1,DEFAULT_MODEL,'secret-test-key',self.call)
        self.assertEqual(self.calls,[])
    def test_api_missing_key(self):
        with self.assertRaises(StageError):run_ark(self.ctx,1,DEFAULT_MODEL,'',self.call)
        self.assertEqual(self.calls,[])
    def test_exclusive_lock(self):
        with JobLock(self.ctx):
            with self.assertRaises(StageError):import_result(self.ctx,1,self.download)
    def test_result_tamper(self):
        r=import_result(self.ctx,1,self.download);(self.job/'review_results'/'01'/r['filename']).write_bytes(pic('yellow'))
        with self.assertRaises(StageError):summary(self.ctx)
    def test_single_prompt(self):self.assertIn('上文有关整批数量的要求本次不适用',single_prompt(self.ctx,2));self.assertIn('第2张',single_prompt(self.ctx,2))
if __name__=='__main__':unittest.main()
