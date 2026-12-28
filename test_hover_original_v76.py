import unittest
from unittest.mock import Mock
from PIL import Image,ImageDraw
from task03abc import thumbnail_same_with_hover_overlay
from erp_hover import HoverParking,PointerHeld

class HoverOutline(unittest.TestCase):
 def setUp(self):self.base=Image.new('RGB',(113,110),(96,100,105))
 def test_same(self):self.assertTrue(thumbnail_same_with_hover_overlay(self.base,self.base.copy()))
 def test_thin_rectangular_zoom_outline(self):
  edited=self.base.copy();p=ImageDraw.Draw(edited)
  for x in range(33,80,2):p.point((x,32),fill='white');p.point((x,78),fill='white')
  for y in range(32,79,2):p.point((33,y),fill='white');p.point((80,y),fill='white')
  self.assertTrue(thumbnail_same_with_hover_overlay(self.base,edited))
 def test_changed_product_is_rejected(self):
  edited=self.base.copy();ImageDraw.Draw(edited).rectangle((39,38,70,71),fill='white')
  self.assertFalse(thumbnail_same_with_hover_overlay(self.base,edited))
 def test_scattered_changes_not_a_hover_outline(self):
  edited=self.base.copy()
  for i in range(30):edited.putpixel((30+i,30+(i*7)%44),(255,255,255))
  self.assertFalse(thumbnail_same_with_hover_overlay(self.base,edited))
 def test_size_changed_rejected(self):self.assertFalse(thumbnail_same_with_hover_overlay(self.base,Image.new('RGB',(112,110))))

class Window:
 def __init__(self):self.rects={1:(0,0,1500,900),2:(100,100,1400,220),3:(100,100,210,220),4:(220,100,330,220)};self.cursor=(140,150);self.moves=[];self.cover=False;self.same=True
 def GetWindowRect(self,h):return self.rects[h]
 def GetParent(self,h):return 2 if h in (3,4) else 1
 def IsWindow(self,h):return h in self.rects
 def IsWindowVisible(self,h):return True
 def IsWindowEnabled(self,h):return True
 def IsChild(self,a,b):return self.same and a==1 and b==2
 def WindowFromPoint(self,p):return 99 if self.cover else 2
 def GetCursorPos(self):return self.cursor
 def SetCursorPos(self,p):self.cursor=p;self.moves.append(p)
class EmptyParking(unittest.TestCase):
 def setUp(self):
  self.g=Window();self.p=HoverParking(self.g,1,Mock(),held=lambda:False,sleep=lambda _:None)
  self.container={'hwnd':2,'rect':list(self.g.rects[2])};self.slots=[{'hwnd':x,'rect':list(self.g.rects[x])} for x in (3,4)]
 def test_moves_only_to_empty_owning_container(self):
  self.assertEqual(self.p.park_after_slots(self.container,self.slots),'parked_empty_area')
  self.assertGreater(self.g.cursor[0],self.g.rects[4][2]);self.assertLess(self.g.cursor[0],self.g.rects[2][2])
 def test_foreign_overlay_blocks_movement(self):
  self.g.cover=True;self.assertEqual(self.p.park_after_slots(self.container,self.slots),'empty_area_covered');self.assertFalse(self.g.moves)
 def test_wrong_parent_rejected(self):
  self.g.same=False;self.assertEqual(self.p.park_after_slots(self.container,self.slots),'empty_area_identity_unverified');self.assertFalse(self.g.moves)
 def test_held_button_no_drag(self):
  self.p.held=lambda:True
  with self.assertRaises(PointerHeld):self.p.park_after_slots(self.container,self.slots)
  self.assertFalse(self.g.moves)
 def test_changed_slot_never_move(self):
  self.g.rects[3]=(105,100,215,220);self.assertEqual(self.p.park_after_slots(self.container,self.slots),'empty_area_slot_changed');self.assertFalse(self.g.moves)
class BatchResume(unittest.TestCase):
 def test_next_product_resumes_without_repeating_first(self):
  import tempfile
  from pathlib import Path
  from core import write_json
  from batch_workflow import run_batch
  from test_batch_v56 import FakeOps,PIDS
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);ops=FakeOps(root);ops.idx=1
   ops.resume_current=lambda pid,total,target,completed,plan,stop:(pid,total)
   before={'stage':'batch_workflow','run_id':'b'*32,'status':'stopped','limit':2,'list_total':3,'target_count':2,
    'first_product_id':PIDS[0],'completed_count':1,
    'products':[{'product_id':PIDS[0],'index':1,'status':'completed','image':'reused','copy':'reused','next_product_id':PIDS[1],'navigation_intent':True,'navigation_verified':True},
                {'product_id':PIDS[1],'index':2,'status':'stopped','image':'pending','copy':'pending','plan':{}}]}
   write_json(root/'data/batch_workflow_result.json',before)
   r=run_batch(root,'a'*32,2,ops=ops,stop=lambda:False)
   self.assertEqual(r['status'],'completed');self.assertEqual(r['completed_count'],2)
   self.assertNotIn('start',ops.log);self.assertNotIn(('image',PIDS[0]),ops.log);self.assertIn(('image',PIDS[1]),ops.log)

if __name__=='__main__':unittest.main()
