"""Regression replay of the user's actual loading/finished Doubao composer screenshots."""
import unittest
from unittest.mock import Mock,patch
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw
from attachment_check import inspect_attachments,upload_evidence,progress_ring
from auto_draft import AutoAdapter,execute
import test_attachment_v21 as attachment_fixture
import test_image_stage as image_fixture
ROOT=Path(__file__).resolve().parent/'test_fixtures'
STATES={
 'loading':('upload_80pct_v23.png',(153,159,199,24),(153,206,328,27)),
 'clear':('upload_complete_v23.png',(74,166,199,24),(74,212,328,27)),
 'empty':('empty_composer.png',(32,48,199,24),(32,95,328,27))
}
def state(name,scale=1):
    file,p,t=STATES[name];im=Image.open(ROOT/file).convert('RGB')
    if scale!=1:
        im=im.resize(tuple(round(v*scale) for v in im.size),Image.Resampling.BICUBIC)
        p=tuple(round(v*scale) for v in p);t=tuple(round(v*scale) for v in t)
    rgb=np.array(im);cards=inspect_attachments(rgb,p,t)
    return rgb,{'placeholder_rect':p,'toolbar_rect':t},cards
def result(name,scale=1):
    rgb,g,cards=state(name,scale)
    return upload_evidence(rgb,cards,1)
class ReplayTests(unittest.TestCase):
    def test_actual_80_percent(self):
        r=result('loading')
        self.assertEqual(r['visible_thumbnail_count'],1)
        self.assertEqual(r['loading_thumbnail_count'],1)
        self.assertTrue(r['attachment_preview_verified'])
        self.assertFalse(r['upload_ui_clear']);self.assertEqual(r['upload_ui_state'],'uploading')
    def test_actual_complete(self):
        r=result('clear')
        self.assertEqual(r['visible_thumbnail_count'],1)
        self.assertTrue(r['upload_ui_clear']);self.assertEqual(r['loading_thumbnail_count'],0)
        self.assertFalse(r['upload_completion_verified'])
    def test_actual_empty(self):
        r=result('empty')
        self.assertFalse(r['upload_ui_clear']);self.assertEqual(r['upload_ui_state'],'awaiting_preview')
    def test_scaled_real_ring(self):
        for scale in (.85,1.25,1.5):
            with self.subTest(scale=scale):
                rgb,g,cards=state('loading',scale)
                self.assertEqual(len(cards),1)
                self.assertFalse(upload_evidence(rgb,cards,1)['upload_ui_clear'])
                self.assertEqual(upload_evidence(rgb,cards,1)['loading_thumbnail_count'],1)
    def test_scaled_real_complete(self):
        for scale in (.85,1.25,1.5):
            with self.subTest(scale=scale):
                self.assertTrue(result('clear',scale)['upload_ui_clear'])
    def test_old_six_completed(self):
        rgb=attachment_fixture.page_with_cards(6);cards=inspect_attachments(rgb,attachment_fixture.PreviewTests.p,attachment_fixture.PreviewTests.t)
        self.assertTrue(upload_evidence(rgb,cards,6)['upload_ui_clear'])
    def test_mixed_batch(self):
        a,_,a_cards=state('clear');b,_,b_cards=state('loading')
        ac=a_cards[0];bc=b_cards[0];ax,ay,aw,ah=ac;bx,by,bw,bh=bc
        # Test two independent thumbnails (actual screenshot card crops).
        rgb=np.full((100,170,3),255,dtype=np.uint8)
        rgb[10:10+ah,10:10+aw]=a[ay:ay+ah,ax:ax+aw]
        rgb[10:10+bh,80:80+bw]=b[by:by+bh,bx:bx+bw]
        r=upload_evidence(rgb,[(10,10,aw,ah),(80,10,bw,bh)],2)
        self.assertEqual(r['loading_thumbnail_count'],1);self.assertFalse(r['upload_ui_clear'])
    def test_unknown_tile(self):
        self.assertEqual(progress_ring(np.zeros((30,30,3),dtype=np.uint8),(1,1,5,5))['state'],'unknown')
    def test_gray_track_without_bright_arc(self):
        # Synthetic small/early percentage: drawn on a dark thumbnail, full gray
        # ring and only a short white arc. Tests logic, not a claimed real UI.
        im=Image.new('RGB',(80,80),(45,45,45));d=ImageDraw.Draw(im)
        d.ellipse((18,18,62,62),outline=(150,150,150),width=2)
        d.arc((18,18,62,62),270,300,fill='white',width=2)
        self.assertEqual(progress_ring(np.asarray(im),(10,10,60,60))['state'],'progress_visible')

