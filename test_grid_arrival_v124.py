"""Regression for a 6-column gallery, top-aligned thumbnails and a broken header stroke."""
from pathlib import Path
from dataclasses import asdict
import tempfile, unittest, json
from unittest.mock import Mock,patch
from PIL import Image,ImageDraw
import next_product as nav
from next_product import Card,GridNavigator,Plan,detect_cards,tile_bytes,choose_next
from core import write_json

def gallery(active, *, interrupted=True, cols=6, shift=0, second=None):
    im=Image.new('RGB',(172*cols+15,664),'#eef4f9')
    d=ImageDraw.Draw(im)
    for i in range(cols*3):
        x=172*(i%cols);y=229*(i//cols)+shift
        selected=i in (active,second)
        d.rectangle((x,y,x+161,y+145),fill='white',outline='red' if selected else '#a1aab7',width=2 if selected else 1)
        d.rectangle((x+8+i*3,y+33,x+80+i*3,y+125),fill=(20+i*6,50+i*4,84+i*8))
        d.ellipse((x+50,y+50,x+110,y+110),fill=(230,225,210))
        if i==cols-1:
            d.rectangle((x+2,y+2,x+159,y+17),fill='#d59a35')
            d.line((x+2,y+17,x+159,y+17),fill='#bc7020')
            if selected and interrupted:
                d.rectangle((x+70,y,x+83,y+1),fill='#efa522')
        d.text((x,y+150),'$101.75',fill='blue')
    return im

class GridArrival(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.before=gallery(4);self.after=gallery(5)
        self.grid={'hwnd':81,'rect':[145,272,1192,936]}
        self.pid='100000005';self.nxt='100000006'
        self.source=Mock(h=55,pid=66,product_id=self.pid)
        self.source.g.GetForegroundWindow.return_value=55
        self.source.g.GetWindowRect.return_value=self.grid['rect']
        self.source.g.WindowFromPoint.return_value=81
        self.dest=Mock(h=55,pid=66,product_id=self.nxt,sale_hwnd=40)
        self.t=0
        def tick(dt):self.t+=dt
        self.nav=n=GridNavigator(self.root,sleep=tick,clock=lambda:self.t)
        n.total=Mock(return_value=199);n.list_total=199;n.page_size=Mock(return_value=60)
        n._paging=Mock(return_value=({},1,{}));n._priced=Mock(return_value=True)
        n._read=Mock(side_effect=lambda e:(self.grid,self.before if e is self.source else self.after))
        self.plan=n._snapshot(self.source)[0]
        for p in (patch('copy_native_v39.ERP',return_value=self.dest),patch('adaptive_wait.is_hung',return_value=False),
                  patch('erp_hover.mouse_buttons_down',return_value=False)):
            p.start();self.addCleanup(p.stop)

    def test_interrupted_top(self):
        for columns in [2,3,4,5,6]:
            frame=gallery(columns-1,cols=columns)
            sel,cards=detect_cards(frame)
            self.assertEqual(sel,Card(172*(columns-1),0,162,146))
            self.assertEqual(choose_next(sel,cards,frame.size),Card(0,229,162,146))

    def test_duplicate_and_clipped(self):
        for frame in [gallery(5,second=2),gallery(5,shift=-20)]:
            with self.assertRaises(nav.NavigationStopped):detect_cards(frame)

    def test_one_click_two_reads(self):
        recorded=Mock()
        self.assertEqual(self.nav._click_next(self.source,self.plan,self.before,{self.pid},recorded,lambda:False),self.nxt)
        self.source.mouse.click.assert_called_once_with(coords=(1086,345))
        recorded.assert_called_once()
        self.assertEqual(self.nav.arrival_check['gate'],'verified')
        self.assertEqual(self.nav._read.call_args_list[-2].args[0],self.dest)
        self.assertLess(self.t,2)

    def checkpoint(self):
        import batch_workflow as b
        rows=[]
        for i in range(1,6):
            row=dict(product_id=str(100000000+i),index=i,status='completed',image='reused',copy='preserved',
                     image_job_id='example'+str(i),image_count=1,navigation_intent=True)
            if i<5:row.update(next_product_id=str(100000001+i),navigation_verified=True)
            if i==4:row.update(status='skipped',image='pending',copy='pending',skip_phase='image_download',skip_reason='download pending')
            rows.append(row)
        rows[-1].update(plan=asdict(self.plan),click_plan=asdict(self.plan))
        uid='a'*32
        checkpoint=dict(version='V1.12.23',stage='batch_workflow',status='stopped',phase='next',run_id=uid,
                         completed_count=4,skipped_count=1,products=rows,first_product_id=rows[0]['product_id'],
                         marketplace_publish_clicked=False,limit=0,current_product_id=self.pid,current_index=5,
                         list_total=199,target_count=199,error='点击下一商品后45秒未核实，未再次点击。下一商品红框与刚点击的位置不一致。')
        folder=self.root/'data'/'batch_history'/uid
        write_json(folder/'report.json',checkpoint)
        write_json(self.root/'data'/b.REPORT,checkpoint)
        self.before.save(folder/'click_grid.png')
        return json.loads(json.dumps(checkpoint))

    def test_recover_without_second_click(self):
        self.assertEqual(self.nav.recover_arrival(self.checkpoint(),lambda:False),(self.nxt,self.plan.target_hash))
        self.dest.mouse.click.assert_not_called()
        self.assertEqual(self.nav._read.call_count,3)

    def test_missing_image_needs_two_hashes_and_same_view(self):
        ck=self.checkpoint()
        (self.root/'data'/'batch_history'/ck['run_id']/'click_grid.png').unlink()
        self.assertTrue(self.nav.recover_arrival(ck,lambda:False))
        self.after.putpixel((711,100),(0,0,0))
        self.assertIsNone(self.nav.recover_arrival(ck,lambda:False))
        self.after=gallery(5);self.grid['hwnd']=82
        self.assertIsNone(self.nav.recover_arrival(ck,lambda:False))

    def test_changed_photo_wrong_selection_prior_item(self):
        ck=self.checkpoint()
        self.after=gallery(2)
        self.assertIsNone(self.nav.recover_arrival(ck,lambda:False))
        self.after=gallery(5)
        ImageDraw.Draw(self.after).rectangle((869,31,991,122),fill='#123456')
        self.assertIsNone(self.nav.recover_arrival(ck,lambda:False))
        self.after=gallery(5);self.dest.product_id=self.pid
        self.assertIsNone(self.nav.recover_arrival(ck,lambda:False))
        self.dest.mouse.click.assert_not_called()

    def test_45_second_timeout_no_repeat(self):
        self.after=gallery(2)
        self.nav.sleep=lambda dt:setattr(self,'t',self.t+23)
        with self.assertRaisesRegex(nav.NavigationStopped,'红框与刚点击'):
            self.nav._click_next(self.source,self.plan,self.before,{self.pid},Mock(),lambda:False)
        self.source.mouse.click.assert_called_once()
        self.assertEqual(self.nav.arrival_check['observed']['x'],344)
        self.assertFalse(self.nav.arrival_check['target_hash_match'])

    def test_diagnostic(self):
        from zy_diagnostics import compact
        record=compact({'arrival_check':{'gate':'position','observed':dict(x=860,y=0,w=162,h=146,other='private'),
                                         'candidate_product_id':self.nxt,'target_hash_match':False,'private':'no'}})
        self.assertEqual(record['arrival_check']['observed']['x'],860)
        self.assertNotIn('private',str(record))

    def test_continue_batch_even_after_failed_recheck(self):
        import batch_workflow as b
        from test_batch_v56 import FakeOps
        self.checkpoint()
        ops=b.NativeOps(self.root,self.root);ops.navigator=self.nav
        fake=FakeOps(self.root);fake.stop_after_verify=True
        ops.start=Mock(side_effect=AssertionError('no restart'))
        ops.preflight=fake.preflight;ops.image=fake.image;ops.copy=fake.copy;ops.verify_product=fake.verify_product
        self.after=gallery(1)
        first=b.run_batch(self.root,'b'*32,0,ops=ops,stop=lambda:fake.stopflag)
        self.assertEqual(first['completed_count'],4,first.get('error'))
        self.assertTrue(first.get('arrival_pending'),first.get('error'))
        self.assertEqual(first['skipped_count'],1)
        self.after=gallery(5)
        result=b.run_batch(self.root,'c'*32,0,ops=ops,stop=lambda:fake.stopflag)
        self.assertEqual(result['completed_count'],5,result.get('error'))
        self.assertEqual(result['products'][5]['product_id'],self.nxt)
        self.assertEqual(result['skipped_count'],1)
        self.assertEqual([v for v in fake.log if v[0]=='image'],[('image',self.nxt)])
        self.dest.mouse.click.assert_not_called()
        ops.start.assert_not_called()
