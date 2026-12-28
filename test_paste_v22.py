import ctypes as C
import io
import unittest
from unittest.mock import Mock,patch
from pathlib import Path
import numpy as np
from PIL import Image
from auto_draft import AutoAdapter,png_from_dib,single_bitmap
from native_paste import keyboard_events,INPUT,focused_control
from image_stage import StageError
from test_attachment_v21 import page_with_cards
from tempfile import TemporaryDirectory

class NativeTests(unittest.TestCase):
    def test_ctrl_v_order_and_struct(self):
        e=keyboard_events()
        self.assertEqual([(x.type,x.event.ki.wVk,x.event.ki.dwFlags) for x in e],[(1,17,0),(1,86,0),(1,86,2),(1,17,2)])
        self.assertEqual(C.sizeof(INPUT),40 if C.sizeof(C.c_void_p)==8 else 28)
    def test_focus_only_target(self):
        a=Mock();a.h=10;a.wp.GetWindowThreadProcessId.return_value=(20,30);a.g.GetAncestor.return_value=10;a.g.GetClassName.return_value='Chrome_RenderWidgetHostHWND'
        u=Mock()
        def get(t,p):p._obj.hwndFocus=11;return 1
        u.GetGUIThreadInfo.side_effect=get
        self.assertEqual(focused_control(a,u)['focused_hwnd'],11)
        a.g.GetAncestor.return_value=12
        with self.assertRaises(StageError):focused_control(a,u)
    def test_address_edit_rejected(self):
        a=Mock();a.h=10;a.wp.GetWindowThreadProcessId.return_value=(20,30);a.g.GetAncestor.return_value=10;a.g.GetClassName.return_value='Edit'
        u=Mock()
        def get(t,p):p._obj.hwndFocus=11;return 1
        u.GetGUIThreadInfo.side_effect=get
        with self.assertRaises(StageError):focused_control(a,u)
    def test_png_represents_same_pixels(self):
        with TemporaryDirectory() as d:
            p=Path(d)/'a.jpg';Image.new('RGB',(23,37),(20,70,180)).save(p)
            with Image.open(io.BytesIO(png_from_dib(single_bitmap([p])))) as got,Image.open(p) as want:
                self.assertEqual(got.tobytes(),want.convert('RGB').tobytes())
class WaitTests(unittest.TestCase):
    def setUp(self):
        self.a=Mock();self.a.h=1;self.a.target={'hwnd':1};self.a.select.return_value=self.a.target
        self.a.g.GetForegroundWindow.return_value=1;self.a.g.IsIconic.return_value=False
        self.a.preflight.return_value=((600,800),{'placeholder_score':.99})
        self.a.last_composer_frame=np.asarray(Image.open(Path(__file__).parent/'test_fixtures'/'empty_composer.png').convert('RGB'))
        self.a.last_composer_geometry={'placeholder_rect':(32,48,199,24),'toolbar_rect':(32,95,328,27)}
        self.a.cards.return_value=[]
        self.t=0
    def run_wait(self,timeout=25,upload_timeout=120):
        def sleep(s):self.t+=s
        with patch('auto_draft.time.monotonic',side_effect=lambda:self.t),patch('auto_draft.time.sleep',side_effect=sleep):
            return AutoAdapter.wait_for_prompt(self.a,1,timeout=timeout,upload_timeout=upload_timeout)
    def test_empty_initial_wait_budget(self):
        with self.assertRaises(RuntimeError):self.run_wait()
        self.assertGreaterEqual(self.t,25);self.assertLess(self.t,26)
        self.a.paste.assert_not_called()
    def test_mismatch_has_timeout(self):
        self.a.cards.return_value=[(1,1,5,5),(8,1,5,5)]
        with self.assertRaises(RuntimeError):self.run_wait(5,upload_timeout=0)
        self.assertLessEqual(self.t,5)
    def test_cards_immediate_stable(self):
        self.a.last_composer_frame=page_with_cards(1)
        self.a.last_composer_geometry={'placeholder_rect':(38,152,199,24),'toolbar_rect':(39,373,328,27)}
        self.a.cards.return_value=[(30,36,58,58)]
        _,v=self.run_wait()
        self.assertTrue(v['attachment_preview_verified']);self.assertTrue(v['upload_ui_clear']);self.assertGreaterEqual(self.t,1);self.assertLess(self.t,2)
