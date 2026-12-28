import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from PIL import Image
import numpy as np
import test_image_stage as fixture
from clipboard_transfer import prepare,source_files_match,shell_file_copy,verified_source_sequence
from composer_focus import caret_in_placeholder
from native_paste import press_sequence
from image_stage import StageError
from core import write_json
from auto_draft import execute

class OriginalClipboard(unittest.TestCase):
    def setUp(self):
        self.f=fixture.ImageStageTests();self.f.setUp();self.c=self.f.ctx
        self.paths=[self.c['job']/'input'/x['filename'] for x in self.c['files']]
        for p in self.paths:(self.f.source/p.name).write_bytes(p.read_bytes())
        self.src=[self.f.source/p.name for p in self.paths]
        self.original={'sequence':77,'paths':tuple(map(str,self.src)),'formats':['DataObject','CF_HDROP'],'owner_pid':99}
        self.shell={'sequence':88,'paths':tuple(map(str,self.paths)),'formats':['CF_HDROP','Shell IDList Array'],'owner_pid':98}
        write_json(self.f.data/'task03abc_result.json',{'status':'clipboard_file_count_matched','product_id':self.c['product_id'],'clipboard_file_count':3,'visible_image_candidates':3,'clipboard_owner_matches':True,'clipboard_sequence_final':77,'clipboard_sequence_after':77,'clipboard_sequence_before':76,'clipboard_formats':[{'id':15}]})
        write_json(self.f.data/'task03e_result.json',{'status':'originals_saved','product_id':self.c['product_id'],'count':3,'files':self.c['files'],'folder':str(self.f.source),'clipboard_still_same':True})
        self.a=Mock();self.a.sequence.return_value=77
    def tearDown(self):self.f.tearDown()
    def test_original_identical_no_rewrite(self):
        with patch('clipboard_transfer.read_file_clipboard',return_value=self.original),patch('clipboard_transfer.shell_file_copy') as shell:
            r=prepare(self.a,self.c,self.paths);self.assertEqual(r['source'],'zhiying_original_ole');self.assertEqual(r['sequence'],77);shell.assert_not_called()
    def test_changed_sequence_rebuild_native_files(self):
        self.a.sequence.return_value=88
        with patch('clipboard_transfer.read_file_clipboard',return_value=self.shell),patch('clipboard_transfer.shell_file_copy') as shell:
            r=prepare(self.a,self.c,self.paths);self.assertEqual(r['source'],'windows_shell_ole');shell.assert_called_once_with(self.paths)
    def test_deleted_source_rebuild(self):
        self.src[0].unlink()
        with patch('clipboard_transfer.read_file_clipboard',side_effect=[self.original,self.shell]),patch('clipboard_transfer.shell_file_copy') as shell:
            self.assertEqual(prepare(self.a,self.c,self.paths)['source'],'windows_shell_ole');shell.assert_called_once()
    def test_wrong_order_or_bytes(self):
        self.assertFalse(source_files_match(self.src[::-1],self.c['files']))
        self.src[0].write_bytes(b'x')
        self.assertFalse(source_files_match(self.src,self.c['files']))
    def test_other_job_source_report_rejected(self):
        write_json(self.f.data/'task03e_result.json',{'status':'originals_saved','product_id':'111111111'})
        with self.assertRaises(StageError):verified_source_sequence(self.c)
    def test_bad_shell_snapshot_stops(self):
        self.a.sequence.return_value=88
        with patch('clipboard_transfer.read_file_clipboard',return_value={**self.shell,'paths':tuple(reversed(self.shell['paths']))}),patch('clipboard_transfer.shell_file_copy'):
            with self.assertRaises(StageError):prepare(self.a,self.c,self.paths)
    def test_native_shell_data_object(self):
        shell,com,ole=Mock(),Mock(),Mock();ole.OleInitialize.return_value=0
        shell.SHParseDisplayName.return_value=(['parent'],0);folder=shell.SHGetDesktopFolder.return_value.BindToObject.return_value
        children=[['one'],['two'],['three']]
        folder.ParseDisplayName.side_effect=[(0,ch,0) for ch in children]
        obj=object();folder.GetUIObjectOf.return_value=(0,obj)
        shell_file_copy(self.paths,shell=shell,com=com,ole=ole)
        folder.GetUIObjectOf.assert_called_once_with(0,tuple(children),com.IID_IDataObject);com.OleSetClipboard.assert_called_once_with(obj);com.OleFlushClipboard.assert_called_once();ole.OleUninitialize.assert_called_once()
    def test_no_paste_if_input_focus_missing(self):
        a=Mock();a.preflight.return_value=((600,800),{'placeholder_score':.99});a.empty_address.return_value=True
        a.prepare_image_clipboard.return_value={**self.original,'source':'zhiying_original_ole'}
        a.focus_for_paste.side_effect=RuntimeError('cursor absent')
        r=execute(self.f.root,self.c['job'].name,'focus-missing',lambda root:a)
        self.assertEqual(r['status'],'stopped_before_paste');a.paste.assert_not_called();a.set_text.assert_not_called()

