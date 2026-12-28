import queue,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from PIL import Image,ImageDraw
from workflow_console import App
from image_stage import StageError
from erp_return import publish as publish_return
from return_handoff import prepare_automatic
import erp_submit as s
import test_return_handoff_v34 as fixture

def row(i,orange=False,placeholder=False):
    return {'hwnd':i+100,'rect':[10+i*45,20,50+i*45,60],'state':'placeholder' if placeholder else 'image_candidate','reference_difference':0 if placeholder else 40,'dark_fraction':.2,'color_fraction':.1,'orange_border':orange}

def rows(n,local=True):
    return [row(i,local and i>=n) for i in range(2*n)]+[row(2*n,placeholder=True)]

def thumb(n):return [bytes([i*10%256])*1200 for i in range(n*2)]

class NativeGateTests(unittest.TestCase):
    def setUp(self):
        # Actual control IDs and geometry extracted from the real task02f2 report.
        self.sale={'rect':[1209,99,1906,2904]}
        self.epic={'rect':[1218,172,1896,282]}
        self.nodes=[{'aid':aid,'type':typ,'rect':rect,'hwnd':i+1,'visible':True,'enabled':True,'sale_child':True}
                    for i,(aid,typ,rect) in enumerate([('btnSubmit1','ZYing.UI.EButton',[1218,292,1290,317]),('btn复制1','ZYing.UI.EButton',[1296,292,1368,317]),('chk清理重复','ZYing.UI.ECheck',[1734,291,1811,317])])]
    def test_exact_submit_control(self):
        self.assertEqual(s.select_controls(self.nodes,self.sale,self.epic)[0]['aid'],'btnSubmit1')
    def test_wrong_duplicate_or_hidden_control(self):
        for change in ({'aid':'btnSubmit2'},{'type':'Button'},{'enabled':False},{'sale_child':False},{'rect':[1200,900,1272,925]}):
            with self.subTest(change=change):
                with self.assertRaises(StageError):s.select_controls([{**self.nodes[0],**change},*self.nodes[1:]],self.sale,self.epic)
        with self.assertRaises(StageError):s.select_controls(self.nodes+[self.nodes[0]],self.sale,self.epic)
    def test_real_unchecked_and_marked_variants(self):
        im=Image.open(Path(__file__).parent/'test_fixtures/erp_unchecked_v35.png').convert('RGB')
        self.assertTrue(s.unchecked(im))
        marked=im.copy();ImageDraw.Draw(marked).line([(3,13),(6,17),(12,8)],fill='black',width=2)
        self.assertFalse(s.unchecked(marked))
        self.assertFalse(s.unchecked(Image.new('RGB',im.size,'white')))
    def test_saved_counts_and_no_orange(self):
        for n in (1,3,6):
            self.assertTrue(s.saved_slots(rows(n,False),n))
            self.assertFalse(s.saved_slots(rows(n,True),n))
            self.assertFalse(s.saved_slots(rows(n,False)[:-1],n))
    def test_photo_similarity_and_record(self):
        self.assertTrue(s.comparable(thumb(6),thumb(6)))
        self.assertFalse(s.comparable(thumb(6),list(reversed(thumb(6)))))
        a=rows(1);b=[dict(x) for x in a];b[1]['hwnd']=999
        self.assertFalse(s.match_previous(a,b))
        self.assertTrue(s.match_previous(a,a))

class ExecuteTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.BatchTests();self.f.setUp();self.c=self.f.c;n=self.c['count'];self.t=0
        r=prepare_automatic(self.c,self.f.d)
        self.r=publish_return(self.c,{**r,'status':'addition_count_observed','upload_dispatched':True,'filename_verified':True,'observed_added_count':n,'before_image_count':n,'before_orange_count':0,'after_slots':rows(n),'target_hwnd':1,'target_pid':2})
        self.a=Mock();self.ready={'button':{'hwnd':4,'rect':[1,2,71,27]},'rows':rows(n),'thumbs':thumb(n),'target':{'hwnd':1,'pid':2}}
        self.a.ready.return_value=self.ready
        self.saved={'state':'saved_candidate','rows':rows(n,False),'thumbs':thumb(n)}
        self.factory=Mock(return_value=self.a)
    def tearDown(self):self.f.tearDown()
    def runit(self,timeout=3):
        return s.execute(self.c,self.factory,timeout=timeout,clock=lambda:self.t,sleep=lambda d:setattr(self,'t',self.t+d))
    def test_verified_end_to_end_one_click(self):
        self.a.observe.side_effect=[{'state':'loading'},self.saved,self.saved]
        r=self.runit();self.assertEqual(r['status'],'submission_ui_completed',r)
        self.assertTrue(r['save_clicked']);self.assertTrue(r['loading_observed']);self.assertFalse(r['backend_receipt_verified']);self.assertFalse(r['marketplace_publish_clicked'])
        self.a.click.assert_called_once();self.assertEqual(self.runit(),r);self.a.click.assert_called_once()
    def test_durable_intent_before_click(self):
        def crash(c):
            self.assertTrue(s.latest(self.c)['submit_intent']);raise RuntimeError('uncertain')
        self.a.click.side_effect=crash
        r=self.runit();self.assertEqual(r['status'],'submit_outcome_unverified');self.assertEqual(self.runit(),r);self.a.click.assert_called_once()
    def test_submit_timeout_never_reclicks(self):
        self.a.observe.return_value={'state':'loading'}
        r=self.runit();self.assertEqual(r['status'],'submit_dispatched_unverified');self.assertEqual(self.runit(),r);self.a.click.assert_called_once()
    def test_existing_or_incomplete_not_authorized(self):
        for change in ({'status':'existing_additions_observed'},{'observed_added_count':2},{'upload_dispatched':False},{'before_orange_count':1},{'save_clicked':True}):
            publish_return(self.c,{**self.r,**change})
            r=self.runit();self.assertEqual(r['status'],'stopped_before_submit');self.a.click.assert_not_called()
    def test_mismatched_current_slots_no_click(self):
        b=[dict(x) for x in self.ready['rows']];b[1]['hwnd']=999
        self.a.ready.return_value={**self.ready,'rows':b}
        self.assertEqual(self.runit()['status'],'stopped_before_submit');self.a.click.assert_not_called()
    def test_changed_image_after_submission_unverified(self):
        self.a.observe.return_value={**self.saved,'thumbs':[bytes([255])*1200]*6}
        self.assertEqual(self.runit()['status'],'submit_dispatched_unverified')
    def test_orange_remains_unverified(self):
        self.a.observe.return_value={**self.saved,'rows':rows(3)}
        self.assertEqual(self.runit()['status'],'submit_dispatched_unverified')
    def test_tampered_archive_no_click(self):
        p=s.automatic_paths(self.c)[0];p.write_bytes(b'invalid')
        self.assertEqual(self.runit()['status'],'stopped_before_submit');self.a.click.assert_not_called()

class ConsoleTests(unittest.TestCase):
    def app(self):
        a=Mock();a.q=queue.Queue();a.buttons=[];a.busy=True;return a
    def test_auto_handoff_single_and_multi(self):
        for n in (1,6):
            a=self.app();r={'status':'addition_count_observed','count':n}
            a.q.put(('return_done',r))
            with patch('workflow_console.latest_report',return_value={}):App.poll(a)
            a.start_erp_submit.assert_called_once_with(r)
    def test_existing_uncertain_additions_never_submit(self):
        for status in ('existing_additions_observed','dispatch_intent','dispatched_unverified','stopped_before_dispatch'):
            a=self.app();a.q.put(('return_done',{'status':status}))
            with patch('workflow_console.latest_report',return_value={}):App.poll(a)
            a.start_erp_submit.assert_not_called()
    def test_resume_no_duplicate_upload(self):
        a=self.app();a.busy=False
        c={'product_id':'984469599','count':1};r={'status':'addition_count_observed','count':1}
        with patch('image_stage.load_job',return_value=c),patch('draft_flow.status',return_value={'return_authorized':True}),patch('erp_return.current',return_value=r),patch('tkinter.filedialog.askopenfilenames') as picker:
            App.return_images(a,automatic=True)
            a.start_erp_submit.assert_called_once_with(r);picker.assert_not_called()

if __name__=='__main__':unittest.main()
