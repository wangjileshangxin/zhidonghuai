"""Regression for native thumbnail fit -> center-fill after opening detail."""
import unittest
from PIL import Image,ImageDraw
from next_product import Card,tile_evidence

def original():
    im=Image.new('RGB',(165,146),'white')
    draw=ImageDraw.Draw(im)
    draw.rectangle((9,0,154,145), fill='#f5a363')
    for x,y,w,h in [(17,17,24,107),(62,30,33,91),(108,21,36,108)]:
        draw.rounded_rectangle((x,y,x+w,y+h),radius=6,fill='#26404e',outline='#11212a',width=2)
        for j in range(8):
            draw.line((x+2,y+10+j*9,x+w-2,y+8+j*9),fill='#5b7984',width=2)
    draw.rectangle((10,130,153,143),fill='#fdf7e9')
    draw.text((15,131),'PART 123 - TEST',fill='#353535')
    draw.rectangle((0,0,164,145),outline='#999999')
    return im

def center_fill(a,scale=.902,dx=-.5,dy=0,width=162,height=146):
    w,h=width*scale,height*scale
    x=(a.width-w)/2+dx;y=(a.height-h)/2+dy
    b=a.resize((width,height),box=(x,y,x+w,y+h))
    ImageDraw.Draw(b).rectangle((0,0,width-1,height-1),outline='#ff0000',width=2)
    return b

def compare(a,b):
    return tile_evidence(a,Card(0,0,*a.size),b,Card(0,0,*b.size))

class CenterFillTests(unittest.TestCase):
    def test_fit_to_fill_narrow_card(self):
        a=original();b=center_fill(a)
        r=compare(a,b)
        self.assertTrue(r['matched'],r)
        self.assertEqual(r['mode'],'aligned_center_fill')
        self.assertLessEqual(r['mean_difference'],4.0)
        self.assertLessEqual(r['large_difference_fraction'],.045)
    def test_reverse_fit(self):
        a=original();b=center_fill(a)
        self.assertTrue(compare(b,a)['matched'])
    def test_changed_product_not_match(self):
        a=original();b=center_fill(a)
        ImageDraw.Draw(b).rectangle((55,25,101,117),fill='#f5a363')
        self.assertFalse(compare(a,b)['matched'])
    def test_uniform_placeholders_not_match(self):
        a=Image.new('RGB',(165,146),'#eee');b=Image.new('RGB',(162,146),'#eee')
        self.assertFalse(compare(a,b)['matched'])
    def test_excessive_zoom_not_match(self):
        a=original();b=center_fill(a,scale=.68)
        self.assertFalse(compare(a,b)['matched'])
    def test_same_card_size_does_not_enable_new_zoom_gate(self):
        a=original();b=center_fill(a,width=165)
        self.assertFalse(compare(a,b)['matched'])
    def test_large_geometry_change_still_rejected(self):
        a=original();b=center_fill(a,width=132)
        self.assertFalse(compare(a,b)['matched'])

if __name__=='__main__':unittest.main()
