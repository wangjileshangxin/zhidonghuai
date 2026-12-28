import unittest
from unittest.mock import Mock
from PIL import Image
from erp_hover import HoverParking,caption_points,PointerHeld
from task03_capture import checked_grab,RegionObstructed

class SimWin:
    def __init__(self):
        self.cursor=(300,330);self.root=1;self.active=1;self.popup=True
        self.enabled=True;self.moves=[];self.cover_caption=False
        self.window=(-8,-8,1928,1088);self.client=(0,30,1920,1080)
        self.target_rect=(600,100,800,180)
    def IsWindowEnabled(self,h):return self.enabled
    def GetForegroundWindow(self):return self.active
    def GetWindowRect(self,h):return self.window if h==1 else self.target_rect
    def GetClientRect(self,h):return (0,0,1920,1050)
    def ClientToScreen(self,h,p):return (p[0],p[1]+30)
    def GetCursorPos(self):return self.cursor
    def SetCursorPos(self,p):self.moves.append(p);self.cursor=p
    def WindowFromPoint(self,p):
        if p[1]<30:return 99 if self.cover_caption else 1
        if 600<=p[0]<800 and 100<=p[1]<180:return 99 if self.popup else 2
        return 3
    def IsWindow(self,h):return h in (1,2,3,99)
    def IsWindowVisible(self,h):return True
    def IsChild(self,a,b):return False
    def GetWindowText(self,h):return 'simulated'
    def GetClassName(self,h):return 'simulated'
    def GetParent(self,h):return 1 if h==2 else 0

class ParkingTests(unittest.TestCase):
    def setUp(self):
        self.g=SimWin()
        self.guard=Mock()
        self.sleep=Mock(side_effect=lambda _:setattr(self.g,'popup',False) if self.g.moves else None)
        self.p=HoverParking(self.g,1,self.guard,held=lambda:False,sleep=self.sleep)
    def test_verified_titlebar_only(self):
        self.assertEqual(self.p.park('start'),'parked')
        point=self.g.moves[0]
        self.assertLess(point[1],30)
        self.assertEqual(self.g.WindowFromPoint(point),1)
        self.assertFalse(self.g.popup)
        self.assertEqual(self.p.snapshot()['move_count'],1)
        self.assertEqual(self.p.park('read'),'already_parked')
        self.assertEqual(len(self.g.moves),1)
    def test_blocked_caption_no_move(self):
        self.g.cover_caption=True
        self.assertEqual(self.p.park(),'no_exposed_caption_point')
        self.assertFalse(self.g.moves)
    def test_foreign_foreground_never_moved(self):
        self.g.active=99
        self.assertEqual(self.p.park(),'not_main_foreground')
        self.assertFalse(self.g.moves)
    def test_disabled_root_never_moved(self):
        self.g.enabled=False
        self.assertEqual(self.p.park(),'not_main_foreground')
        self.assertFalse(self.g.moves)
    def test_mouse_button_held_never_drags(self):
        self.p.held=lambda:True
        with self.assertRaises(PointerHeld):self.p.park()
        self.assertFalse(self.g.moves)
    def test_live_geometry_changed_never_move(self):
        geo=self.p.geometry()
        self.p.geometry=Mock(side_effect=[geo,((10,10,1900,1000),geo[1])])
        self.assertEqual(self.p.park(),'caption_changed')
        self.assertFalse(self.g.moves)
    def test_user_moves_again_do_not_fight(self):
        self.p.sleep=lambda _:setattr(self.g,'cursor',(350,350))
        self.assertEqual(self.p.park(),'pointer_moved_again')
        self.assertEqual(len(self.g.moves),1)
    def test_borderless_window_no_guess(self):
        self.assertFalse(caption_points((0,0,1920,1080),(0,0,1920,1080)))
    def test_secondary_monitor_negative_coordinates(self):
        pts=caption_points((-1920,0,0,1080),(-1912,32,-8,1072))
        self.assertTrue(pts);self.assertTrue(all(-1920<x<0 and 0<y<32 for x,y in pts))
    def test_capture_recovers_after_hover_leaves(self):
        n={'hwnd':2,'rect':list(self.g.target_rect)};r={}
        grab=Mock(side_effect=lambda box:Image.new('RGB',(box[2]-box[0],box[3]-box[1])))
        out=checked_grab(self.g,n,n['rect'],self.guard,grab,r,'field',attempts=3,
                         sleep=lambda _:None,on_obstructed=lambda:self.p.park('covered'))
        self.assertEqual(out.size,(200,80));self.assertEqual(grab.call_count,1)
        self.assertEqual(len(r['capture_obstructions']),1);self.assertEqual(len(self.g.moves),1)
    def test_real_overlay_still_stops_without_capture(self):
        self.g.cover_caption=True
        n={'hwnd':2,'rect':list(self.g.target_rect)}
        grab=Mock()
        with self.assertRaises(RegionObstructed):
            checked_grab(self.g,n,n['rect'],self.guard,grab,{},'field',attempts=3,
                         sleep=lambda _:None,on_obstructed=lambda:self.p.park('covered'))
        grab.assert_not_called();self.assertFalse(self.g.moves)
    def test_moved_target_not_reused_after_hover(self):
        n={'hwnd':2,'rect':list(self.g.target_rect)}
        def recover():
            self.p.park('covered');self.g.target_rect=(610,100,810,180)
        with self.assertRaisesRegex(RuntimeError,'控件位置'):
            checked_grab(self.g,n,n['rect'],self.guard,Mock(),{},'field',attempts=3,sleep=lambda _:None,on_obstructed=recover)

if __name__=='__main__':unittest.main()
