import unittest
from pathlib import Path
from PIL import Image
from image_saved_recovery import matching_slot
ROOT=Path(__file__).parent/'test_fixtures'

class GeometryTests(unittest.TestCase):
    def setUp(self):
        self.source=Image.open(ROOT/'recovery_actual_third_v70.png').convert('RGB')
        self.slot=Image.open(ROOT/'recovery_slot_2.png').convert('RGB')
        self.narrow=self.slot.resize((113,110),Image.Resampling.LANCZOS)
    def test_actual_photo_and_original_erp_screenshot_match(self):
        r=matching_slot(self.slot,self.source,(127,110))
        self.assertLessEqual(r['mean'],9);self.assertLessEqual(r['large_fraction'],.08)
    def test_real_photo_narrow_display_can_be_restored(self):
        without=matching_slot(self.narrow,self.source)
        r=matching_slot(self.narrow,self.source,(127,110))
        self.assertGreater(without['mean'],9)
        self.assertEqual(r['geometry'],'original_slot_geometry')
        self.assertLessEqual(r['mean'],9);self.assertLessEqual(r['large_fraction'],.08)
    def test_wrong_product_rejected_even_after_resize(self):
        other=Image.open(ROOT/'recovery_source_0.png')
        r=matching_slot(self.narrow,other,(127,110))
        self.assertTrue(r is None or r['mean']>9 or r['large_fraction']>.08)
    def test_reference_does_not_allow_unbounded_scaling(self):
        bad=self.slot.resize((70,110))
        r=matching_slot(bad,self.source,(127,110))
        self.assertTrue(r is None or r['mean']>9 or r['large_fraction']>.08)

if __name__=='__main__':unittest.main()