class TimingTests(unittest.TestCase):
    def setUp(self):
        self.a=Mock();self.a.h=1;self.a.target={'hwnd':1};self.a.select.return_value=self.a.target
        self.a.g.GetForegroundWindow.return_value=1;self.a.g.IsIconic.return_value=False;self.t=0
        self.cache={n:state(n) for n in STATES}
    def run_wait(self,sequence,timeout=25,upload_timeout=120):
        def sleep(s):self.t+=s
        def preflight(**kw):
            name=sequence(self.t);rgb,g,cs=self.cache[name]
            self.a.last_composer_frame=rgb;self.a.last_composer_geometry=g;self.a.cards.return_value=cs
            return (600,800),{'placeholder_score':.99}
        self.a.preflight.side_effect=preflight
        with patch('auto_draft.time.monotonic',side_effect=lambda:self.t),patch('auto_draft.time.sleep',side_effect=sleep):
            return AutoAdapter.wait_for_prompt(self.a,1,timeout=timeout,upload_timeout=upload_timeout)
    def test_no_8_second_fail(self):
        _,v=self.run_wait(lambda t:'empty' if t<12 else 'loading' if t<16 else 'clear')
        self.assertTrue(v['upload_ui_clear']);self.assertGreaterEqual(self.t,17);self.assertLess(self.t,19)
        self.assertTrue(any(o.get('upload_ui_state')=='uploading' for o in self.a.attachment_observations))
    def test_loading_extends_initial_budget(self):
        _,v=self.run_wait(lambda t:'empty' if t<2 else 'loading' if t<10 else 'clear',timeout=5,upload_timeout=20)
        self.assertTrue(v['upload_ui_clear']);self.assertGreaterEqual(self.t,11);self.assertLess(self.t,13)
    def test_stable_loading_never_qualifies(self):
        with self.assertRaisesRegex(RuntimeError,'已出现缩略图'):
            self.run_wait(lambda t:'loading',timeout=3,upload_timeout=6)
        self.assertGreaterEqual(self.t,6);self.assertLess(self.t,7)
    def test_transient_clear_must_stabilize(self):
        _,v=self.run_wait(lambda t:'clear' if t<.5 or t>=3 else 'loading',timeout=5,upload_timeout=8)
        self.assertTrue(v['upload_ui_clear']);self.assertGreaterEqual(self.t,4);self.assertLess(self.t,5)
    def test_before_prompt_recheck(self):
        rgb,g,cs=self.cache['loading'];self.a.last_composer_frame=rgb;self.a.cards.return_value=cs
        with self.assertRaisesRegex(Exception,'仍在上传'):
            AutoAdapter.verify_preview(self.a,1)
    def test_clear_recheck_ok(self):
        rgb,g,cs=self.cache['clear'];self.a.last_composer_frame=rgb;self.a.cards.return_value=cs
        self.assertTrue(AutoAdapter.verify_preview(self.a,1)['upload_ui_clear'])

class IntegratedGate(unittest.TestCase):
    def test_attachment_count_only_does_not_paste_prompt(self):
        f=image_fixture.ImageStageTests();f.setUp()
        try:
            a=Mock();a.preflight.return_value=((600,800),{'placeholder_score':.99});a.empty_address.return_value=True;a.prepare_image_clipboard.side_effect=lambda c,p:{'source':'windows_shell_ole','paths':tuple(p),'formats':['CF_HDROP','Shell IDList Array'],'sequence':101};a.focus_for_paste.return_value={'method':'visible_text_caret'}
            a.wait_for_prompt.return_value=((600,800),{'attachment_preview_verified':True,'visible_thumbnail_count':f.ctx['count'],'upload_ui_clear':False})
            r=execute(f.root,f.ctx['job'].name,'loading',lambda root:a,auto_send=True)
            self.assertFalse(r.get('prompt_paste_intent',False));a.set_text.assert_not_called();a.paste.assert_called_once()
        finally:f.tearDown()
