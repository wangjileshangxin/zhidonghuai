"""Real V0.41C failure replay + independent original source archive regression."""
import tempfile,unittest,json
from pathlib import Path
from unittest.mock import Mock,patch
from test_copy_navigation_v41 import Tabs,OrderedBrowser
from test_amazon_copy_v39 import PID,URL,SOURCE,FakeERP,Clock
from copy_browser_address import normalized_address,unique_address,is_address_control
from copy_native_v39 import Browser
from amazon_copy_flow import run
from amazon_source_archive import archive_source
from core import write_json

class AddressTests(unittest.TestCase):
    def test_invisible_marks_and_https(self):
        self.assertEqual(normalized_address('\u200eamazon.com/dp/B0HRFQF5V3\u200e'),URL)
    def test_view_source(self):
        self.assertEqual(normalized_address('view-source:'+URL),'view-source:'+URL)
    def test_invalid_addresses(self):
        for s in ('some search terms','https://user:pass@amazon.com/dp/B0HRFQF5V3','javascript:alert(1)','https://amazon.com:123/test',''):
            self.assertIsNone(normalized_address(s))
    def test_duplicate_reads_agree(self):
        self.assertEqual(unique_address([URL,'amazon.com/dp/B0HRFQF5V3',None]),URL)
    def test_disagreement_not_guessed(self):
        with self.assertRaises(ValueError):unique_address([URL,'https://example.com/'])
    def test_semantics(self):
        self.assertTrue(is_address_control('地址栏'));self.assertTrue(is_address_control('','omnibox'))
        self.assertFalse(is_address_control('Search Amazon','search-box','Document'))
    def test_old_tab_address_failure_does_not_block_source(self):
        with tempfile.TemporaryDirectory() as d:
            b=Tabs(d);original=b.current
            def address():
                if b.current==original:raise ValueError('浏览器地址栏未唯一识别')
                return b.pages[b.current]
            b.address=address;b.open_amazon(URL)
            self.assertEqual(b.pages[original],'https://www.doubao.com/chat/123')
            self.assertEqual(b.address(),URL);self.assertTrue(b.source_diagnostics['source_tab_created'])
    def test_source_uses_verified_copy_if_passive_unreadable(self):
        with tempfile.TemporaryDirectory() as d:
            b=Tabs(d);b.address=Mock(side_effect=ValueError('浏览器地址栏未唯一识别'));b.copy_omnibox=Mock(return_value=URL)
            self.assertEqual(b.source_address(b.selected_id()),URL)
            self.assertEqual(b.source_diagnostics['source_address_method'],'verified_omnibox_copy');b.copy_omnibox.assert_called_once()
    def test_source_wrong_tab_never_focuses(self):
        with tempfile.TemporaryDirectory() as d:
            b=Tabs(d);b.copy_omnibox=Mock()
            with self.assertRaises(ValueError):b.source_address((999,))
            b.copy_omnibox.assert_not_called()
    def test_navigation_does_not_enter_wrong_url(self):
        b=Browser.__new__(Browser);b.keyboard=Mock();b.clip=Mock();b.clip.set.return_value=1;b.clip.seq.return_value=1;b.clip.get.return_value=URL
        b.clip.capture.return_value='https://amazon.com/dp/B000000000'
        uia=Mock();uia.CompareElements.return_value=True;b.focus_omnibox=Mock(return_value=(uia,'element'));b.focused_address=Mock(return_value=(uia,'element'))
        with self.assertRaises(ValueError):b.navigate_tab((1,),URL)
        self.assertNotIn(('{ENTER}',),[c.args for c in b.keyboard.send_keys.call_args_list])
    def test_navigation_exact_url_enters_once(self):
        b=Browser.__new__(Browser);b.keyboard=Mock();b.clip=Mock();b.clip.set.return_value=1;b.clip.seq.return_value=1;b.clip.get.return_value=URL;b.clip.capture.return_value=URL
        uia=Mock();uia.CompareElements.return_value=True;b.focus_omnibox=Mock(return_value=(uia,'element'));b.focused_address=Mock(return_value=(uia,'element'))
        b.navigate_tab((1,),URL)
        self.assertEqual([c.args for c in b.keyboard.send_keys.call_args_list],[('^v',),('{ENTER}',)])

class ArchiveTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name)
        (self.root/'prompts').mkdir();(self.root/'prompts'/'copy_prompt.txt').write_text('Preserve source.')
        write_json(self.root/'data'/'config.json',{'copy_ai':'豆包','image_ai':'豆包'})
        self.erp=FakeERP();self.browser=OrderedBrowser();self.clock=Clock()
    def go(self,run_id='b'*32,source_only=True,test_only=False,public_fetch=lambda _:SOURCE):
        return run(self.root,run_id=run_id,erp_factory=lambda _:self.erp,browser_factory=lambda *_:self.browser,public_fetch=public_fetch,clock=self.clock.now,sleep=self.clock.sleep,timeout=10,source_only=source_only,test_only=test_only)
    def check_files(self,r):
        self.assertTrue(r['source_saved']);p=self.root/r['source_file'];j=self.root/r['source_json']
        self.assertTrue(p.is_file());self.assertTrue(j.is_file());self.assertIn(SOURCE['title'],p.read_text())
        self.assertEqual(json.loads(j.read_text())['asin'],'B0HRFQF5V3')
    def test_source_only_public_never_opens_ai(self):
        (self.root/'prompts'/'copy_prompt.txt').unlink()
        with patch('amazon_copy_flow.commit') as commit:
            r=self.go();commit.assert_not_called()
        self.assertEqual(r['status'],'amazon_source_saved');self.assertEqual(self.browser.events,[]);self.assertFalse(r['send_intent']);self.check_files(r)
    def test_browser_archive_before_cleanup_and_before_ai(self):
        def public(_):raise ValueError('productTitle missing')
        def close(_):
            self.assertTrue(list((self.root/'data'/'amazon_sources').rglob('amazon_source.txt')))
            raise RuntimeError('close warning')
        self.browser.close_amazon=close;r=self.go(public_fetch=public)
        self.assertEqual(r['status'],'amazon_source_saved');self.assertIn('source_cleanup_warning',r);self.check_files(r);self.assertNotIn('prepare_ai',self.browser.events)
    def test_browser_archive_before_failed_ai(self):
        def public(_):raise ValueError('productTitle missing')
        self.browser.fail_prepare=True;r=self.go(source_only=False,test_only=True,public_fetch=public)
        self.assertEqual(r['status'],'stopped_before_send');self.check_files(r)
        self.assertEqual(r['phase'],'prepare_ai');self.assertFalse(r['send_intent'])
    def test_failed_source_no_file_no_ai(self):
        self.browser.read_amazon=Mock(side_effect=ValueError('not found'))
        def public(_):raise ValueError('productTitle missing')
        r=self.go(public_fetch=public)
        self.assertFalse(r['source_saved']);self.assertFalse((self.root/'data'/'amazon_sources').exists());self.assertFalse(r['send_intent'])
    def test_save_failure_never_send(self):
        with patch('amazon_source_archive.archive_source',side_effect=OSError('disk full')):
            r=self.go(source_only=False,test_only=True)
        self.assertFalse(r['source_saved']);self.assertEqual(r['phase'],'save_amazon_source');self.assertFalse(r['send_intent'])
    def test_partial_title_saved_and_labeled(self):
        r=self.go(public_fetch=lambda _:dict(title=SOURCE['title'],bullets=[],description=''))
        self.check_files(r);self.assertEqual(r['source_missing_sections'],['bullets','description'])
        self.assertIn('未读取到', (self.root/r['source_file']).read_text())
    def test_history_kept_and_formal_untouched(self):
        f=self.root/'data'/'amazon_copy_result.json';write_json(f,{'status':'old'})
        a=self.go();b=self.go('c'*32)
        self.check_files(a);self.check_files(b);self.assertNotEqual(a['source_file'],b['source_file'])
        self.assertEqual(json.loads(f.read_text()),{'status':'old'})
    def test_path_identity_invalid(self):
        for pid,rid in (('../bad','a'*32),(PID,'../bad')):
            with self.assertRaises(ValueError):archive_source(self.root,pid,URL,rid,SOURCE,'test')
    def test_archive_no_overwrite_same_run(self):
        self.go();r=self.go()
        self.assertFalse(r['source_saved']);self.assertEqual(r['phase'],'save_amazon_source')
        self.assertEqual(len(list((self.root/'data'/'amazon_sources').rglob('amazon_source.txt'))),1)

if __name__=='__main__':unittest.main()
