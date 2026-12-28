import json,tempfile,unittest
from pathlib import Path
from amazon_content import canonical,parse_html,check_content
from copy_contract_v39 import prompt_for,extract_reply,field_values,validated,reply_markers,result_text
from amazon_copy_flow import run,resume,REPORT
from core import write_json

PID='985835864';URL='https://amazon.com/dp/B0HRFQF5V3';TOKEN='a'*32
SOURCE={'title':'TF229C Thermal Cutoff G4A01229C','bullets':['Thermal cutoff for listed applications','Model G4A01229C'],'description':'Thermal cutoff component.'}
def reply(token=TOKEN,pid=PID):
    return {'product_id':pid,'task_token':token,'short_title':'TF229C Thermal Cutoff','long_title':'TF229C Thermal Cutoff G4A01229C','bullet_points':['Model: TF229C','Fit: Listed equipment','Type: Thermal cutoff','Part: G4A01229C','Material: See original product'],'product_description':'Thermal cutoff model TF229C.'}
def text_reply(token=TOKEN,pid=PID):
    start,end=reply_markers(pid,token)
    return start+'\n'+result_text(reply(token,pid))+'\n\nKeywords:\nTF229C thermal cutoff\nG4A01229C fuse\n'+end
class ContentTests(unittest.TestCase):
    def test_url_tracking(self):self.assertEqual(canonical('https://www.amazon.com/TF229C-Thermal-Cutoff/dp/B0HRFQF5V3/ref=x?tracking=abc'),URL)
    def test_gp_product(self):self.assertEqual(canonical('https://amazon.com/gp/product/b0hrfqf5v3'),URL)
    def test_evil_url(self):
        for s in ['https://amazon.com.evil.com/dp/B0HRFQF5V3','https://amazon.com@evil.com/dp/B0HRFQF5V3','http://amazon.com/dp/B0HRFQF5V3','https://amazon.com/s?k=TF229C','https://amazon.com/dp/B0HRFQF5V3 https://amazon.com/dp/B0HRFQF5V3']:
            with self.assertRaises(ValueError):canonical(s)
    def test_html_sections(self):
        r=parse_html('<html><span id="productTitle">TF229C Thermal Cutoff</span><div id="feature-bullets"><ul><li><span>Model G4A01229C</span></li><li>For listed equipment</li></ul></div><div id="productDescription"><p>Thermal cutoff</p></div><div id="reviews">bad review data</div></html>')
        self.assertEqual(r['title'],'TF229C Thermal Cutoff');self.assertEqual(len(r['bullets']),2);self.assertEqual(r['description'],'Thermal cutoff');self.assertNotIn('review',str(r))
    def test_missing(self):
        r=parse_html('<span id="productTitle">TF229C Thermal Cutoff</span>');self.assertEqual(r['missing_sections'],['bullets','description'])
    def test_wrong_page(self):
        with self.assertRaises(ValueError):parse_html('<title>Robot Check</title><p>captcha</p>')
    def test_duplicate_title(self):
        with self.assertRaises(ValueError):parse_html('<span id="productTitle">first one</span><span id="productTitle">second one</span>')
    def test_prompt_no_echo(self):
        p,t=prompt_for(PID,URL,SOURCE,'Use known parameters.',TOKEN)
        self.assertIn(SOURCE['title'],p);self.assertIn(TOKEN,p)
        with self.assertRaises(ValueError):extract_reply(p,PID,TOKEN)
    def test_extract_from_page(self):
        p,t=prompt_for(PID,URL,SOURCE,'rules',TOKEN)
        r=extract_reply(p+'\nHere is the result:\n'+json.dumps(reply())+'\nCopy',PID,TOKEN)
        self.assertEqual(r['short_title'],reply()['short_title'])
    def test_wrong_product(self):
        with self.assertRaises(ValueError):extract_reply(json.dumps(reply(pid='984417764')),PID,TOKEN)
    def test_wrong_token(self):
        with self.assertRaises(ValueError):extract_reply(json.dumps(reply(token='bad')),PID,TOKEN)
    def test_multiple_results(self):
        a=reply();b=reply();b['short_title']='Another title'
        with self.assertRaises(ValueError):extract_reply(json.dumps(a)+'\n'+json.dumps(b),PID,TOKEN)
    def test_bullet_limit(self):
        d=reply();d['bullet_points'][0]='Model: '+'X'*500
        with self.assertRaises(ValueError):validated(json.dumps(d),PID,TOKEN)
    def test_html_block(self):
        d=reply();d['product_description']='<p>Product info</p>'
        with self.assertRaises(ValueError):validated(json.dumps(d),PID,TOKEN)
    def test_mapping(self):
        d=reply();v=field_values(d);self.assertEqual(v['txtTitle'],d['short_title']);self.assertEqual(v['txtBrief'],d['long_title']);self.assertEqual(v['txtBullet'].splitlines(),d['bullet_points']);self.assertTrue(v['txtKeys'])
