"""Offline gallery regressions. Do not operate a live ERP."""
import unittest
from unittest.mock import Mock
from PIL import ImageDraw
import next_product as nav
import test_grid_arrival_v124 as legacy
from next_product import Card,detect_cards,tile_bytes

def changed(shift=0,*,inset=(0,0,0,17),cols=6,active=None):
    i=cols-1 if active is None else active
    image=legacy.gallery(i,shift=shift,cols=cols,interrupted=False)
    if shift:return image
    x=i*172
    l,t,r,b=inset
    d=ImageDraw.Draw(image)
    d.rectangle((x,0,x+161,145),outline='white',width=2)
    d.rectangle((x+l,t,x+161-r,145-b),outline='red',width=2)
    return image

class SlotArrival(unittest.TestCase):
    def setUp(self):
        self.f=f=legacy.GridArrival()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.before=legacy.gallery(4,interrupted=False)
        f.plan=f.nav._snapshot(f.source)[0]
        f.after=changed()

    def test_shortened_border_and_real_scroll(self):
        f=self.f
        for dy in [0,-17]:
            with self.subTest(dy=dy):
                f.after=changed(dy)
                raw=detect_cards(f.after)[0]
                self.assertEqual(raw,Card(860,0,162,129))
                self.assertNotEqual(tile_bytes(f.after,raw),f.plan.target_hash)
                ck=f.checkpoint()
                ck.update(arrival_pending=True,arrival_check=dict(gate='resume_position',candidate_product_id=f.nxt))
                result=f.nav.recover_arrival(ck,lambda:False)
                self.assertTrue(result,f.nav.arrival_check)
                self.assertEqual(result[0],f.nxt)
                self.assertEqual(f.nav.arrival_check['offset_y'],dy)
                self.assertTrue(f.nav.arrival_check['slot_verified'])
                ck['products'][-1].update(navigation_verified=True,next_product_id=f.nxt,arrival_hash=result[1])
                self.assertIsNone(f.nav.resume_boundary(ck,lambda:False))
                p=f.nav.plan(f.nxt)
                self.assertEqual(p.selected,Card(860,0,162,146+dy))
                self.assertEqual(p.target,Card(0,229+dy,162,146))
                self.assertEqual(f.nav._before_move(f.dest,p,lambda:False)[0],p)
                f.dest.mouse.click.assert_not_called()

    def test_click_once_then_row_wrap(self):
        f=self.f
        intent=Mock()
        self.assertEqual(f.nav._click_next(f.source,f.plan,f.before,{f.pid},intent,lambda:False),f.nxt)
        f.source.mouse.click.assert_called_once_with(coords=(1086,345))
        intent.assert_called_once()
        self.assertEqual(f.nav.arrival_check['gate'],'verified')
        self.assertTrue(f.nav.arrival_check['slot_verified'])
        self.assertEqual(f.nav.plan(f.nxt).target,Card(0,229,162,146))

    def test_different_columns_and_borders(self):
        f=self.f
        for cols,inset in [(2,(0,0,0,11)),(3,(0,17,0,0)),(4,(9,5,7,14)),(6,(0,0,0,31))]:
            with self.subTest(cols=cols,inset=inset):
                f.before=legacy.gallery(cols-2,cols=cols,interrupted=False)
                f.after=changed(inset=inset,cols=cols)
                plan=f.nav._snapshot(f.source)[0]
                proof=nav._resolve_slot(plan,f.before,f.after,detect_cards(f.after)[0],{})
                self.assertTrue(proof)
                self.assertEqual(proof[0],plan.target)
                self.assertEqual(nav.choose_next(*proof,f.after.size),Card(0,229,162,146))

    def test_middle_column(self):
        f=self.f
        f.before=legacy.gallery(2)
        f.after=changed(active=3)
        f.plan=f.nav._snapshot(f.source)[0]
        self.assertTrue(f.nav.recover_arrival(f.checkpoint(),lambda:False))
        self.assertEqual(f.nav.plan(f.nxt).target,Card(688,0,162,146))

    def test_wrong_id_unrelated_or_missing_evidence(self):
        f=self.f
        ck=f.checkpoint()
        ck['arrival_check']=dict(gate='resume_position',candidate_product_id='100000099')
        self.assertIsNone(f.nav.recover_arrival(ck,lambda:False))
        ck.pop('arrival_check')
        for x in [688,860]:
            f.after=changed()
            ImageDraw.Draw(f.after).rectangle((x+8,14,x+154,120),fill='white')
            self.assertIsNone(f.nav.recover_arrival(ck,lambda:False))
        f.after=changed(active=1)
        self.assertIsNone(f.nav.recover_arrival(ck,lambda:False))
        f.after=changed()
        (f.root/'data'/'batch_history'/ck['run_id']/'click_grid.png').unlink()
        self.assertIsNone(f.nav.recover_arrival(ck,lambda:False))
        f.dest.mouse.click.assert_not_called()

    def test_price_and_neighbour_still_required(self):
        f=self.f
        ck=f.checkpoint()
        f.nav._priced.return_value=False
        self.assertIsNone(f.nav.recover_arrival(ck,lambda:False))
        f.nav._priced.return_value=True
        f.after=changed(-17)
        ImageDraw.Draw(f.after).rectangle((10,222,152,330),fill='white')
        self.assertIsNone(f.nav.recover_arrival(ck,lambda:False))
        f.dest.mouse.click.assert_not_called()

    def test_diagnostics(self):
        from zy_diagnostics import compact
        f=self.f
        self.assertTrue(f.nav.recover_arrival(f.checkpoint(),lambda:False))
        verified=compact(dict(arrival_check=f.nav.arrival_check))['arrival_check']
        self.assertTrue(verified['slot_verified'])
        self.assertEqual(verified['effective']['h'],146)
        self.assertEqual(verified['observed']['h'],129)
        self.assertEqual(verified['slot_mode'],'fixed')

    def test_real_crop_with_no_top_edge(self):
        f=self.f
        for shift in [-11,-24,-33]:
            with self.subTest(shift=shift):
                f.after=changed(shift)
                # Expose the open top, also remove any warm-coloured band.
                if shift==-11:
                    for image,y in ((f.before,2),(f.after,0)):
                        ImageDraw.Draw(image).rectangle((862,y,1019,17 if y else 6),fill='white')
                    f.plan=f.nav._snapshot(f.source)[0]
                else:
                    f.before=legacy.gallery(4,interrupted=False)
                    f.plan=f.nav._snapshot(f.source)[0]
                with self.assertRaises(nav.SelectionNotVisible):detect_cards(f.after)
                result=f.nav.recover_arrival(f.checkpoint(),lambda:False)
                self.assertTrue(result,f.nav.arrival_check)
                self.assertTrue(f.nav.arrival_check['partial_marker'])
                self.assertEqual(f.nav.arrival_check['offset_y'],shift)
                self.assertEqual(f.nav.plan(f.nxt).target,Card(0,229+shift,162,146))

    def test_missing_and_multiple_rails_are_ambiguous(self):
        f=self.f
        for x in [860,3]:
            image=changed(-25)
            d=ImageDraw.Draw(image)
            d.rectangle((x,0,x+1,120),fill='white' if x==860 else 'red')
            with self.assertRaises(nav.SelectionNotVisible):
                nav._selection_for_plan(image,f.plan)

    def test_restart_on_verified_row(self):
        f=self.f
        f.after=changed(-24)
        ck=f.checkpoint()
        landed=f.nav.recover_arrival(ck,lambda:False)
        ck['products'][-1].update(navigation_verified=True,next_product_id=f.nxt,
            arrival_hash=landed[1],arrival_check=dict(f.nav.arrival_check))
        f.nav._slot_binding=None
        self.assertIsNone(f.nav.resume_boundary(ck,lambda:False))
        self.assertEqual(f.nav.plan(f.nxt).target,Card(0,205,162,146))
        f.dest.mouse.click.assert_not_called()

    def test_click_actual_seventh_after_recovery(self):
        from unittest.mock import patch
        f=self.f
        for dy in (0,-17,-24):
            with self.subTest(dy=dy):
                f.after=changed(dy)
                f.nav._read=Mock(side_effect=lambda e:(f.grid,f.after))
                ck=f.checkpoint()
                self.assertTrue(f.nav.recover_arrival(ck,lambda:False))
                self.assertEqual(f.nav.plan(f.nxt).target,Card(0,229+dy,162,146))
                p=f.nav.plan(f.nxt)
                f.dest.g=f.source.g
                f.dest.mouse.click.reset_mock()
                seventh=Mock(h=55,pid=66,product_id='100000007',sale_hwnd=73)
                after=legacy.gallery(6,shift=dy,interrupted=False)
                def read(e):
                    return f.grid,after if e is seventh else f.after
                f.nav._read=Mock(side_effect=read)
                intent=Mock()
                with patch('copy_native_v39.ERP',return_value=seventh):
                    self.assertEqual(f.nav._click_next(f.dest,p,f.after,{f.pid,f.nxt},intent,lambda:False),seventh.product_id)
                f.dest.mouse.click.assert_called_once_with(coords=(226,574+dy))
                intent.assert_called_once()
                self.assertEqual(f.nav.arrival_check['gate'],'verified')
                self.assertEqual(f.nav._snapshot(seventh)[0].target,Card(172,229+dy,162,146))

    def test_marker_can_be_redrawn_between_checks(self):
        f=self.f
        ck=f.checkpoint()
        landed=f.nav.recover_arrival(ck,lambda:False)
        ck['products'][-1].update(navigation_verified=True,next_product_id=f.nxt,
            arrival_hash=landed[1],arrival_check=dict(f.nav.arrival_check))
        f.after=legacy.gallery(5,interrupted=False)
        self.assertIsNone(f.nav.resume_boundary(ck,lambda:False))
        f.dest.mouse.click.assert_not_called()

    def test_scaled_background_edges_and_wrap(self):
        # Downsampling removes individual one-pixel grey strokes. Price and
        # actual thumbnail boundaries must survive, including after the wrap.
        from PIL import Image
        f=self.f
        for scale in (.85,1.25,1.5):
            def resize(im):
                return im.resize((round(im.width*scale),round(im.height*scale)),Image.Resampling.NEAREST)
            with self.subTest(scale=scale):
                f.before=resize(legacy.gallery(4,interrupted=False))
                f.plan=f.nav._snapshot(f.source)[0]
                for dy in (0,-17,-25):
                    f.after=resize(changed(dy))
                    marker,_,_=nav._selection_for_plan(f.after,f.plan)
                    proof=nav._resolve_slot(f.plan,f.before,f.after,marker,{})
                    self.assertTrue(proof,(scale,dy))
                    goal=nav.choose_next(*proof,f.after.size)
                    self.assertEqual(goal.x,0)
                    self.assertLessEqual(abs(goal.y-(229+dy)*scale),1)
                    seventh=resize(legacy.gallery(6,shift=dy,interrupted=False))
                    current,cards=detect_cards(seventh)
                    self.assertTrue(nav.near(goal,current))
                    self.assertLessEqual(abs(nav.choose_next(current,cards,seventh.size).x-172*scale),1)

    def test_no_card_from_empty_gutter_or_missing_row(self):
        f=self.f
        ImageDraw.Draw(f.after).rectangle((0,200,1046,410),fill='#eef4f9')
        proof=nav._resolve_slot(f.plan,f.before,f.after,detect_cards(f.after)[0],{})
        self.assertTrue(proof)
        with self.assertRaises(nav.NavigationStopped):
            nav.choose_next(*proof,f.after.size)
