import tempfile,unittest
from pathlib import Path
from unittest.mock import patch, Mock
from core import write_json
from worker import initialize
from task04_browser import request_url

class InitTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.data=self.root/'data'
        self.cfg={'image_ai':'ChatGPT','copy_ai':'ChatGPT'}
        self.prepare=Mock(return_value=0);self.locate=Mock(return_value=[{'title':'分销系统'}])
        self.settings('adspower','', 'doubao','豆包')
    def tearDown(self):self.tmp.cleanup()
    def settings(self,b,exe,mode,primary):
        write_json(self.data/'task04_browser_settings.json',{'browser':b,'exe':exe});write_json(self.data/'task04_ai_settings.json',{'mode':mode,'primary':primary})
    def run_init(self,open_pages=True):return initialize(self.cfg,self.root,open_pages,self.prepare,self.locate)
    def report(self):
        import json
        return json.loads((self.data/'initialization_result.json').read_text())
    def test_adspower_only_doubao(self):
        with patch('task04_ads.open_in_running_window',return_value=True) as a,patch('task04_browser.webbrowser.open') as d:
            r=self.run_init();a.assert_called_once_with('https://www.doubao.com/chat/',{'browser':'adspower','exe':''});d.assert_not_called()
        self.assertEqual(r['status'],'browser_requested');self.assertFalse(r['login_verified']);self.assertTrue(r['local_ready'])
    def test_adspower_failure_no_fallback(self):
        with patch('task04_ads.open_in_running_window',side_effect=RuntimeError('未找到目标环境')),patch('task04_browser.webbrowser.open') as d:
            with self.assertRaises(RuntimeError):self.run_init()
            d.assert_not_called()
        r=self.report();self.assertEqual(r['status'],'stopped');self.assertTrue(r['local_ready']);self.assertIn('未找到目标环境',r['browser_requests'][0]['error'])
    def test_explicit_chrome_path(self):
        exe=str(self.root/'chrome.exe');Path(exe).touch();self.settings('chrome',exe,'chatgpt','ChatGPT')
        with patch('task04_browser.subprocess.Popen') as p,patch('task04_browser.webbrowser.open') as d:
            self.run_init();p.assert_called_once_with([exe,'--new-tab','https://chatgpt.com/'],shell=False);d.assert_not_called()
    def test_wrong_exe_stops(self):
        self.settings('chrome',str(self.root/'missing.exe'),'doubao','豆包')
        with patch('task04_browser.subprocess.Popen') as p,patch('task04_browser.webbrowser.open') as d:
            with self.assertRaises(RuntimeError):self.run_init()
            p.assert_not_called();d.assert_not_called()
    def test_default_only_when_selected(self):
        self.settings('default','','both','豆包')
        with patch('task04_browser.webbrowser.open',return_value=True) as d:
            self.run_init();self.assertEqual([x.args[0] for x in d.call_args_list],['https://chatgpt.com/','https://www.doubao.com/chat/'])
    def test_local_only(self):
        (self.data/'task04_browser_settings.json').unlink()
        with patch('task04a.request_pages') as p:
            r=self.run_init(False);p.assert_not_called();self.assertEqual(r['status'],'local_ready')
    def test_missing_config_no_fallback(self):
        (self.data/'task04_browser_settings.json').unlink()
        with patch('task04_browser.webbrowser.open') as d:
            with self.assertRaises(ValueError):self.run_init()
            d.assert_not_called();self.prepare.assert_not_called()
        self.assertEqual(self.report()['phase'],'settings')
    def test_invalid_config_no_fallback(self):
        self.settings('invalid','','doubao','豆包')
        with patch('task04_browser.webbrowser.open') as d:
            with self.assertRaises(ValueError):self.run_init()
            d.assert_not_called()
    def test_local_fail_no_open(self):
        self.prepare.side_effect=RuntimeError('bad directory')
        with patch('task04a.request_pages') as p:
            with self.assertRaises(RuntimeError):self.run_init()
            p.assert_not_called()
        self.assertFalse(self.report()['local_ready'])

if __name__=='__main__':unittest.main()
