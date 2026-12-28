import unittest
from pathlib import Path
from unittest.mock import Mock
from tempfile import TemporaryDirectory
from PIL import Image, ImageDraw
import numpy as np
import struct,io
from attachment_check import inspect_attachments,empty_composer,preview_evidence
from auto_draft import execute,single_bitmap
from batch_paste import read,marker
from image_stage import StageError
import test_image_stage as fixture
ROOT=Path(__file__).resolve().parent/'test_fixtures'

def page_with_cards(n):
    # Real user's six-card strip, reproduced only as a test image. Blank extra area
    # rather than any account/chat data; for one-card fixture remove the other cards.
    im=Image.new('RGB',(1118,416),'white')
    strip=Image.open(ROOT/'six_cards.png').convert('RGB')
    im.paste(strip,(0,0))
    if n<6:
        ImageDraw.Draw(im).rectangle((30+68*n-2,30,470,100),fill='white')
    return np.asarray(im)

class PreviewTests(unittest.TestCase):
    p=(38,152,199,24);t=(39,373,328,27)
    def test_real_empty_frame(self):
        rgb=np.array(Image.open(ROOT/'empty_composer.png').convert('RGB'))
        p=(32,48,199,24);t=(32,95,328,27)
        self.assertTrue(empty_composer(rgb,p,t));self.assertEqual(inspect_attachments(rgb,p,t),[])
    def test_real_six_row(self):
        self.assertEqual(len(inspect_attachments(page_with_cards(6),self.p,self.t)),6)
    def test_single_row(self):
        self.assertEqual(len(inspect_attachments(page_with_cards(1),self.p,self.t)),1)
    def test_three_row(self):
        self.assertEqual(len(inspect_attachments(page_with_cards(3),self.p,self.t)),3)
    def test_no_card_but_layout_changed(self):
        rgb=page_with_cards(0)
        self.assertEqual(inspect_attachments(rgb,self.p,self.t),[])
        self.assertFalse(preview_evidence([],1)['attachment_preview_verified'])
    def test_wrong_count(self):
        self.assertFalse(preview_evidence(inspect_attachments(page_with_cards(3),self.p,self.t),1)['attachment_preview_verified'])
    def test_no_blue_composer_border(self):
        a=page_with_cards(6).copy();a[:30]=255
        self.assertEqual(inspect_attachments(a,self.p,self.t),[])
    def test_attachment_is_not_empty(self):
        self.assertFalse(empty_composer(page_with_cards(1),self.p,self.t))
    def test_server_count_not_claimed(self):
        a=preview_evidence([(0,0,1,1)],1)
        self.assertTrue(a['attachment_preview_verified']);self.assertFalse(a['attachment_count_verified']);self.assertFalse(a['upload_completion_verified'])

class BitmapTests(unittest.TestCase):
    def test_one_opaque_image_dib(self):
        with TemporaryDirectory() as d:
            p=Path(d)/'original.jpg';Image.new('RGB',(39,51),(31,72,180)).save(p)
            dib=single_bitmap([p]);self.assertEqual(struct.unpack('<IiiHH',dib[:16]),(40,39,51,1,24))
            data=b'BM'+struct.pack('<IHHI',len(dib)+14,0,0,54)+dib
            with Image.open(io.BytesIO(data)) as actual,Image.open(p) as expected:self.assertEqual(actual.tobytes(),expected.convert('RGB').tobytes())
    def test_transparent_keep_file(self):
        with TemporaryDirectory() as d:
            p=Path(d)/'alpha.png';Image.new('RGBA',(25,25),(1,2,3,0)).save(p)
            self.assertIsNone(single_bitmap([p]))
    def test_multi_keeps_file_list(self):
        self.assertIsNone(single_bitmap(['a.jpg','b.jpg']))

class GateTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.ImageStageTests();self.f.setUp();self.c=self.f.ctx
        self.a=Mock();self.a.preflight.return_value=((600,800),{'placeholder_score':.99});self.a.empty_address.return_value=True;self.a.prepare_image_clipboard.side_effect=lambda c,p:{'source':'windows_shell_ole','paths':tuple(p),'formats':['CF_HDROP','Shell IDList Array'],'sequence':101};self.a.focus_for_paste.return_value={'method':'visible_text_caret'};self.a.set_text.return_value=102
        self.a.wait_for_prompt.return_value=((600,800),{'visible_thumbnail_count':self.c['count'],'attachment_preview_verified':True,'upload_ui_clear':True})
    def tearDown(self):self.f.tearDown()
    def runit(self,uid='a'):return execute(self.f.root,self.c['job'].name,uid,lambda root:self.a)
    def test_report_347_percent_false_positive(self):
        # Replay the exact old evidence from the failure report: change != attachment.
        self.a.wait_for_prompt.return_value=((600,800),{'composer_band_changed_fraction':.0347,'composer_visual_change_observed':True,'attachment_count_verified':False})
        r=self.runit();self.assertEqual(r['status'],'auto_draft_outcome_unverified')
        self.assertFalse(r.get('prompt_paste_intent',False));self.assertFalse(r.get('send_dispatched',False));self.a.set_text.assert_not_called();self.a.paste.assert_called_once()
    def test_mismatched_count_stops(self):
        self.a.wait_for_prompt.return_value=((600,800),{'attachment_preview_verified':True,'upload_ui_clear':True,'visible_thumbnail_count':1})
        self.runit();self.a.set_text.assert_not_called();self.a.paste.assert_called_once()
    def test_multi_unchanged(self):
        r=self.runit();self.assertEqual(r['clipboard_format'],'CF_HDROP');self.a.prepare_image_clipboard.assert_called_once();self.a.set_bitmap.assert_not_called();self.a.paste.assert_called_with();self.assertEqual(self.a.paste.call_count,2)
    def test_single_integrated_native_file_route(self):
        from core import write_json
        from image_stage import load_job
        inp=self.c['job']/'input';items=self.c['files'][:1]
        for f in self.c['files'][1:]:(inp/f['filename']).unlink()
        for path in (self.c['job']/'job.json',inp/'manifest.json',self.f.data/'task04a_result.json'):
            r=read(path);r.update(count=1,files=items);write_json(path,r)
        a=read(self.f.data/'task03e6_run.json');a['count']=1;write_json(self.f.data/'task03e6_run.json',a)
        self.c=load_job(self.f.root)
        self.a.wait_for_prompt.return_value=((600,800),{'visible_thumbnail_count':1,'attachment_preview_verified':True,'upload_ui_clear':True})
        r=self.runit();self.assertEqual(r['clipboard_format'],'CF_HDROP');self.assertEqual(r['status'],'draft_input_dispatched_unverified')
        self.a.prepare_image_clipboard.assert_called_once();self.a.set_bitmap.assert_not_called();self.a.set_clipboard.assert_not_called();self.assertEqual(self.a.paste.call_count,2)
    def test_empty_gate(self):
        self.a.require_empty.side_effect=StageError('old draft')
        r=self.runit();self.assertEqual(r['status'],'stopped_before_paste');self.a.paste.assert_not_called()
    def test_loss_after_preview_stops_prompt(self):
        self.a.verify_preview.side_effect=StageError('attachments gone')
        r=self.runit();self.assertFalse(r.get('prompt_paste_intent',False));self.a.set_text.assert_not_called();self.a.paste.assert_called_once()
    def test_no_repeat_after_failed_preview(self):
        self.a.wait_for_prompt.side_effect=RuntimeError('timeout');self.runit()
        self.assertEqual(self.runit('b')['status'],'existing_attempt_no_repeat');self.a.paste.assert_called_once()

if __name__=='__main__':unittest.main()
