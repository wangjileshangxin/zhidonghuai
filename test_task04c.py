import json, tempfile, unittest
from pathlib import Path
from task04c import local_origin, local_debug_origin, count_targets, select_profile, run, Stop

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.data=self.root/'data'; self.data.mkdir()
        self.prior={'stage':'04B.8.6','phase':'done','worker_exit_code':0,'status':'visual_ready_unverified','finished_at':'done','remote_submitted':False,'product_id':'983515690','count':3,'platform':'豆包','browser_selection':{'browser':'adspower'},'run_id':'test'}
        self.a={'status':'ready_for_ai','product_id':'983515690','count':3,'platform':'豆包'}
        self.write_inputs()
        self.profile={'user_id':'private-id','ws':{'selenium':'127.0.0.1:51234','puppeteer':'ws://127.0.0.1:51234/devtools/browser/private-token'}}
        self.calls=[]
        self.response={'code':0,'data':{'list':[self.profile]}}
        self.tabs=[{'type':'page','url':'https://www.doubao.com/chat/'},{'type':'page','url':'https://other.example/private'}]
    def tearDown(self):self.tmp.cleanup()
    def write_inputs(self):
        for name,obj in [('task04b86_result.json',self.prior),('task04a_result.json',self.a)]: (self.data/name).write_text(json.dumps(obj),encoding='utf-8')
    def getter(self,url,key):
        self.calls.append((url,key));return self.tabs if url.endswith('/json/list') else self.response
    def check(self,**kwargs):return run(self.root,'http://localhost:50325',getter=self.getter,**kwargs)
    def test_unique(self):
        r=self.check(key='secret-key'); self.assertEqual(r['status'],'target_tab_verified'); self.assertTrue(r['api_connected']); self.assertTrue(r['debug_connected']); self.assertFalse(r['composer_detected']); self.assertFalse(r['action_authorized']); self.assertFalse(r['remote_submitted']); self.assertEqual(self.calls[1][1],'')
        saved=(self.data/'task04c_result.json').read_text(); self.assertFalse(any(x in saved for x in ('secret-key','private-id','private-token','other.example','51234')))
    def test_explicit(self):
        self.response={'code':0,'data':{'status':'Active',**self.profile}}; self.assertEqual(self.check(profile_id='my-id')['status'],'target_tab_verified'); self.assertTrue(self.calls[0][0].endswith('/active?user_id=my-id'))
    def test_multiple_profiles(self):
        self.response['data']['list'].append(self.profile); self.assertEqual(self.check()['status'],'multiple_active_profiles'); self.assertEqual(len(self.calls),1)
    def test_no_profiles(self):
        self.response['data']['list']=[]; self.assertEqual(self.check()['status'],'no_active_profile')
    def test_inactive(self):
        self.response={'code':0,'data':{'status':'Inactive'}}; self.assertEqual(self.check(profile_id='id')['status'],'specified_profile_not_active')
    def test_duplicate_tabs(self):
        self.tabs.append(self.tabs[0]); self.assertEqual(self.check()['status'],'multiple_target_tabs')
    def test_no_tabs(self):
        self.tabs=[]; self.assertEqual(self.check()['status'],'target_tab_missing')
    def test_reject_spoofed_domains(self):
        self.tabs=[{'type':'page','url':url} for url in ('https://doubao.com.evil.test/chat/','https://doubao.com@evil.test/chat/','http://doubao.com/chat/','https://doubao.com:123/chat/','https://doubao.com/legal')]; self.assertEqual(self.check()['status'],'target_tab_missing')
    def test_remote_debug(self):
        self.profile['ws']['selenium']='192.168.1.1:51234'; self.assertEqual(self.check()['status'],'invalid_local_api_address'); self.assertEqual(len(self.calls),1)
    def test_rejected_api(self):
        self.response={'code':-1,'msg':'private secret'}; r=self.check(); self.assertEqual(r['status'],'adspower_api_rejected'); self.assertNotIn('private secret',json.dumps(r))
    def test_mismatched_job(self):
        self.a['count']=4; self.write_inputs(); self.assertEqual(self.check()['status'],'task_reports_mismatch'); self.assertFalse(self.calls)
    def test_incomplete_prior(self):
        self.prior['phase']='starting'; self.write_inputs(); self.assertEqual(self.check()['status'],'previous_page_check_incomplete'); self.assertFalse(self.calls)
    def test_invalid_local_addresses(self):
        for addr in ('https://localhost:50325','http://127.0.0.1:50325/path','http://localhost:50325?foo=1','http://localhost@evil.test:50325','http://127.0.0.1','http://192.168.1.1:50325'):
            with self.assertRaises(Stop):local_origin(addr)
    def test_local_addresses(self):
        self.assertEqual(local_origin('http://localhost:50325/'),'http://127.0.0.1:50325')
        self.assertEqual(local_origin('http://[::1]:50325'),'http://[::1]:50325')
    def test_bad_profile_id(self):
        self.assertEqual(self.check(profile_id='id&token=bad')['status'],'invalid_profile_id'); self.assertFalse(self.calls)
    def test_missing_debug(self):
        self.profile['ws']={}; self.assertEqual(self.check()['status'],'debug_address_missing')
if __name__=='__main__':unittest.main()
