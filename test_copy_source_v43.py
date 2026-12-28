"""Regression for V0.42C real report: verified address, then foreground lost."""
import unittest
from unittest.mock import Mock,patch
from types import SimpleNamespace
from copy_native_v39 import Browser,BrowserIdentityChanged,BrowserFocusLost
from test_amazon_copy_v39 import URL,Clock

class SourceFocusTests(unittest.TestCase):
    def build(self):
        b=Browser.__new__(Browser);b.g=Mock();b.h=10;b.target={'hwnd':10,'pid':22,'browser_exe':'sunbrowser.exe'}
        b.cfg={};b.select=Mock(return_value=b.target.copy())
        b.g.GetForegroundWindow.return_value=10;b.g.IsIconic.return_value=False
        b.source_diagnostics={};b.selected_id=Mock(return_value=(1,))
        return b
    def test_identity_and_focus_distinguished(self):
        b=self.build();b.g.GetForegroundWindow.return_value=99
        with self.assertRaises(BrowserFocusLost):b.guard()
        b.select.return_value={**b.target,'pid':23}
        with self.assertRaises(BrowserIdentityChanged):b.guard()
    def test_ambiguous_windows_stop(self):
        b=self.build();b.select.side_effect=RuntimeError('2 windows')
        with patch('task04_focus.bring_browser') as bring:
            with self.assertRaises(BrowserIdentityChanged):b.source_guard((1,))
            bring.assert_not_called()
    def test_transient_focus_returns_without_activation(self):
        b=self.build();b.g.GetForegroundWindow.side_effect=[99,99,10]
        with patch('copy_native_v39.time.sleep'),patch('task04_focus.bring_browser') as bring:
            b.source_guard((1,));bring.assert_not_called()
        self.assertEqual(b.source_diagnostics['source_foreground_events'][0]['outcome'],'returned_without_activation')
    def test_reactivate_same_window_only(self):
        b=self.build();b.g.GetForegroundWindow.return_value=99
        def recover(target,detail):
            self.assertEqual(target,b.target);b.g.GetForegroundWindow.return_value=10;return True
        with patch('copy_native_v39.time.sleep'),patch('task04_focus.bring_browser',side_effect=recover) as bring:
            b.source_guard((1,));bring.assert_called_once()
        self.assertEqual(b.source_diagnostics['source_reactivation_count'],1)
    def test_changed_identity_during_wait_never_activated(self):
        b=self.build();b.g.GetForegroundWindow.return_value=99
        b.select.side_effect=[b.target,{**b.target,'pid':23}]
        with patch('copy_native_v39.time.sleep'),patch('task04_focus.bring_browser') as bring:
            with self.assertRaises(BrowserIdentityChanged):b.source_guard((1,))
            bring.assert_not_called()
    def test_wrong_tab_after_activation_stops(self):
        b=self.build();b.g.GetForegroundWindow.return_value=99;b.selected_id.return_value=(2,)
        def recover(*args):b.g.GetForegroundWindow.return_value=10;return True
        with patch('copy_native_v39.time.sleep'),patch('task04_focus.bring_browser',side_effect=recover):
            with self.assertRaisesRegex(ValueError,'标签已变化'):b.source_guard((1,))
    def test_permanent_focus_loss_bounded(self):
        b=self.build();b.g.GetForegroundWindow.return_value=99;b.source_diagnostics['source_reactivation_count']=2
        with patch('copy_native_v39.time.sleep'),patch('task04_focus.bring_browser') as bring:
            with self.assertRaisesRegex(BrowserFocusLost,'恢复上限'):b.source_guard((1,))
            bring.assert_not_called()
    def test_reactivation_failure_stops(self):
        b=self.build();b.g.GetForegroundWindow.return_value=99
        with patch('copy_native_v39.time.sleep'),patch('task04_focus.bring_browser',return_value=False):
            with self.assertRaisesRegex(BrowserFocusLost,'无法恢复'):b.source_guard((1,))

class SourceReadTests(unittest.TestCase):
    def build(self):
        b=Browser.__new__(Browser);b.amazon_id=(1,);b.source_diagnostics={}
        b.source_guard=Mock();b.guard=Mock();b.selected_id=Mock(return_value=(1,))
        b.source_address=Mock(return_value=URL)
        def node(aid,name,children=None):
            n=Mock();n.element_info=SimpleNamespace(automation_id=aid,name=name)
            n.descendants.return_value=children or [];return n
        title=node('productTitle','Verified product 123');desc=node('productDescription','Detailed product information')
        bullets=node('feature-bullets','About this item',[node('','Original feature')])
        b.document=Mock();b.document.return_value.descendants.return_value=[title,bullets,desc]
        b.read_source_view=Mock(side_effect=RuntimeError('no verified source fallback'))
        return b
    def run_read(self,b):
        c=Clock()
        with patch('copy_native_v39.time.monotonic',c.now),patch('copy_native_v39.time.sleep',c.sleep),patch('copy_native_v39.safe_value',side_effect=lambda w:w.element_info.name):
            return b.read_amazon(URL)
    def test_stable_doc_checks_address_only_start_and_finish(self):
        b=self.build();r=self.run_read(b);self.assertEqual(r['title'],'Verified product 123')
        self.assertEqual(b.source_address.call_count,2);self.assertEqual(b.document.call_count,2);b.read_source_view.assert_not_called()
    def test_focus_loss_mid_read_requires_fresh_exact_address(self):
        b=self.build();doc=b.document.return_value;b.document.side_effect=[BrowserFocusLost('temporary'),doc,doc]
        r=self.run_read(b);self.assertEqual(r['title'],'Verified product 123');self.assertEqual(b.source_address.call_count,3)
        self.assertEqual(b.source_guard.call_count,3);self.assertEqual(b.source_diagnostics['last_product_read_error'],'temporary')
    def test_identity_change_not_swallowed(self):
        b=self.build();b.document.side_effect=BrowserIdentityChanged('different process')
        with self.assertRaises(BrowserIdentityChanged):self.run_read(b)
        b.read_source_view.assert_not_called();self.assertEqual(b.document.call_count,1)
    def test_final_wrong_asin_never_returned(self):
        b=self.build();wrong='https://amazon.com/dp/B000000000'
        b.source_address.side_effect=lambda *a:URL if b.source_address.call_count==1 else wrong
        with self.assertRaisesRegex(ValueError,'地址未核实'):self.run_read(b)
        b.read_source_view.assert_not_called()

if __name__=='__main__':unittest.main()
