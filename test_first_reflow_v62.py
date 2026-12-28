"""Tests for resize-aware first-card evidence and preservation of active drafts."""
import tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
import numpy as np
from PIL import Image,ImageDraw
from next_product import Card,GridNavigator,tile_evidence,first_card_rect,NavigationStopped
from batch_workflow import protect_other_active_draft,BatchStopped
import test_fixed_send_v61 as send_fixture
from task04a import write

def detail_frame(w,selected,shift=0,variant=False):
    im=Image.new('RGB',(2*w+15,200),'#edf2f7')
    d=ImageDraw.Draw(im)
    for x in (0,w+8):
        d.rectangle((x,0,x+w-1,145),fill='orange',outline='red' if selected and x==0 else '#aaa',width=2)
        for j in range(4):
            k=x+12+j*35+shift
            d.rectangle((k,12,k+19,128),fill='#234567' if not variant else '#eafaff')
            d.line((k,20,k+19,125),fill='#fafafa',width=3)
        d.text((x,151),'$36.00 + 23.00',fill='blue')
    return im

class ReflowTests(unittest.TestCase):
    def test_native_alignment_accepts_small_shift(self):
        a=detail_frame(165,False);b=detail_frame(162,True,3)
        r=tile_evidence(a,Card(0,0,165,146),b,Card(0,0,162,146))
        self.assertTrue(r['matched'],r)
        self.assertEqual(r['mode'],'aligned_native_interior')
    def test_different_product_does_not_pass(self):
        r=tile_evidence(detail_frame(165,False),Card(0,0,165,146),detail_frame(162,True,variant=True),Card(0,0,162,146))
        self.assertFalse(r['matched'],r)
    def test_placeholder_rejected(self):
        a=Image.new('RGB',(165,146),'white')
        self.assertFalse(tile_evidence(a,Card(0,0,165,146),a,Card(0,0,165,146))['matched'])
    def test_price_retries_only_if_original_gate_fails(self):
        nav=GridNavigator('.')
        box=[[2,2],[80,2],[80,20],[2,20]]
        engine=Mock(side_effect=[([(box,'36.0',.99)],0), ([(box,'$36.00',.97)],0)])
        with patch('adaptive_wait.get_ocr_engine',return_value=engine):
            self.assertTrue(nav._price(detail_frame(162,True),Card(0,0,162,146)))
        self.assertEqual(engine.call_count,2)
    def test_cost_alone_never_counts(self):
        nav=GridNavigator('.');box=[[2,2],[80,2],[80,20],[2,20]]
        engine=Mock(return_value=([(box,'+ 23.00',.99)],0))
        with patch('adaptive_wait.get_ocr_engine',return_value=engine):
            self.assertFalse(nav._price(detail_frame(162,True),Card(0,0,162,146)))
        self.assertEqual(engine.call_count,3)
    def test_first_click_after_reflow_and_diagnostics(self):
        with tempfile.TemporaryDirectory() as tmp:
            import json
            t=[0.]
            nav=GridNavigator('.',clock=lambda:t[0],sleep=lambda dt:t.__setitem__(0,t[0]+dt),diagnostic_dir=tmp)
            nav.list_total=85;nav.total=Mock(return_value=85);nav._price=Mock(return_value=True)
            a=detail_frame(165,False);b=detail_frame(162,True,3)
            ga={'hwnd':10,'rect':[145,247,145+a.width,447]};gb={'hwnd':10,'rect':[145,272,145+b.width,472]}
            ca,ra=first_card_rect(a);nav._wait_first_ready=Mock(return_value=(ga,a,ca,ra));nav._read=Mock(side_effect=[(ga,a),(gb,b),(gb,b)])
            nav._act=Mock(side_effect=lambda e,n,p,stop,action,before,**kw:(before(),action()))
            e=Mock(h=2,pid=3);q=Mock(h=2,pid=3,product_id='988475822',sale_hwnd=22)
            from copy_native_v39 import NoCurrentProductDetail
            with patch('copy_native_v39.ERP',side_effect=[NoCurrentProductDetail('not open'),q,q]):
                self.assertEqual(nav._first(e,set(),lambda:False,Mock()),q.product_id)
            self.assertEqual(e.mouse.click.call_count,1)
            d=Path(tmp);self.assertTrue((d/'first_before_click.png').is_file())
            self.assertTrue((d/'first_before_click.json').is_file())
            r=json.loads((d/'first_locator.json').read_text(encoding='utf-8'))
            self.assertEqual(r['status'],'first_detail_verified')
            self.assertTrue(r['evidence']['photo_match'])

class DraftProtectionTests(unittest.TestCase):
    def setUp(self):
        self.f=send_fixture.UnsentHistoryTests();self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.root=self.f.root;self.pid=self.f.f.pid
    def test_different_product_cannot_replace_unsent_draft(self):
        with self.assertRaisesRegex(BatchStopped,self.pid):protect_other_active_draft(self.root,'988475822')
    def test_same_product_can_resume(self):
        protect_other_active_draft(self.root,self.pid)
    def test_completed_other_product_allows_next(self):
        j=self.f.f.job
        r=dict(stage='erp_submit',product_id=self.pid,job_id=j.name,count=3,status='submission_ui_completed',
               ui_completion_observed=True,submit_intent=True,save_clicked=True,observed_saved_image_count=6,originals_deleted=False,marketplace_publish_clicked=False)
        write(j/'erp_submit.json',r)
        protect_other_active_draft(self.root,'988475822')
    def test_no_draft_attempt_allows_new_product(self):
        from batch_paste import marker
        (self.f.f.job/'auto_draft.json').unlink();marker(self.f.c).unlink()
        protect_other_active_draft(self.root,'988475822')
    def test_missing_local_attempt_but_matching_global_report_protected(self):
        from batch_paste import marker
        (self.f.f.job/'auto_draft.json').unlink();marker(self.f.c).unlink()
        write(self.root/'data'/'auto_draft_result.json',self.f.a)
        with self.assertRaisesRegex(BatchStopped,self.pid):protect_other_active_draft(self.root,'988475822')
if __name__=='__main__':unittest.main()
