import unittest,tempfile,json
from pathlib import Path
from workflow_integrated import run,initialize_files,check_result,STAGES
from core import write_json

class IntegratedTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);(self.root/'default_prompts').mkdir()
        for n in ('image_prompt.txt','copy_prompt.txt'):(self.root/'default_prompts'/n).write_text('sample',encoding='utf8')
        initialize_files(self.root);self.data=self.root/'data';self.calls=[]
        self.reports={
            'archive':{'stage':'03E.6','status':'complete','phase':'done','product_id':'983515690','count':3,'folder':'archive'},
            'prepare':{'stage':'04A.2','status':'ready_for_ai','product_id':'983515690','count':3,'platform':'豆包','source_folder':'archive','job_folder':'job','remote_submitted':False},
            'browser':{'stage':'04B.8.6','status':'visual_ready_unverified','phase':'done','worker_exit_code':0,'finished_at':'now','product_id':'983515690','count':3,'platform':'豆包','foreground_verified':True,'remote_submitted':False,'action_authorized':False,'visual_ready':True,'composer_detected':False,'login_verified':False}}
    def tearDown(self):self.temp.cleanup()
    def runner(self,root,script,log):
        key,_,_,report=next(s for s in STAGES if s[2]==script);self.calls.append(key);write_json(self.data/report,self.reports[key]);return 0
    def existing(self,*keys):
        for key,_,_,report in STAGES:
            if key in keys:write_json(self.data/report,self.reports[key])
    def test_fresh(self):
        r=run(self.root,'fresh',runner=self.runner);self.assertEqual(self.calls,['archive','prepare','browser']);self.assertEqual(r['status'],'local_workflow_complete');self.assertFalse(r['action_authorized']);self.assertFalse(r['login_verified']);self.assertTrue(r['visual_ready'])
    def test_reuse(self):
        self.existing('archive');r=run(self.root,'reuse',runner=self.runner);self.assertEqual(r['status'],'local_workflow_complete');self.assertEqual(self.calls,['prepare','browser']);self.assertEqual(r['steps']['archive']['status'],'reused')
    def test_browser_only(self):
        self.existing('archive','prepare');r=run(self.root,'browser',runner=self.runner);self.assertEqual(r['status'],'local_workflow_complete');self.assertEqual(self.calls,['browser'])
    def test_prepare_only(self):
        self.existing('archive');r=run(self.root,'prepare',runner=self.runner);self.assertEqual(self.calls,['prepare']);self.assertEqual(r['status'],'prepared_only');self.assertFalse(r['remote_submitted']);self.assertNotIn('browser',r['steps'])
    def test_no_stale_report(self):
        self.existing('archive');r=run(self.root,'fresh',runner=lambda *a:0);self.assertEqual(r['status'],'stopped');self.assertIn('新的报告',r['error'])
    def test_mismatch_stops(self):
        self.reports['prepare']['product_id']='123456789';r=run(self.root,'fresh',runner=self.runner);self.assertEqual(r['status'],'stopped');self.assertEqual(self.calls,['archive','prepare'])
    def test_browser_not_ready(self):
        self.reports['browser']['status']='page_not_verified';r=run(self.root,'fresh',runner=self.runner);self.assertEqual(r['status'],'stopped')
    def test_nonzero_stops(self):
        def fail(*args):self.runner(*args);return 2
        r=run(self.root,'fresh',runner=fail);self.assertEqual(r['status'],'stopped');self.assertEqual(self.calls,['archive'])
    def test_preserve_custom(self):
        p=self.root/'prompts'/'image_prompt.txt';p.write_text('my rules');cfg=self.data/'task04_browser_settings.json';cfg.write_text('{"browser":"chrome","exe":""}');initialize_files(self.root);self.assertEqual(p.read_text(),'my rules');self.assertEqual(json.loads(cfg.read_text())['browser'],'chrome')
    def test_invalid_reuse(self):
        r=run(self.root,'reuse',runner=self.runner);self.assertEqual(r['status'],'stopped');self.assertEqual(self.calls,[])
    def test_platform_mismatch(self):
        self.reports['browser']['platform']='ChatGPT';r=run(self.root,'fresh',runner=self.runner);self.assertEqual(r['status'],'stopped')
    def test_history(self):
        r=run(self.root,'fresh',runner=self.runner);p=Path(r['run_folder']);self.assertTrue((p/'result.json').is_file());self.assertTrue((p/'task04b86_result.json').is_file())
    def test_no_ai_action(self):
        self.reports['browser']['action_authorized']=True;r=run(self.root,'fresh',runner=self.runner);self.assertEqual(r['status'],'stopped')
if __name__=='__main__':unittest.main()
