import unittest
from unittest.mock import Mock,patch
from pathlib import Path
import numpy as np
from PIL import Image
from attachment_check import upload_evidence
from generation_vision import grayscale,match
from send_evidence import anchored_cards,footer_scroll_point,wide_footer,norm
ROOT=Path(__file__).resolve().parent

def expected(count):return norm(f'本次任务共 {count} 张原始图片，仅处理本批，按顺序一图一结果，不拼图、不漏图、不重复。')
def actual():
    with patch('generation_vision.cv2',None):return _actual_numpy()

def _actual_numpy():
    a=np.array(Image.open(ROOT/'test_fixtures/send_clipped_v28.png').convert('RGB'));H,W=a.shape[:2];g=grayscale(a)
    y0=int(H*.55);m=match(g[y0:],np.array(Image.open(ROOT/'send_templates/toolbar.png').convert('L')),1)
    x,y,w,h=m[1];y+=y0
    z=match(g[y-18:y+h+18,x+w:],np.array(Image.open(ROOT/'send_templates/send.png').convert('L')),1)
    sx,sy,sw,sh=z[1];sx+=x+w;sy+=y-18
    c=anchored_cards(a,x,y,sx+sw,1)
    v={'cards':c,'scale':1,'footer_box':(x-5,y-105,sx+sw,y-8),'composer_rect':(x,c[0][1],sx+sw,sy+sh)}
    return a,v,m[0],z[0]

class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.a,cls.v,cls.toolbar,cls.send=actual()
    def test_real_current_before_send(self):
        self.assertGreater(self.toolbar,.99);self.assertGreater(self.send,.99)
        self.assertEqual(len(self.v['cards']),1)
        self.assertTrue(upload_evidence(self.a,self.v['cards'],1)['upload_ui_clear'])
        self.assertEqual(footer_scroll_point(self.v,self.a.shape),(984,844))
    def test_multiple_borders_rejected(self):
        a=self.a.copy();a[480:482,604:1124]=[160,190,225]
        self.assertEqual(anchored_cards(a,584,929,1655,1),[])
    def test_loading_real_crop_stays_blocked(self):
        a=np.array(Image.open(ROOT/'test_fixtures/upload_80pct_v23.png').convert('RGB'))
        c=anchored_cards(a,153,206,a.shape[1]-20,1)
        self.assertEqual(len(c),1);self.assertFalse(upload_evidence(a,c,1)['upload_ui_clear'])
    def test_footer_region_never_includes_cards(self):
        from send_evidence import footer_region
        l,t,r,b=footer_region(self.v)
        self.assertGreater(t,max(c[1]+c[3] for c in self.v['cards']))
        self.assertLessEqual(b,self.v['footer_box'][3])
    def test_wide_ocr_complete_exact_footer(self):
        o=Mock(return_value=([([], '其他提示词',.99),([],expected(1),.99)],0))
        self.assertEqual(wide_footer(self.a,self.v,1,o,expected),'expanded_composer_footer_ocr')
    def test_wide_ocr_incomplete_footer_rejected(self):
        o=Mock(return_value=([([],expected(1)[:-8],.99)],0))
        self.assertIsNone(wide_footer(self.a,self.v,1,o,expected))
    def test_wide_ocr_incorrect_count_rejected(self):
        o=Mock(return_value=([([],expected(2),.99)],0))
        self.assertIsNone(wide_footer(self.a,self.v,1,o,expected))
    def test_wide_ocr_footer_not_suffix_rejected(self):
        o=Mock(return_value=([([],expected(1),.99),([], '其他段落',.99)],0))
        self.assertIsNone(wide_footer(self.a,self.v,1,o,expected))
    def test_no_cards_no_scroll(self):
        self.assertIsNone(footer_scroll_point({**self.v,'cards':[]},self.a.shape))

if __name__=='__main__':unittest.main()
