"""Current image footer proof: exact native fragments or bounded visual OCR."""
import sys,types,unittest
from unittest.mock import Mock,patch
from pathlib import Path
from PIL import Image
import numpy as np
from fixed_dialogs import _footer_matches,_footer_crop,_ocr_footer_entries,verify_visible_reply
from generation_watch import inspect_frame
from test_fixed_send_v61 import TOKEN

ROOT=Path(__file__).resolve().parent
FRAME=np.asarray(Image.open(ROOT/'test_fixtures/gallery_idle_v65.png').convert('RGB')).copy()
INFO=inspect_frame(FRAME,3,ROOT/'generation_templates',force_marker=True)
LABEL='本批完成：'
BOX=(590,656,882,676)
LEFT=(590,656,670,676);RIGHT=(678,656,882,676)
WRONG='b'*20

def node(text,box,document=True):
    p=Mock();p.element_info.control_type='Document' if document else 'Pane';p.element_info.handle=1
    n=Mock();n.is_visible.return_value=True;n.element_info.name=text;n.parent.return_value=p
    n.rectangle.return_value=types.SimpleNamespace(left=box[0],top=box[1],right=box[2],bottom=box[3])
    return n

def desktop(nodes):
    d=Mock();d.return_value.window.return_value.wrapper_object.return_value.descendants.return_value=nodes
    return patch.dict(sys.modules,{'pywinauto':types.SimpleNamespace(Desktop=d)})

def ocr_output(entries,scale=2):
    _,(x,y)=_footer_crop(FRAME,INFO)
    def poly(rect):
        l,t,r,b=rect;return [[(l-x)*scale,(t-y)*scale],[(r-x)*scale,(t-y)*scale],[(r-x)*scale,(b-y)*scale],[(l-x)*scale,(b-y)*scale]]
    return ([(poly(rect),text,score) for text,rect,score in entries],0)

