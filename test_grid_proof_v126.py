"""Recorded geometry, mock ERP and synthetic thumbnails only."""
import unittest
from unittest.mock import Mock,patch
from PIL import Image,ImageDraw
import test_grid_arrival_v124 as legacy
import test_grid_slots_v125 as previous
import next_product as nav
from next_product import Card

class ArrivalProof(unittest.TestCase):
    def setUp(self):
        self.f=f=legacy.GridArrival()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.before=legacy.gallery(4,interrupted=False)
        f.after=legacy.gallery(5,interrupted=False)
        f.plan=f.nav._snapshot(f.source)[0]
        self.raw=Card(860,0,162,129)

    def test_full_painted_edges_despite_short_observation(self):
        f=self.f
        original=nav._selection_for_plan
        def measured(im,plan):
            if im is f.after:return self.raw,[self.raw],False
            return original(im,plan)
        with patch.object(nav,'_selection_for_plan',side_effect=measured):
            intent=Mock()
            self.assertEqual(f.nav._click_next(f.source,f.plan,f.before,{f.pid},intent,lambda:False),f.nxt)
            f.source.mouse.click.assert_called_once_with(coords=(1086,345))
            intent.assert_called_once()
            self.assertEqual(f.nav.arrival_check['slot_mode'],'pair')
            self.assertEqual(f.nav.arrival_check['edge_bottom'],100)
            self.assertEqual(f.nav.plan(f.nxt).target,Card(0,229,162,146))
            self.assertTrue(f.nav.recover_arrival(f.checkpoint(),lambda:False))
            f.dest.mouse.click.assert_not_called()

    def test_previous_lost_gray_rim(self):
        f=self.f
        f.after=previous.changed()
        d=ImageDraw.Draw(f.after)
        d.rectangle((688,0,849,145),outline='white',width=2)
        self.assertIsNone(nav._resolve_slot(f.plan,f.before,f.after,self.raw,{}))
        result=f.nav.recover_arrival(f.checkpoint(),lambda:False)
        self.assertTrue(result)
        self.assertEqual(f.nav.arrival_check['slot_mode'],'pair')
        self.assertEqual(f.nav.plan(f.nxt).target,Card(0,229,162,146))

    def test_detail_and_banner_redraw(self):
        f=self.f
        d=ImageDraw.Draw(f.after)
        d.rectangle((862,3,1018,23),fill='#0e1662')
        photo=f.before.crop(f.plan.target.box).resize((110,110))
        detail=Image.new('RGB',(127,110),'white')
        detail.paste(photo,(8,0))
        check={}
        self.assertIsNone(f.nav._prove(f.dest,f.plan,f.before,f.after,self.raw,check))
        self.assertEqual(check['reason'],'detail_photo')
        for wrong in (Image.new('RGB',(127,110),'white'),f.before.crop(f.plan.selected.box)):
            f.nav._detail_photo=Mock(return_value=wrong)
            self.assertIsNone(f.nav._prove(f.dest,f.plan,f.before,f.after,self.raw,{}))
        f.nav._detail_photo=Mock(return_value=detail)
        self.assertTrue(f.nav._prove(f.dest,f.plan,f.before,f.after,self.raw,check))
        self.assertEqual(check['slot_mode'],'detail')

    def test_stop_if_successor_replaced(self):
        f=self.f
        ImageDraw.Draw(f.after).rectangle((8,241,150,360),fill='white')
        check={}
        selected,_=f.nav._prove(f.dest,f.plan,f.before,f.after,self.raw,check)
        self.assertTrue(check['slot_verified'])
        _,cards=nav.detect_cards(f.after)
        with self.assertRaises(nav.NavigationStopped):
            nav._registered_next(f.before,f.plan.target,f.after,selected,cards,0)
        f.dest.mouse.click.assert_not_called()

    def test_duplicate_and_wrong_location(self):
        f=self.f
        f.after.paste(f.before.crop(f.plan.target.box),(0,229))
        self.assertIsNone(f.nav._prove(f.dest,f.plan,f.before,f.after,self.raw,{}))
        self.assertIsNone(f.nav._prove(f.dest,f.plan,f.before,f.after,Card(344,0,162,146),{}))

    def test_read_inspected_sale_only(self):
        f=self.f
        def node(typ,h,aid=''):
            return dict(type='ZYing.UI.'+typ,hwnd=h,enabled=True,aid=aid,rect=(10,10,137,120))
        f.dest.nodes.return_value=(dict(aid=f.nxt,hwnd=40),[node('EPic',10,'epic'),node('EImage',11),node('EImage',12)],node('ELayerScroll',15))
        f.dest.g.GetParent.return_value=10
        f.nav._grab=Mock(return_value=f.after)
        self.assertIs(f.nav._detail_photo(f.dest),f.after)
        f.dest.sale_hwnd=45
        self.assertIsNone(f.nav._detail_photo(f.dest))
        f.nav._grab.assert_called_once()

    def test_fresh_scan_from_first_to_seventh(self):
        f=self.f
        pages=[legacy.gallery(i,interrupted=False) for i in range(7)]
        products=[Mock(h=55,pid=66,product_id=str(100000001+i),sale_hwnd=40+i,g=f.source.g) for i in range(7)]
        f.nav._read=Mock(side_effect=lambda e:(f.grid,pages[products.index(e)]))
        original=nav._selection_for_plan
        def measured(im,plan):
            if im is pages[5]:return self.raw,[self.raw],False
            return original(im,plan)
        seen=set()
        with patch.object(nav,'_selection_for_plan',side_effect=measured):
            for i,source in enumerate(products[:-1]):
                seen.add(source.product_id)
                plan,frame=f.nav._snapshot(source)
                intent=Mock()
                with patch('copy_native_v39.ERP',return_value=products[i+1]):
                    result=f.nav._click_next(source,plan,frame,seen,intent,lambda:False)
                self.assertEqual(result,products[i+1].product_id)
                self.assertEqual(f.nav.arrival_check['gate'],'verified')
                intent.assert_called_once()
                source.mouse.click.assert_called_once()
            products[5].mouse.click.assert_called_once_with(coords=(226,574))
            products[6].mouse.click.assert_not_called()
