import unittest
from PIL import Image,ImageDraw
from next_product import Card,shifted_target,tile_bytes
from batch_workflow import can_restart_grid

class Recheck(unittest.TestCase):
    def setUp(self):
        self.a=Card(0,80,172,146);self.b=Card(0,40,172,146)
        self.old=self.frame(self.a,False);self.new=self.frame(self.b,True)
        self.digest=tile_bytes(self.old,self.a)
    def frame(self,c,selected):
        im=Image.new('RGB',(375,334),'white');d=ImageDraw.Draw(im)
        d.rectangle((c.x,c.y,c.x+171,c.y+145),outline='red' if selected else '#aaaaaa',width=2)
        d.rectangle((c.x+50,c.y+20,c.x+95,c.y+130),fill='black')
        return im
    def test_shift(self):
        self.assertTrue(shifted_target(self.old,self.a,self.new,self.b,self.digest))
    def test_changed(self):
        self.new.putpixel((66,80),(255,255,255))
        self.assertFalse(shifted_target(self.old,self.a,self.new,self.b,self.digest))
    def test_duplicate(self):
        self.old.paste(self.old.crop((0,80,172,226)),(182,80))
        self.assertFalse(shifted_target(self.old,self.a,self.new,self.b,self.digest))
    def test_restart(self):
        pid='123456789'
        r=dict(product_id=pid,status='completed',index=1,image_job_id='saved',navigation_intent=True)
        prev=dict(stage='batch_workflow',status='stopped',marketplace_publish_clicked=False,limit=0,
            completed_count=1,products=[r],current_product_id=pid,error='下一商品红框与刚点击的位置不一致。')
        self.assertTrue(can_restart_grid(prev,{pid:r},0))
        self.assertFalse(can_restart_grid(prev,{},0))
        self.assertFalse(can_restart_grid(prev,{pid:r},1))
        r['status']='stopped'
        self.assertFalse(can_restart_grid(prev,{pid:r},0))
