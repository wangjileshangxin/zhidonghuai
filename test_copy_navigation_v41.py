"""Regression for real V0.40C report: source fallback blocked by wrong AI tab."""
import tempfile,unittest,json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from core import write_json,URLS
from test_amazon_copy_v39 import PID,URL,SOURCE,FakeERP,FakeBrowser,Clock
from amazon_copy_flow import run
from copy_native_v39 import Browser

class Tabs(Browser):
    def __init__(self,root,platform='ChatGPT',existing=None):
        self.root=Path(root);self.platform=platform;self.session={'hwnd':1,'pid':2,'process_created':3.0,'browser_exe':'sunbrowser.exe'}
        self.copy_tab_file=self.root/'data'/'copy_ai_tabs.json'
        self.pages=existing or {(1,):'https://www.doubao.com/chat/123'}
        self.current=next(iter(self.pages));self.copy_id=None;self.initial_id=self.current
        self.opens=0;self.nav=[];self.closed=[];self.fail_ready=False;self.fail_idle=False;self.fail_composer=False
        self.keyboard=self
    def guard(self):pass
    def address(self):return self.pages[self.current]
    def tabs(self):
        return [(rid,SimpleNamespace(element_info=SimpleNamespace(name='ChatGPT' if 'chatgpt.com' in url else '豆包' if 'doubao.com' in url else 'Amazon')),rid==self.current) for rid,url in self.pages.items()]
    def selected_id(self):return self.current
    def select_tab(self,rid):
        assert rid in self.pages;self.current=rid
    def new_tab(self):
        self.opens+=1;rid=(max(x[0] for x in self.pages)+1,)
        self.pages[rid]='chrome://newtab';self.current=rid;return rid
    def navigate_tab(self,rid,desired):
        assert self.current==rid;self.pages[rid]=desired;self.nav.append((rid,desired))
    def await_fresh_copy(self):
        assert self.current==self.copy_id and self.is_fresh(self.address())
        if self.fail_ready:raise RuntimeError('login or draft not ready')
    def idle(self):return not self.fail_idle
    def find_composer(self):
        if self.fail_composer:raise RuntimeError('draft not empty')
        return object()
    def send_keys(self,keys,**kw):
        assert keys=='^w';self.closed.append(self.current);del self.pages[self.current];self.current=next(iter(self.pages))

class BrowserNavigationTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name)
        write_json(self.root/'data'/'config.json',{'copy_ai':'ChatGPT','image_ai':'豆包'})
    def test_amazon_source_from_old_doubao_chat(self):
        b=Tabs(self.root);b.open_amazon(URL)
        self.assertEqual(b.address(),URL);self.assertEqual(b.opens,1)
        b.close_amazon(URL);self.assertEqual(b.address(),'https://www.doubao.com/chat/123');self.assertEqual(b.closed,[(2,)])
        self.assertIsNone(b.copy_id)
    def test_existing_amazon_never_closed(self):
        b=Tabs(self.root,existing={(1,):URL});b.open_amazon(URL);b.close_amazon(URL)
        self.assertEqual(b.opens,0);self.assertEqual(b.closed,[]);self.assertEqual(b.address(),URL)
    def test_existing_blank_chatgpt_found(self):
        b=Tabs(self.root,existing={(1,):'https://doubao.com/chat/123',(2,):'https://chatgpt.com/'})
        self.assertEqual(b.prepare_copy(),'reuse_existing_blank');self.assertEqual(b.copy_id,(2,));self.assertEqual(b.opens,0);self.assertEqual(b.nav,[])
    def test_wrong_current_platform_creates_one(self):
        b=Tabs(self.root)
        self.assertEqual(b.prepare_copy(),'created_dedicated');self.assertEqual(b.opens,1)
        self.assertEqual(b.pages[(1,)],'https://www.doubao.com/chat/123');self.assertTrue(b.is_fresh(b.address()))
        self.assertEqual(b.prepare_copy(),'reuse_owned_blank');self.assertEqual(b.opens,1)
    def test_same_platform_does_not_claim_image_tab(self):
        b=Tabs(self.root,platform='豆包',existing={(1,):'https://doubao.com/chat/'})
        self.assertEqual(b.prepare_copy(),'created_dedicated');self.assertEqual(b.copy_id,(2,));self.assertEqual(b.pages[(1,)],'https://doubao.com/chat/')
    def test_completed_tab_reused_without_opening_more(self):
        b=Tabs(self.root);b.prepare_copy();b.pages[b.copy_id]='https://chatgpt.com/c/aaaa-bbbb';b.record_copy_complete()
        b.select_tab((1,));self.assertEqual(b.prepare_copy(),'reuse_owned_completed')
        self.assertEqual(b.opens,1);self.assertEqual(b.address(),URLS['ChatGPT']);self.assertEqual(b.pages[(1,)],'https://www.doubao.com/chat/123')
    def test_unfinished_tab_not_reset_or_duplicated(self):
        b=Tabs(self.root);b.prepare_copy();b.pages[b.copy_id]='https://chatgpt.com/c/aaaa-bbbb'
        with self.assertRaises(Exception):b.prepare_copy()
        self.assertEqual(b.opens,1);self.assertEqual(b.address(),'https://chatgpt.com/c/aaaa-bbbb')
    def test_completed_tab_with_draft_not_reset(self):
        b=Tabs(self.root);b.prepare_copy();b.pages[b.copy_id]='https://chatgpt.com/c/aaaa-bbbb';b.record_copy_complete();b.fail_composer=True
        with self.assertRaises(Exception):b.prepare_copy()
        self.assertEqual(b.opens,1);self.assertEqual(b.address(),'https://chatgpt.com/c/aaaa-bbbb')
    def test_completed_tab_with_different_url_not_reset(self):
        b=Tabs(self.root);b.prepare_copy();b.pages[b.copy_id]='https://chatgpt.com/c/aaaa-bbbb';b.record_copy_complete();b.pages[b.copy_id]='https://chatgpt.com/c/cccc-dddd'
        with self.assertRaises(Exception):b.prepare_copy()
        self.assertEqual(b.opens,1);self.assertEqual(b.address(),'https://chatgpt.com/c/cccc-dddd')
    def test_login_loading_does_not_open_more(self):
        b=Tabs(self.root);b.fail_ready=True
        with self.assertRaises(Exception):b.prepare_copy()
        with self.assertRaises(Exception):b.prepare_copy()
        self.assertEqual(b.opens,1)
    def test_existing_blank_not_ready_does_not_open_more(self):
        b=Tabs(self.root,existing={(1,):'https://doubao.com/chat/123',(2,):'https://chatgpt.com/'})
        b.fail_ready=True
        with self.assertRaises(Exception):b.prepare_copy()
        self.assertEqual(b.opens,0)

