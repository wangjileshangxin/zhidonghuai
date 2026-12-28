import unittest,json
from PIL import Image,ImageDraw
from erp_return import orange_border,assess_slots,confirm_added,prepare,publish
from image_stage import StageError
import test_erp_return as fixtures

def photo(orange=False):return dict(state='image_candidate',reference_difference=30,orange_border=orange)
def empty(diff=0.2):return dict(state='placeholder',reference_difference=diff,orange_border=False)
class Slots(unittest.TestCase):
    def test_initial(self):self.assertEqual(assess_slots([photo()]*6+[empty()],6),'ready_to_add')
    def test_existing(self):self.assertEqual(assess_slots([photo()]*6+[photo(True)]*6+[empty()],6),'addition_count_observed')
    def test_partial(self):self.assertEqual(assess_slots([photo()]*6+[photo(True)]*2+[empty()],6),'count_or_markers_mismatch')
    def test_unmarked_extra(self):self.assertEqual(assess_slots([photo()]*12+[empty()],6),'count_or_markers_mismatch')
    def test_existing_local_original(self):self.assertEqual(assess_slots([photo(True)]+[photo()]*5+[empty()],6),'count_or_markers_mismatch')
    def test_uncertain_slot(self):
        with self.assertRaises(StageError):assess_slots([photo()]*6+[empty(6)],6)
    def test_extra_placeholder(self):
        with self.assertRaises(StageError):assess_slots([photo()]*6+[empty(),empty()],6)
    def test_missing_placeholder(self):
        with self.assertRaises(StageError):assess_slots([photo()]*6,6)
    def test_border(self):
        im=Image.new('RGB',(127,110),'white');ImageDraw.Draw(im).rectangle((0,0,126,109),outline='#df892e');self.assertTrue(orange_border(im));json.dumps({'orange':orange_border(im)})
    def test_orange_product(self):
        im=Image.new('RGB',(127,110),'white');ImageDraw.Draw(im).rectangle((15,15,110,95),fill='#df892e');self.assertFalse(orange_border(im))
    def test_three_edges(self):
        im=Image.new('RGB',(127,110),'white');d=ImageDraw.Draw(im);d.line((0,0,0,109),fill='#df892e');d.line((126,0,126,109),fill='#df892e');d.line((0,0,126,0),fill='#df892e');self.assertTrue(orange_border(im))
class ConfirmExisting(unittest.TestCase):
    def test_confirm(self):
        f=fixtures.ReturnTests();f.setUp()
        try:
            r=prepare(f.c,f.paths);publish(f.c,{**r,'status':'existing_additions_observed'});a=confirm_added(f.c,3);self.assertTrue(a['operator_added_confirmed']);self.assertFalse(a['upload_dispatched']);self.assertFalse(a['save_clicked'])
        finally:f.tearDown()
