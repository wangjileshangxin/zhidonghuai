import tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch
from test_amazon_copy_v39 import PID,URL,SOURCE,FakeERP,FakeBrowser,Clock
from amazon_copy_flow import run,REPORT,TEST_REPORT,TEST_HISTORY
from core import write_json

class ReadOnlyTestButtonTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name)
        (self.root/'prompts').mkdir();(self.root/'prompts'/'copy_prompt.txt').write_text('Preserve original product facts.')
        write_json(self.root/'data'/'config.json',{'copy_ai':'豆包'})
        self.erp=FakeERP();self.browser=FakeBrowser();self.clock=Clock()
    def go(self,run_id='a'*32,fetch=lambda url:SOURCE,test_only=True):
        return run(self.root,run_id,erp_factory=lambda _:self.erp,browser_factory=lambda *_:self.browser,public_fetch=fetch,clock=self.clock.now,sleep=self.clock.sleep,timeout=10,test_only=test_only)
    def test_success_never_calls_commit(self):
        with patch('amazon_copy_flow.commit',side_effect=AssertionError('test must never commit')) as m:
            r=self.go()
        self.assertEqual(r['status'],'copy_test_passed');self.assertTrue(r['format_validated'])
        m.assert_not_called()
        for x in ('write_started','submit_intent','submit_clicked','erp_modified'):self.assertFalse(r[x])
        self.assertEqual(self.erp.writes,[]);self.assertEqual(self.erp.clicks,0);self.assertEqual(self.browser.sent,1)
        self.assertEqual(len(r['result']['bullet_points']),5)
        self.assertTrue((self.root/'data'/TEST_REPORT).exists())
        self.assertTrue((self.root/'data'/TEST_HISTORY/('a'*32)/'report.json').exists())
        self.assertFalse((self.root/'data'/REPORT).exists())
    def test_does_not_replace_formal_report(self):
        old={'product_id':PID,'amazon_url':URL,'send_intent':True,'run_id':'formal'}
        write_json(self.root/'data'/REPORT,old)
        r=self.go()
        self.assertEqual(r['status'],'copy_test_passed')
        self.assertEqual(json.loads((self.root/'data'/REPORT).read_text()),old)
    def test_test_does_not_block_formal(self):
        r=self.go();self.assertEqual(r['status'],'copy_test_passed')
        self.browser=FakeBrowser()
        r=self.go('b'*32,test_only=False)
        self.assertEqual(r['status'],'submission_ui_completed');self.assertEqual(self.erp.clicks,1)
    def test_repeat_explicit_test_has_distinct_history(self):
        self.go();self.browser=FakeBrowser();r=self.go('b'*32)
        self.assertEqual(r['status'],'copy_test_passed')
        self.assertTrue((self.root/'data'/TEST_HISTORY/('a'*32)/'report.json').exists())
        self.assertTrue((self.root/'data'/TEST_HISTORY/('b'*32)/'report.json').exists())
        self.assertEqual(self.erp.clicks,0)
    def test_wrong_reply_never_modifies(self):
        self.browser.broken=True;r=self.go();self.assertEqual(r['status'],'ai_outcome_unverified')
        self.assertEqual(self.erp.writes,[]);self.assertEqual(self.erp.clicks,0)
        self.assertEqual(self.browser.sent,1);self.assertTrue(r['test_only'])
    def test_source_failure_never_sends(self):
        self.erp.url='https://example.org/dp/B0HRFQF5V3'
        r=self.go();self.assertEqual(r['status'],'stopped_before_send');self.assertEqual(self.browser.sent,0)
    def test_browser_fallback_never_modifies(self):
        def fail(_):raise RuntimeError('public unavailable')
        r=self.go(fetch=fail);self.assertEqual(r['status'],'copy_test_passed');self.assertEqual(self.browser.temp,1);self.assertEqual(self.browser.closed,1)
        self.assertEqual(self.erp.writes,[]);self.assertEqual(self.erp.clicks,0)
    def test_send_failure_no_retry_no_write(self):
        self.browser.before_send=True;r=self.go()
        self.assertEqual(r['status'],'ai_outcome_unverified');self.assertEqual(self.browser.sent,1);self.assertEqual(self.erp.clicks,0)
if __name__=='__main__':unittest.main()
