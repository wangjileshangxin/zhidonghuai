"""V0.44C: direct DOM bridge, ASIN scope, local-only transport and archive."""
import json,tempfile,unittest,threading
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from http.server import HTTPServer
from unittest.mock import Mock
from amazon_dom_bridge import Session,handler,BRIDGE_KEY,EXTENSION_ORIGIN
from amazon_content import check_content
from amazon_copy_flow import run
from core import write_json
from test_amazon_copy_v39 import FakeERP,FakeBrowser,URL,Clock

CLIENT='1'*32
OTHER='2'*32
DATA={'title':'Coupling Assembly 47800-3B520','bullets':['Feature A','Feature B','Feature C','Feature D','Feature E'],'description':'Reference Number:\n47800-3B520\nFitment:\nAWD Only'}
COUNTS={'title':1,'bullets':1,'description':1}
class BridgeTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
        self.diag={};self.s=Session(self.root,URL,self.diag)
    def job(self):
        code,j=self.s.route('/job',{'client_id':CLIENT,'protocol':2});self.assertEqual(code,200);self.assertEqual(j['url'],URL);return j['job_id']
    def result(self,**changes):
        job=self.job()
        body={'client_id':CLIENT,'job_id':job,'status':'ok','url':URL,'counts':COUNTS,'source':DATA,'tab_reused':True}
        body.update(changes);return self.s.route('/result',body)
    def test_exact_source_and_line_breaks(self):
        code,answer=self.result();self.assertEqual((code,answer),(200,{'accepted':True}))
        self.assertEqual(self.s.result['title'],DATA['title']);self.assertEqual(self.s.result['bullets'],DATA['bullets'])
        self.assertEqual(self.s.result['description'],DATA['description']);self.assertTrue(self.diag['bridge_connected'])
    def test_wrong_asin_rejected(self):
        code,_=self.result(url='https://amazon.com/dp/B000000000');self.assertEqual(code,400);self.assertIsNone(self.s.result)
    def test_wrong_host_rejected(self):
        code,_=self.result(url='https://example.com/dp/B0HRFQF5V3');self.assertEqual(code,400)
    def test_stale_job_rejected(self):
        code,_=self.result(job_id='0'*32);self.assertEqual(code,409);self.assertFalse(self.s.finished)
    def test_second_profile_cannot_claim_job(self):
        job=self.job();self.assertEqual(self.s.route('/job',{'client_id':OTHER,'protocol':2})[0],409)
        self.assertEqual(self.s.route('/job',{'client_id':CLIENT,'protocol':2})[1]['job_id'],job)
    def test_paired_profile_persists(self):
        self.result();other=Session(self.root,URL,{})
        self.assertEqual(other.route('/job',{'client_id':OTHER,'protocol':2})[0],409)
        self.assertEqual(other.route('/job',{'client_id':CLIENT,'protocol':2})[0],200)
    def test_duplicate_title_rejected(self):
        code,_=self.result(counts={**COUNTS,'title':2});self.assertEqual(code,400)
    def test_missing_sections_explicit(self):
        code,_=self.result(counts={'title':1,'bullets':0,'description':0},source={**DATA,'bullets':[],'description':''})
        self.assertEqual(code,200);self.assertEqual(self.s.result['missing_sections'],['bullets','description'])
    def test_missing_region_cannot_return_invented_text(self):
        code,_=self.result(counts={**COUNTS,'description':0});self.assertEqual(code,400)
    def test_extension_error_not_success(self):
        code,r=self.result(status='error',error='verification screen')
        self.assertEqual(code,200);self.assertFalse(r['accepted']);self.assertIsNone(self.s.result)
    def test_title_missing_rejected(self):
        code,_=self.result(source={**DATA,'title':''});self.assertEqual(code,400)
    def test_progress_keeps_only_expected_counts(self):
        job=self.job();self.s.route('/progress',{'job_id':job,'client_id':CLIENT,'status':'waiting_stable','counts':{**COUNTS,'other':123}})
        self.assertEqual(self.diag['dom_counts'],COUNTS)
    def test_real_loopback_rejects_foreign_origin_and_bad_key(self):
        server=HTTPServer(('127.0.0.1',0),BaseDummy)
        port=server.server_address[1];server.RequestHandlerClass=handler(self.s,port)
        worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        try:
            url=f'http://127.0.0.1:{port}/job'
            def request(origin,key):
                req=Request(url,data=json.dumps({'client_id':CLIENT,'protocol':2}).encode(),headers={'Content-Type':'application/json','Origin':origin,'X-ZYing-Bridge-Key':key})
                try:
                    with urlopen(req,timeout=4) as r:return r.status,json.loads(r.read())
                except HTTPError as e:return e.code,{}
            self.assertEqual(request('https://example.com',BRIDGE_KEY)[0],403)
            self.assertEqual(request(EXTENSION_ORIGIN,'bad')[0],403)
            code,j=request(EXTENSION_ORIGIN,BRIDGE_KEY);self.assertEqual(code,200);self.assertEqual(j['url'],URL)
        finally:server.shutdown();server.server_close();worker.join(timeout=2)

from http.server import BaseHTTPRequestHandler as BaseDummy
class FlowTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
        write_json(self.root/'data'/'config.json',{'copy_ai':'豆包','image_ai':'豆包'})
        self.erp=FakeERP();self.browser=Mock();self.public=Mock(side_effect=AssertionError('must not request legacy source'))
    def go(self,bridge,source_only=True):
        return run(self.root,'4'*32,erp_factory=lambda _:self.erp,browser_factory=lambda *_:self.browser,source_only=source_only,test_only=not source_only,bridge_fetch=bridge,public_fetch=self.public)
    def test_source_only_no_native_browser_or_ai_and_archived(self):
        def bridge(root,url,diag,progress):diag['bridge_phase']='dom_verified';progress(diag);return check_content(**DATA)
        r=self.go(bridge);self.assertEqual(r['status'],'amazon_source_saved')
        self.assertIn(DATA['description'],(self.root/r['source_file']).read_text());self.assertFalse(r['send_intent'])
        self.assertEqual(r['source_method'],'amazon_extension_dom');self.public.assert_not_called();self.assertEqual(self.browser.mock_calls,[])
    def test_bridge_failure_no_legacy_no_ai_no_save(self):
        bridge=Mock(side_effect=RuntimeError('extension not connected'));r=self.go(bridge)
        self.assertEqual(r['phase'],'load_amazon_dom');self.assertFalse(r['source_saved'])
        self.public.assert_not_called();self.assertEqual(self.browser.mock_calls,[])
    def test_ai_failure_keeps_source(self):
        (self.root/'prompts').mkdir();(self.root/'prompts'/'copy_prompt.txt').write_text('Keep the product facts.')
        def bridge(root,url,diag,progress):return check_content(**DATA)
        self.browser.prepare_copy.side_effect=RuntimeError('AI unavailable')
        r=self.go(bridge,source_only=False);self.assertTrue(r['source_saved']);self.assertEqual(r['phase'],'prepare_ai')
        self.assertTrue((self.root/r['source_file']).exists());self.assertFalse(r['send_intent'])
if __name__=='__main__':unittest.main()
