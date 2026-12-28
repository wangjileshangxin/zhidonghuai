import unittest
from pathlib import Path
from PIL import Image,ImageDraw
from image_saved_recovery import matching_slot

FIX=Path(__file__).parent/'test_fixtures'
class ActualNarrow(unittest.TestCase):
    def setUp(self):
        self.slot=Image.open(FIX/'recovery_actual_narrow_v71.png').convert('RGB')
        self.correct=Image.open(FIX/'recovery_actual_third_v70.png').convert('RGB')
    def test_actual_photo_and_current_narrow_screenshot(self):
        s=matching_slot(self.slot,self.correct,(127,110))
        self.assertEqual(s['geometry'],'centered_cover')
        self.assertLessEqual(s['mean'],9)
        self.assertLessEqual(s['large_fraction'],.08)
    def test_two_other_generated_images_remain_different(self):
        for i in (0,1):
            with self.subTest(index=i):
                other=Image.open(FIX/f'recovery_source_{i}.png')
                s=matching_slot(self.slot,other,(127,110))
                self.assertTrue(s is None or s['mean']>9 or s['large_fraction']>.08)
    def test_wrong_order_and_blank_do_not_match(self):
        for source in (Image.new('RGB',(512,512),'white'),Image.open(FIX/'recovery_source_1.png')):
            s=matching_slot(self.slot,source,(127,110))
            self.assertTrue(s is None or s['mean']>9 or s['large_fraction']>.08)
    def test_distinct_rearrangement_is_rejected(self):
        changed=self.correct.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        s=matching_slot(self.slot,changed,(127,110))
        self.assertTrue(s is None or s['mean']>9 or s['large_fraction']>.08)

if __name__=='__main__':unittest.main()