class RealFocus(unittest.TestCase):
    def test_user_caret(self):
        a=np.asarray(Image.open(Path(__file__).parent/'test_fixtures'/'upload_complete_v23.png').convert('RGB'))
        self.assertTrue(caret_in_placeholder(a,(74,166,199,24)))
    def test_empty_without_caret(self):
        a=np.asarray(Image.open(Path(__file__).parent/'test_fixtures'/'empty_composer.png').convert('RGB'))
        self.assertFalse(caret_in_placeholder(a,(32,48,199,24)))
    def test_loading_without_caret(self):
        a=np.asarray(Image.open(Path(__file__).parent/'test_fixtures'/'upload_80pct_v23.png').convert('RGB'))
        self.assertFalse(caret_in_placeholder(a,(152,160,199,24)))
class PacedInput(unittest.TestCase):
    def setUp(self):
        self.a=Mock();self.a.h=1;self.a.g.GetForegroundWindow.return_value=1;self.a.g.IsIconic.return_value=False;self.u=Mock();self.events=[]
        def accept(n,p,size):self.events.append((p.contents.event.ki.wVk,p.contents.event.ki.dwFlags));return 1
        self.u.SendInput.side_effect=accept
    def test_one_paced_paste(self):
        delays=[];self.assertEqual(press_sequence(self.a,self.u,delays.append),4);self.assertEqual(self.events,[(17,0),(86,0),(86,2),(17,2)]);self.assertEqual(len(delays),3)
    def test_focus_lost_after_ctrl(self):
        self.a.g.GetForegroundWindow.side_effect=[1,2]
        with self.assertRaises(StageError):press_sequence(self.a,self.u,lambda _:None)
        self.assertEqual(self.events,[(17,0),(17,2)])

class OwnerTests(unittest.TestCase):
    def setUp(self):
        self.a=a=Mock()
        a.sequence.return_value=100
        a.con.CF_HDROP=15
        a.cb.EnumClipboardFormats.side_effect=[15,0]
        a.cb.GetClipboardOwner.side_effect=Exception(0,'GetClipboardOwner','No error message is available')
        a.cb.GetClipboardData.return_value=('a.png','b.png','c.png')
    def test_shell_without_window(self):
        from clipboard_transfer import read_file_clipboard
        result=read_file_clipboard(self.a)
        self.assertIsNone(result['owner_pid'])
        self.assertEqual(result['paths'],self.a.cb.GetClipboardData.return_value)
        self.a.cb.CloseClipboard.assert_called_once()
    def test_ownerless_changed_sequence(self):
        from clipboard_transfer import read_file_clipboard
        self.a.sequence.side_effect=[100,101]
        with self.assertRaises(StageError):read_file_clipboard(self.a)
    def test_ownerless_bad_format(self):
        from clipboard_transfer import read_file_clipboard
        self.a.cb.IsClipboardFormatAvailable.return_value=False
        with self.assertRaises(StageError):read_file_clipboard(self.a)
        self.a.cb.CloseClipboard.assert_called_once()
    def test_erp_unknown_owner(self):
        from task03e import clipboard_owner
        self.assertIsNone(clipboard_owner(self.a.cb))
        self.a.cb.GetClipboardOwner.side_effect=Exception(5,'GetClipboardOwner','denied')
        with self.assertRaises(Exception):clipboard_owner(self.a.cb)