class Clock:
    def __init__(self):self.t=0
    def now(self):return self.t
    def sleep(self,n):self.t+=n
class FakeERP:
    def __init__(self):
        self.product_id=PID;self.values={k:'' for k in field_values(reply())};self.clicks=0;self.writes=[];self.url=URL;self.saved=True;self.fail=None
    def source(self):return self.url
    def activate(self):pass
    def inspect_all(self):return self.values.copy()
    def apply_one(self,k,v,old):
        if self.fail==k:raise RuntimeError('field failed')
        assert self.values[k]==old;self.values[k]=v;self.writes.append(k)
    def submit_button(self):return {'aid':'btnBottom'}
    def submit(self,n):self.clicks+=1
    def observe_saved(self,expected):return self.saved
class FakeBrowser:
    def __init__(self):self.sent=0;self.pasted='';self.broken=False;self.temp=0;self.closed=0;self.before_send=False
    def open_amazon(self,url):self.temp+=1
    def read_amazon(self,url):return SOURCE
    def close_amazon(self,url):self.closed+=1
    def paste_prompt(self,p):self.pasted=p
    def send(self):
        self.sent+=1
        if self.before_send:raise RuntimeError('send unknown')
    def response_text(self):
        import re
        token=re.search(r'文案开始：\d{9} ([a-f0-9]{32})',self.pasted).group(1)
        return text_reply(token,'984417764' if self.broken else PID)
    def idle(self):return True
class WorkflowTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name);(self.root/'prompts').mkdir();(self.root/'prompts'/'copy_prompt.txt').write_text('Use only original product facts')
        write_json(self.root/'data'/'config.json',{'copy_ai':'豆包'})
        self.erp=FakeERP();self.browser=FakeBrowser();self.clock=Clock()
    def go(self,fetch=lambda url:SOURCE):
        return run(self.root,erp_factory=lambda root:self.erp,browser_factory=lambda root,platform:self.browser,public_fetch=fetch,clock=self.clock.now,sleep=self.clock.sleep,timeout=10)
    def test_success(self):
        r=self.go();self.assertEqual(r['status'],'submission_ui_completed');self.assertEqual(self.erp.clicks,1);self.assertEqual(len(self.erp.writes),5);self.assertEqual(self.browser.sent,1);self.assertEqual(self.browser.temp,0)
    def test_browser_fallback(self):
        def fail(url):raise RuntimeError('public failed')
        r=self.go(fail);self.assertEqual(r['source_method'],'amazon_browser_accessibility');self.assertEqual(self.browser.temp,1);self.assertEqual(self.browser.closed,1)
    def test_wrong_reply(self):
        self.browser.broken=True;r=self.go();self.assertEqual(r['status'],'ai_outcome_unverified');self.assertEqual(self.erp.clicks,0);self.assertFalse(self.erp.writes)
    def test_partial_write_no_submit(self):
        self.erp.fail='txtBullet';r=self.go();self.assertEqual(r['status'],'erp_write_incomplete');self.assertEqual(self.erp.clicks,0);self.assertEqual(r['written_fields'],['txtTitle','txtBrief','txtKeys'])
    def test_click_not_receipt(self):
        self.erp.saved=False;r=self.go();self.assertEqual(r['status'],'submit_dispatched_unverified');self.assertEqual(self.erp.clicks,1)
        r2=self.go();self.assertEqual(r2['status'],'blocked_previous_task');self.assertEqual(self.erp.clicks,1);self.assertEqual(self.browser.sent,1)
    def test_wrong_source(self):
        self.erp.url='https://example.com/dp/B0HRFQF5V3';r=self.go();self.assertEqual(r['status'],'stopped_before_send');self.assertEqual(self.browser.sent,0)
    def test_send_uncertain_no_retry(self):
        self.browser.before_send=True;r=self.go();self.assertEqual(r['status'],'ai_outcome_unverified');self.assertEqual(self.erp.clicks,0);self.assertEqual(self.go()['status'],'blocked_previous_task')
    def test_resume(self):
        self.browser.broken=True;r=self.go();raw=text_reply(r['task_token']);r2=resume(self.root,run_id='test',reply_text=raw,erp_factory=lambda root:self.erp);self.assertEqual(r2['status'],'submission_ui_completed');self.assertEqual(self.erp.clicks,1);self.assertEqual(self.browser.sent,1)
if __name__=='__main__':unittest.main()