class FooterReadTests(unittest.TestCase):
    def setUp(self):
        self.ob=Mock();self.ob.h=1
    def test_native_whole_text(self):
        with desktop([node(LABEL+' '+TOKEN,BOX)]),patch('adaptive_wait.get_ocr_engine') as engine:
            self.assertTrue(verify_visible_reply(self.ob,TOKEN,INFO,(0,0),FRAME))
            self.assertEqual(self.ob.last_turn_proof['method'],'uia_footer')
            engine.assert_not_called()
    def test_native_label_and_token_separate(self):
        with desktop([node(LABEL,LEFT),node(TOKEN,RIGHT)]):
            self.assertTrue(verify_visible_reply(self.ob,TOKEN,INFO,(0,0)))
            self.assertEqual(self.ob.last_turn_proof['method'],'uia_footer')
    def test_native_split_hex_fragments(self):
        entries=[(LABEL,LEFT),(TOKEN[:10],(678,656,780,676)),(TOKEN[10:],(781,656,882,676))]
        self.assertEqual(len(_footer_matches(entries,INFO,(0,0),TOKEN)),1)
    def test_wrong_or_spaced_far_or_different_row_not_joined(self):
        for entries in ([(LABEL,LEFT),(WRONG,RIGHT)],[(LABEL,LEFT),(TOKEN,(900,656,1100,676))],[(LABEL,LEFT),(TOKEN,(678,630,882,649))],[(LABEL,LEFT),(TOKEN,(678,760,882,780))]):
            self.assertFalse(_footer_matches(entries,INFO,(0,0),TOKEN))
    def test_exact_native_wrong_token_blocks_ocr(self):
        with desktop([node(LABEL+WRONG,BOX)]),patch('adaptive_wait.get_ocr_engine') as engine:
            with self.assertRaises(ValueError):verify_visible_reply(self.ob,TOKEN,INFO,(0,0),FRAME)
            engine.assert_not_called()
    def test_multiple_visible_matching_lines_are_ambiguous(self):
        with desktop([node(LABEL+TOKEN,BOX),node(LABEL+TOKEN,(590,615,882,635))]):
            with self.assertRaises(ValueError):verify_visible_reply(self.ob,TOKEN,INFO,(0,0),FRAME)
    def test_duplicate_wrappers_same_physical_line_allowed(self):
        entries=[(LABEL+TOKEN,BOX),(LABEL,LEFT),(TOKEN,RIGHT)]
        self.assertEqual(len(_footer_matches(entries,INFO,(0,0),TOKEN)),1)
    def test_token_prefix_of_longer_token_rejected(self):
        entries=[(LABEL,LEFT),(TOKEN,RIGHT),('a',(884,656,893,676))]
        self.assertFalse(_footer_matches(entries,INFO,(0,0),TOKEN))
    def test_ocr_exact_current_footer_and_cache(self):
        ocr=Mock(return_value=ocr_output([(LABEL,LEFT,.99),(TOKEN,RIGHT,.99)]))
        with desktop([]),patch('adaptive_wait.get_ocr_engine',return_value=ocr):
            self.assertTrue(verify_visible_reply(self.ob,TOKEN,INFO,(0,0),FRAME))
            self.assertEqual(self.ob.last_turn_proof['method'],'ocr_exact_footer')
            self.assertTrue(verify_visible_reply(self.ob,TOKEN,INFO,(0,0),FRAME))
            self.assertEqual(self.ob.last_turn_proof['method'],'ocr_exact_cached')
            self.assertEqual(ocr.call_count,1)
            changed=FRAME.copy();changed[660,800]=0
            self.assertTrue(verify_visible_reply(self.ob,TOKEN,INFO,(0,0),changed))
            self.assertEqual(ocr.call_count,2)
    def test_ocr_wrong_token_never_accept(self):
        ocr=Mock(return_value=ocr_output([(LABEL+WRONG,BOX,.99)]))
        with desktop([]),patch('adaptive_wait.get_ocr_engine',return_value=ocr):
            with self.assertRaises(ValueError):verify_visible_reply(self.ob,TOKEN,INFO,(0,0),FRAME)
    def test_ocr_low_confidence_never_accept(self):
        ocr=Mock(side_effect=[ocr_output([(LABEL+TOKEN,BOX,.80)],2),ocr_output([(LABEL+TOKEN,BOX,.85)],3)])
        with desktop([]),patch('adaptive_wait.get_ocr_engine',return_value=ocr):
            with self.assertRaises(ValueError):verify_visible_reply(self.ob,TOKEN,INFO,(0,0),FRAME)
    def test_ocr_second_scale_after_empty(self):
        ocr=Mock(side_effect=[([],0),ocr_output([(LABEL+TOKEN,BOX,.99)],3)])
        with desktop([]),patch('adaptive_wait.get_ocr_engine',return_value=ocr):
            self.assertTrue(verify_visible_reply(self.ob,TOKEN,INFO,(0,0),FRAME))
            self.assertEqual(self.ob.last_turn_proof['ocr_scale'],3)
    def test_uia_outside_document_not_accepted(self):
        with desktop([node(LABEL+TOKEN,BOX,document=False)]):
            with self.assertRaises(ValueError):verify_visible_reply(self.ob,TOKEN,INFO,(0,0))
    def test_crop_contains_actual_token_location_and_excludes_sidebar(self):
        c,(x,y)=_footer_crop(FRAME,INFO)
        self.assertTrue(x<=BOX[0] and x+c.shape[1]>=BOX[2])
        self.assertTrue(y<=BOX[1] and y+c.shape[0]>=BOX[3])
        self.assertGreater(x,550);self.assertLess(y+c.shape[0],720)
    def test_ocr_unavailable_safe_stop(self):
        with desktop([]),patch('adaptive_wait.get_ocr_engine',side_effect=ImportError):
            with self.assertRaises(ValueError):verify_visible_reply(self.ob,TOKEN,INFO,(0,0),FRAME)
            self.assertEqual(self.ob.last_turn_proof['ocr_error'],'ImportError')

if __name__=='__main__':unittest.main()
