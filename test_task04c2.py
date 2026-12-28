import json
from test_task04c import Tests
from task04c import api_diagnostics, Stop

class DiagnosticsTests(Tests):
    def test_categories(self):
        for msg, expected in [('API Key invalid','authentication'),('Paid plan required','subscription'),('No permission','permission'),('user account does not exist','profile'),('Too many requests','rate_limit'),('Unknown endpoint','endpoint'),('failed','unknown')]:
            self.assertEqual(api_diagnostics({'code':-1,'msg':msg})['api_error_category'],expected)
    def test_no_secret(self):
        self.response={'code':-1,'msg':'invalid API key SECRET123','data':{'secret':'SECRET456'}}
        r=self.check(key='SECRET123'); self.assertEqual(r['api_error_category'],'authentication'); self.assertEqual(r['api_code'],-1); self.assertTrue(r['api_key_supplied']); self.assertTrue(r['api_response_received']); self.assertEqual(len(self.calls),1); self.assertNotIn('SECRET',json.dumps(r))
    def test_invalid_code(self):
        self.response={'code':False}; r=self.check(); self.assertFalse(r['api_connected']); self.assertEqual(r['status'],'adspower_api_rejected')
    def test_http(self):
        from task04c import run
        def getter(url,key): raise Stop('local_http_403')
        r=run(self.root,'http://127.0.0.1:50325',getter=getter)
        self.assertEqual(r['http_status'],403); self.assertEqual(r['api_error_category'],'permission'); self.assertFalse(r['api_connected'])
    def test_empty_key(self):
        self.response={'code':-1,'msg':'failed'}; r=self.check(); self.assertFalse(r['api_key_supplied']); self.assertEqual(r['api_endpoint'],'/api/v1/browser/local-active')
