from unittest import TestCase
from unittest.mock import Mock
from copy_native_v39 import NativeClipboard
class Clip(TestCase):
 def setUp(self):
  c=self.c=NativeClipboard.__new__(NativeClipboard)
  c.g=Mock();c.con=Mock();c.wa=Mock();c.cb=Mock();c.guard=Mock();c.seq=Mock(return_value=5)
  c.cb.GetClipboardData.return_value='value'
  c.cb.CloseClipboard.side_effect=[Exception(1418,'CloseClipboard'),None]
 def test_read(self):
  self.assertEqual(self.c.get(),'value')
  self.assertEqual(self.c.cb.OpenClipboard.call_count,2)
 def test_write(self):
  self.assertEqual(self.c.set('value'),5)
  self.c.cb.SetClipboardText.assert_called_once()
 def test_changed(self):
  self.c.cb.GetClipboardData.side_effect=['value','other']
  with self.assertRaises(ValueError):self.c.get()
 def test_other(self):
  self.c.cb.CloseClipboard.side_effect=OSError(5,'other')
  with self.assertRaises(OSError):self.c.get()
 def test_repeated(self):
  self.c.cb.CloseClipboard.side_effect=Exception(1418,'CloseClipboard')
  with self.assertRaises(RuntimeError):self.c.get()