class OrderedBrowser(FakeBrowser):
    def __init__(self):super().__init__();self.events=[];self.fail_prepare=False
    def open_amazon(self,url):self.events.append('source_open');super().open_amazon(url)
    def read_amazon(self,url):self.events.append('source_read');return SOURCE
    def close_amazon(self,url):self.events.append('source_close');super().close_amazon(url)
    def prepare_copy(self):
        self.events.append('prepare_ai')
        if self.fail_prepare:raise RuntimeError('ChatGPT not ready')
        return 'created_dedicated'
    def paste_prompt(self,p):self.events.append('paste');super().paste_prompt(p)
    def record_copy_complete(self):self.events.append('complete_copy')

class OrderTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name)
        (self.root/'prompts').mkdir();(self.root/'prompts'/'copy_prompt.txt').write_text('Preserve source.')
        write_json(self.root/'data'/'config.json',{'copy_ai':'ChatGPT','image_ai':'豆包'})
        self.erp=FakeERP();self.browser=OrderedBrowser();self.clock=Clock()
    def go(self):
        def public(_):raise ValueError('网页没有唯一 productTitle（可能需要登录或验证）')
        return run(self.root,erp_factory=lambda _:self.erp,browser_factory=lambda *_:self.browser,public_fetch=public,clock=self.clock.now,sleep=self.clock.sleep,timeout=10,test_only=True)
    def test_report_failure_now_source_first(self):
        r=self.go();self.assertEqual(r['status'],'copy_test_passed')
        self.assertEqual(self.browser.events,['source_open','source_read','source_close','prepare_ai','paste','complete_copy'])
        self.assertEqual(r['platform'],'ChatGPT');self.assertTrue(r['source_read_verified']);self.assertTrue(r['copy_tab_ready'])
        self.assertFalse(r['write_started']);self.assertFalse(r['submit_clicked']);self.assertEqual(self.erp.clicks,0)
    def test_source_saved_when_ai_not_ready(self):
        self.browser.fail_prepare=True;r=self.go()
        self.assertEqual(r['status'],'stopped_before_send');self.assertEqual(r['phase'],'prepare_ai')
        self.assertEqual(r['source'],SOURCE);self.assertTrue(r['source_read_verified']);self.assertEqual(r['platform'],'ChatGPT');self.assertEqual(self.browser.sent,0);self.assertEqual(self.erp.clicks,0)
    def test_failed_source_never_opens_ai(self):
        self.browser.read_amazon=lambda _:(_ for _ in ()).throw(ValueError('source blocked'))
        r=self.go();self.assertEqual(r['phase'],'load_amazon_in_browser');self.assertNotIn('prepare_ai',self.browser.events);self.assertEqual(self.browser.sent,0)

if __name__=='__main__':unittest.main()
