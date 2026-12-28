"""Regression coverage for the two failures from the Dec 20 user reports."""
import hashlib,json,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from next_product import GridNavigator,first_card_rect
from copy_native_v39 import NoCurrentProductDetail
from PIL import Image,ImageDraw
from task04b86 import verify,ENGINE_FILE

class BrowserReleaseTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name)
        self.files=(ENGINE_FILE,'sunbrowser_templates/doubao_placeholder.png','sunbrowser_templates/doubao_tools.png')
        for n in self.files:
            p=self.root/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'original')
        self.manifest()
    def manifest(self):
        (self.root/'release_manifest.json').write_text(json.dumps({'files':{n:hashlib.sha256((self.root/n).read_bytes()).hexdigest() for n in self.files}}))
    def test_installed_release_contract(self):
        self.assertEqual(len(verify(Path(__file__).resolve().parent)),64)
    def test_changed_engine_with_matching_new_manifest_is_valid(self):
        first=verify(self.root)
        (self.root/ENGINE_FILE).write_bytes(b'new engine');self.manifest()
        self.assertNotEqual(first,verify(self.root))
    def test_old_engine_with_new_manifest_still_rejected(self):
        (self.root/ENGINE_FILE).write_bytes(b'bad engine')
        with self.assertRaisesRegex(RuntimeError,'文件与发布清单不一致'):verify(self.root)
    def test_template_tamper_still_rejected(self):
        (self.root/self.files[1]).write_bytes(b'bad')
        with self.assertRaises(RuntimeError):verify(self.root)
    def test_missing_manifest_entry_still_rejected(self):
        (self.root/'release_manifest.json').write_text('{"files":{}}')
        with self.assertRaises(RuntimeError):verify(self.root)

class FirstSelectionTests(unittest.TestCase):
    @staticmethod
    def frame(selected):
        im=Image.new('RGB',(340,230),'#edf2f7');d=ImageDraw.Draw(im)
        for x in (0,172):
            d.rectangle((x,0,x+160,145),fill='white',outline='red' if selected and x==0 else '#aaa',width=2 if selected and x==0 else 1)
            d.ellipse((x+25,30,x+110,100),fill=(30,60,100))
            d.text((x,152),'$36.00',fill='blue')
        return im
    def setUp(self):
        self.t=[0.];self.nav=GridNavigator('.',clock=lambda:self.t[0],sleep=lambda t:self.t.__setitem__(0,self.t[0]+t))
        self.nav.list_total=85;self.nav.total=Mock(return_value=85);self.nav._price=Mock(return_value=True)
        self.gray=self.frame(False);self.red=self.frame(True)
        grid={'hwnd':10,'rect':[0,0,*self.gray.size]};card,red=first_card_rect(self.gray)
        self.nav._wait_first_ready=Mock(return_value=(grid,self.gray,card,red))
        self.nav._read=Mock(side_effect=[(grid,self.gray),(grid,self.red),(grid,self.red)])
        self.nav._act=Mock(side_effect=lambda e,n,p,stop,click,before,**kw:(before(),click()))
        self.erp=Mock(h=2,pid=3);self.detail=Mock(h=2,pid=3,product_id='986682379',sale_hwnd=22)
    def test_list_only_and_delayed_detail_clicks_once(self):
        self.nav._read.side_effect=[self.nav._wait_first_ready.return_value[:2],(self.nav._wait_first_ready.return_value[0],self.red),(self.nav._wait_first_ready.return_value[0],self.red)]
        with patch('copy_native_v39.ERP',side_effect=[NoCurrentProductDetail('none'),NoCurrentProductDetail('loading'),self.detail,self.detail]):
            result=self.nav._first(self.erp,set(),lambda:False,Mock())
        self.assertEqual(result,'986682379')
        self.nav._act.assert_called_once();self.erp.mouse.click.assert_called_once()
    def test_ambiguous_detail_does_not_click(self):
        with patch('copy_native_v39.ERP',side_effect=ValueError('multiple details')):
            with self.assertRaises(ValueError):self.nav._first(self.erp,set(),lambda:False,Mock())
        self.nav._act.assert_not_called()
    def test_no_detail_exception_is_value_error_compatible(self):
        self.assertIsInstance(NoCurrentProductDetail('none'),ValueError)

if __name__=='__main__':unittest.main()
