import tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from PIL import Image,ImageDraw
from core import write_json
from batch_workflow import run_batch,confirmed_image,confirmed_copy,image_history,BatchStopped
from next_product import Card,Plan,detect_cards,choose_next,price_anchored,NavigationStopped,tile_bytes,first_card_rect,similar_tile,page_numbers,parse_limit,GridNavigator

PIDS=['123456789','223456789','323456789']
LONG_PIDS=[str(100000000+i) for i in range(25)]
UID='a'*32
def im(pid,**kw):
    return dict(stage='erp_submit',product_id=pid,job_id='job_'+pid,count=2,status='submission_ui_completed',ui_completion_observed=True,submit_intent=True,save_clicked=True,observed_saved_image_count=4,originals_deleted=False,marketplace_publish_clicked=False,**kw)
def co(pid,**kw):
    return dict(stage='amazon_copy',product_id=pid,status='submission_ui_completed',fields_verified=True,ui_completion_observed=True,submit_intent=True,submit_clicked=True,marketplace_publish=False,expected_fields={k:'content' for k in ('txtTitle','txtBrief','txtKeys','txtBullet','txtIntro')},**kw)

class FakeOps:
    def __init__(self,root):
        self.root=root;self.idx=0;self.log=[];self.boundary=False;self.pids=PIDS
        self.image_change={};self.copy_change={};self.wrong_next=False;self.stopflag=False;self.verify_fail=False
        self.stop_after_verify=False;self.stop_before_nav=False
    def preflight(self):self.log.append('preflight')
    def start(self,stop,intent,progress):
        self.log.append('start');self.idx=0;return (self.pids[0] if self.pids else None),len(self.pids)
    def plan(self,expected,*,need_next=True):
        pid=self.pids[self.idx];self.log.append(('plan',pid))
        assert expected is None or expected==pid
        return Plan(pid,(1,2),(3,(0,0,350,500)),Card(3,10,160,145),None if self.boundary else Card(175,10,160,145),'hash',(350,500))
    def image(self,pid,progress):
        self.log.append(('image',pid));progress(phase='image_submit')
        return {**im(pid),**self.image_change}
    def copy(self,pid,progress):
        self.log.append(('copy',pid));progress(phase='copy')
        return {**co(pid),**self.copy_change}
    def verify_product(self,pid):
        self.log.append(('verify',pid))
        if self.verify_fail:raise RuntimeError('商品变化')
        if self.stop_after_verify:self.stopflag=True
    def advance(self,pid,plan,visited,intent,stop):
        assert self.log[-1]==('verify',pid)
        if self.stop_before_nav:
            self.stopflag=True
            raise RuntimeError('停止，未点击')
        if self.boundary:raise NavigationStopped('不能核实滚动或分页')
        intent()
        import json
        r=json.loads((self.root/'data'/'batch_history'/UID/'report.json').read_text())
        assert r['products'][-1]['navigation_intent'] is True
        self.log.append(('click',pid))
        if self.wrong_next:return pid
        self.idx+=1;return self.pids[self.idx]

class BatchTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name);self.ops=FakeOps(self.root)
    def go(self,n=2):
        return run_batch(self.root,UID,n,ops=self.ops,stop=lambda:self.ops.stopflag)
    def test_two(self):
        r=self.go();self.assertEqual(r['status'],'completed');self.assertEqual(r['completed_count'],2)
        self.assertEqual(self.ops.log,['preflight','start',('plan',PIDS[0]),('image',PIDS[0]),('copy',PIDS[0]),('verify',PIDS[0]),('click',PIDS[0]),('plan',PIDS[1]),('image',PIDS[1]),('copy',PIDS[1]),('verify',PIDS[1])])
    def test_one_no_navigation(self):
        r=self.go(1);self.assertEqual(r['completed_count'],1);self.assertFalse(any(x[0]=='click' for x in self.ops.log if isinstance(x,tuple)))
    def test_image_uncertain(self):
        self.ops.image_change={'status':'submit_dispatched_unverified'};r=self.go();self.assertEqual(r['status'],'stopped');self.assertEqual(r['completed_count'],0);self.assertNotIn(('copy',PIDS[0]),self.ops.log)
    def test_wrong_image_product(self):
        self.ops.image_change={'product_id':PIDS[1]};self.assertEqual(self.go()['completed_count'],0);self.assertNotIn(('copy',PIDS[0]),self.ops.log)
    def test_copy_uncertain(self):
        self.ops.copy_change={'ui_completion_observed':False};r=self.go();self.assertEqual(r['status'],'stopped');self.assertEqual(r['products'][0]['image'],'completed');self.assertNotIn(('click',PIDS[0]),self.ops.log)
    def test_copy_missing_keywords(self):
        self.ops.copy_change={'expected_fields':{'txtTitle':'x'}};self.assertEqual(self.go()['status'],'stopped');self.assertNotIn(('click',PIDS[0]),self.ops.log)
    def test_copy_blank(self):
        r=co(PIDS[0]);r['expected_fields']['txtKeys']=' ';self.assertFalse(confirmed_copy(r,PIDS[0]))
    def test_wrong_copy_product(self):
        self.ops.copy_change={'product_id':PIDS[1]};self.assertEqual(self.go()['completed_count'],0)
    def test_selection_changed(self):
        self.ops.verify_fail=True;r=self.go();self.assertEqual(r['status'],'stopped');self.assertNotIn(('click',PIDS[0]),self.ops.log)
    def test_boundary(self):
        self.ops.boundary=True;r=self.go();self.assertEqual(r['status'],'stopped');self.assertEqual(r['completed_count'],1);self.assertNotIn(('click',PIDS[0]),self.ops.log)
    def test_repeated_next(self):
        self.ops.wrong_next=True;r=self.go();self.assertEqual(r['status'],'stopped');self.assertEqual(r['completed_count'],1);self.assertEqual(self.ops.log.count(('click',PIDS[0])),1)
    def test_stop_after_current(self):
        self.ops.stop_after_verify=True;r=self.go();self.assertEqual(r['status'],'operator_stopped');self.assertEqual(r['completed_count'],1);self.assertNotIn(('click',PIDS[0]),self.ops.log)
    def test_stop_before_click(self):
        self.ops.stop_before_nav=True;r=self.go();self.assertEqual(r['status'],'stopped');self.assertNotIn(('click',PIDS[0]),self.ops.log)
    def test_reused_verified(self):
        self.ops.image_change={'reused_saved_image':True};self.ops.copy_change={'reused_saved_copy':True};r=self.go(1)
        self.assertEqual(r['products'][0]['image'],'reused');self.assertEqual(r['products'][0]['copy'],'reused')
    def test_invalid_limit(self):
        with self.assertRaises(BatchStopped):self.go(-1)
    def test_all_25(self):
        self.ops.pids=LONG_PIDS;self.ops.idx=4;r=self.go(0);self.assertEqual(r['completed_count'],25);self.assertEqual(r['target_count'],25);self.assertEqual(r['first_product_id'],LONG_PIDS[0]);self.assertEqual(r['status'],'completed')
    def test_21_is_valid(self):
        self.ops.pids=LONG_PIDS;r=self.go(21);self.assertEqual(r['completed_count'],21);self.assertEqual(r['status'],'completed')
    def test_empty(self):
        self.ops.pids=[];r=self.go(0);self.assertEqual(r['completed_count'],0);self.assertEqual(r['status'],'completed')
    def test_no_same_batch_relaunch(self):
        self.go(1)
        with self.assertRaises(FileExistsError):self.go(1)

class HistoryTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name);self.out=self.root/'archives'
        write_json(self.root/'data'/'config.json',{'output':str(self.out)})
        self.jobs=self.out/PIDS[0]/'image_jobs';self.jobs.mkdir(parents=True)
    def test_no_attempt(self):
        (self.jobs/'prepared').mkdir();self.assertIsNone(image_history(self.root,PIDS[0]))
    def test_old_complete(self):
        r=im(PIDS[0]);write_json(self.jobs/r['job_id']/'erp_submit.json',r);self.assertEqual(image_history(self.root,PIDS[0]),r)
    def test_uncertain_blocks(self):
        write_json(self.jobs/'old'/'auto_draft.json',{'status':'send_dispatched_unverified'})
        with self.assertRaises(BatchStopped):image_history(self.root,PIDS[0])
    def test_uncertain_even_if_old_done(self):
        r=im(PIDS[0]);write_json(self.jobs/r['job_id']/'erp_submit.json',r);write_json(self.jobs/'old'/'generation.json',{})
        with self.assertRaises(BatchStopped):image_history(self.root,PIDS[0])
    def test_wrong_id(self):
        r=im(PIDS[1]);write_json(self.jobs/r['job_id']/'erp_submit.json',r)
        with self.assertRaises(BatchStopped):image_history(self.root,PIDS[0])

