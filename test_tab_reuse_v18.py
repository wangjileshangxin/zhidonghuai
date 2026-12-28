import unittest
from unittest.mock import Mock,patch
from tempfile import TemporaryDirectory
from pathlib import Path
from task04_ads import choose_tab
from auto_draft import AutoAdapter

class TabReuseTests(unittest.TestCase):
    def test_current_reused(self):self.assertEqual(choose_tab('豆包','豆包',['豆包','豆包']),('reuse_current',None))
    def test_fresh_same_tab(self):self.assertEqual(choose_tab('豆包','豆包',[],True),('navigate_current',None))
    def test_background_doubao(self):self.assertEqual(choose_tab(None,'豆包',['ChatGPT','豆包 - 字节跳动']),('select_existing',1))
    def test_fresh_background(self):self.assertEqual(choose_tab('ChatGPT','豆包',['ChatGPT','Doubao'],True),('select_existing',1))
    def test_missing_target_open_once(self):self.assertEqual(choose_tab(None,'豆包',['新标签页','其他页面']),('open_one',None))
    def test_no_fresh_new_tab(self):
        with self.assertRaises(RuntimeError):choose_tab('ChatGPT','豆包',['ChatGPT'],True)
    def test_unknown_inventory_stops(self):
        for names in ([],['']):
            with self.assertRaises(RuntimeError):choose_tab(None,'豆包',names)
    def test_multiple_background_stops(self):
        with self.assertRaises(RuntimeError):choose_tab('ChatGPT','豆包',['豆包','豆包'])
    def test_chatgpt_reuse(self):self.assertEqual(choose_tab('豆包','ChatGPT',['豆包','ChatGPT']),('select_existing',1))
    def test_adapter_new_conversation(self):
        a=Mock();a.cfg={'browser':'adspower'};a.target={'hwnd':1,'pid':2,'browser_exe':'SunBrowser.exe'};a.preflight.side_effect=RuntimeError('not fresh')
        with TemporaryDirectory() as td, patch('task04_ads.open_in_running_window',return_value=True) as nav:
            a.root=Path(td)
            AutoAdapter.open_fresh(a);nav.assert_called_once();self.assertTrue(nav.call_args.kwargs['force_new']);self.assertEqual(nav.call_args.kwargs['expected'],a.target)

    def test_ready_blank_tab_is_reused(self):
        a=Mock()
        with TemporaryDirectory() as td, patch('task04_ads.open_in_running_window') as nav:
            a.root=Path(td)
            AutoAdapter.open_fresh(a);nav.assert_not_called();self.assertEqual(a.fresh_page_action,'reused_verified_empty_composer')