class GridTests(unittest.TestCase):
    def frame(self,selected,cols=6,rows=3,missing=(),extra_red=None):
        W=cols*172+18;H=rows*230
        a=Image.new('RGB',(W,H),'#edf2f7');d=ImageDraw.Draw(a)
        for y in range(rows):
            for x in range(cols):
                if (x,y) in missing:continue
                l=3+172*x;t=12+230*y
                red=(x,y)==selected or (x,y)==extra_red
                d.rectangle((l,t,l+160,t+145),fill='white',outline='red' if red else (180,180,180),width=2 if red else 1)
                d.ellipse((l+25,t+30,l+110,t+100),fill=(30+x*10,60+y*20,100))
                d.text((l,t+150),'$70.10',fill='blue')
        return a
    def next(self,a):
        s,c=detect_cards(a);return s,choose_next(s,c,a.size)
    def test_first_no_red(self):
        c,r=first_card_rect(self.frame((-1,-1),cols=2));self.assertEqual(c.x,3);self.assertIsNone(r)
    def test_first_at_zero_edge_red(self):
        # Real EGallery clips its screenshot at the card's actual border.
        f=self.frame((0,0),cols=2).crop((3,12,362,690))
        c,r=first_card_rect(f);self.assertEqual((c.x,c.y),(0,0));self.assertEqual(c,r)
        red,items=detect_cards(f);self.assertEqual(red,c);self.assertEqual(choose_next(red,items,f.size).x,172)
    def test_first_at_zero_edge_gray(self):
        f=self.frame((-1,-1),cols=6).crop((3,12,1050,690))
        c,r=first_card_rect(f);self.assertEqual((c.x,c.y),(0,0));self.assertIsNone(r)
    def test_clipped_top_is_not_an_edge(self):
        f=self.frame((0,0),cols=2).crop((3,14,362,690))
        with self.assertRaises(NavigationStopped):detect_cards(f)
    def test_first_loading_then_stable(self):
        f=self.frame((-1,-1),cols=2).crop((3,12,362,690))
        empty=Image.new('RGB',f.size,'#edf2f7');grid={'hwnd':10,'rect':[0,0,*f.size]}
        t=[0.]
        with tempfile.TemporaryDirectory() as path:
            nav=GridNavigator(path,sleep=lambda n:t.__setitem__(0,t[0]+n),clock=lambda:t[0],diagnostic_dir=path)
            nav.list_total=85;nav.total=Mock(return_value=85)
            nav._read=Mock(side_effect=[(grid,empty),(grid,f),(grid,f)])
            nav._price=Mock(return_value=True)
            e=Mock()
            result=nav._wait_first_ready(e,lambda:False)
            self.assertEqual(result[2].center,(80,73));self.assertEqual(nav._read.call_count,3)
            self.assertTrue((Path(path)/'first_grid.png').exists())
            import json
            self.assertEqual(json.loads((Path(path)/'first_locator.json').read_text())['status'],'first_card_verified')
    def test_open_first_reused_without_click(self):
        f=self.frame((0,0),cols=2).crop((3,12,362,690))
        grid={'hwnd':10,'rect':[0,0,*f.size]};c,r=first_card_rect(f)
        nav=GridNavigator('.',sleep=lambda _:None);nav.list_total=85
        nav._wait_first_ready=Mock(return_value=(grid,f,c,r));nav._read=Mock(return_value=(grid,f));nav._price=Mock(return_value=True)
        nav._act=Mock(side_effect=AssertionError('must not click existing first card'))
        e=Mock(h=2,pid=3);current=Mock(h=2,pid=3,product_id='986682379')
        with patch('copy_native_v39.ERP',return_value=current):
            self.assertEqual(nav._first(e,set(),lambda:False,Mock()),'986682379')
        nav._act.assert_not_called()
    def test_first_other_selected(self):
        c,r=first_card_rect(self.frame((1,1),cols=2));self.assertEqual(c.x,3);self.assertEqual(c.y,12);self.assertNotEqual(c,r)
    def test_first_already_selected(self):
        c,r=first_card_rect(self.frame((0,0),cols=2));self.assertEqual(c,r)
    def test_first_missing(self):
        with self.assertRaises(NavigationStopped):first_card_rect(self.frame((-1,-1),missing=[(0,0)]))
    def test_first_selection_similarity(self):
        a=self.frame((-1,-1),cols=2);b=self.frame((0,0),cols=6)
        self.assertTrue(similar_tile(a,first_card_rect(a)[0],b,first_card_rect(b)[0]))
    def test_parse_limit(self):
        self.assertEqual(parse_limit('全部'),0);self.assertEqual(parse_limit('85'),85)
        with self.assertRaises(NavigationStopped):parse_limit('-1')
    def test_page_numbers(self):
        frame=Image.new('RGB',(100,32),'#edf2f7');d=ImageDraw.Draw(frame)
        d.rectangle((1,3,27,29),outline=(0,95,160),width=2);d.rectangle((33,3,59,29),outline=(140,140,140))
        rows=[([[11,10],[17,10],[17,20],[11,20]],'1',.97),([[43,10],[49,10],[49,20],[43,20]],'2',.97)]
        self.assertEqual(page_numbers(frame,rows), (1,{1:(14,15),2:(46,15)}))
    def test_right_6_columns(self):
        s,t=self.next(self.frame((2,0)));self.assertEqual(t.x-s.x,172);self.assertEqual(t.y,s.y)
    def test_wrap(self):
        s,t=self.next(self.frame((5,0)));self.assertEqual(t.x,3);self.assertEqual(t.y-s.y,230)
    def test_two_columns(self):
        s,t=self.next(self.frame((0,1),cols=2));self.assertEqual(t.x-s.x,172)
    def test_bottom_stops(self):
        s,t=self.next(self.frame((5,2)));self.assertIsNone(t)
    def test_gap_not_skipped(self):
        with self.assertRaises(NavigationStopped):self.next(self.frame((1,0),missing=[(2,0)]))
    def test_ambiguous_selection(self):
        with self.assertRaises(NavigationStopped):self.next(self.frame((0,0),extra_red=(3,1)))
    def test_no_red(self):
        with self.assertRaises(NavigationStopped):self.next(self.frame((-1,-1)))
    def test_partly_clipped(self):
        a=self.frame((4,0));a=a.crop((0,0,980,a.height))
        s,t=self.next(a);self.assertIsNone(t)
    def test_price_not_cost(self):
        box=[[0,0],[50,0],[50,20],[0,20]]
        self.assertTrue(price_anchored([(box,'$70.10 + 189.00',.95)],300))
        self.assertTrue(price_anchored([(box,'26.00',.95)],300))
        self.assertFalse(price_anchored([(box,'+ 68.00',.99)],300))
    def test_thumbnail_hash_independent_of_red(self):
        a=self.frame((0,0));b=self.frame((1,0));s,t=self.next(a)
        self.assertEqual(tile_bytes(a,t),tile_bytes(b,t))

class CopyExpectedTests(unittest.TestCase):
    def test_mismatch_does_not_read_or_send(self):
        from amazon_copy_flow import run
        from test_amazon_copy_v39 import FakeERP
        with tempfile.TemporaryDirectory() as d:
            e=FakeERP();e.source=Mock(side_effect=AssertionError('unexpected read'))
            no=Mock(side_effect=AssertionError('unexpected action'))
            r=run(Path(d),erp_factory=lambda _:e,browser_factory=no,public_fetch=no,expected_product_id=PIDS[0])
            self.assertEqual(r['status'],'stopped_before_send');self.assertIn('批量任务要求',r['error']);e.source.assert_not_called();no.assert_not_called()

if __name__=='__main__':unittest.main()
