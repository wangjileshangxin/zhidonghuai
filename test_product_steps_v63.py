"""Regression tests for the common worker contract and pre-click wait."""
import json,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from product_steps import image_request,image_ref,image_step_ok,copy_request,run_request,StepStopped
from next_product import GridNavigator,NavigationStopped

UID='a'*32
REF={'job_id':'job_123','product_id':'986682379','count':6,'platform':'豆包','run_id':UID}

class WorkerContract(unittest.TestCase):
    def test_original_entry_points(self):
        expected={
            'image_send':('auto_draft.py',('--run-id',UID,'--auto-send'),480),
            'image_generate':('generation_watch.py',('--run-id',UID),1260),
            'image_download':('visual_download.py',('--run-id',UID),750),
            'image_return':('erp_return.py',(),300),
            'image_submit':('erp_submit.py',(),300),
        }
        for name,(script,tail,timeout) in expected.items():
            with self.subTest(name=name):
                r=image_request(name,REF)
                self.assertEqual((r.script,r.args,r.timeout),(script,('--job','job_123')+tail,timeout))
                self.assertTrue(r.matches(REF))
                self.assertFalse(r.matches({**REF,'product_id':'985835864'}))
        self.assertEqual(image_request('image_send',REF,resume=True).args[-1],'--resume-send')
        self.assertEqual(image_request('image_generate',REF,resume=True).args[-1],'--resume')
        self.assertEqual(image_request('image_download',REF,manual=True).args[-1],'--manual')
        self.assertEqual(image_ref({'job':Path('job_123'),**REF},UID),REF)
    def test_copy_modes_and_history(self):
        for mode,history in [('','copy_history'),('source','amazon_source_history'),('test','copy_test_history'),('resume','copy_history'),('recover','copy_history'),('supplement','copy_history')]:
            r=copy_request(UID,mode)
            self.assertEqual(r.script,'amazon_copy_flow.py')
            self.assertEqual(r.args,(UID,mode) if mode else (UID,))
            self.assertEqual(r.report,f'data/{history}/{UID}/completion.json')
            self.assertTrue(r.matches({'run_id':'b'*32,'resume_run_id':UID}))
        r=copy_request(UID,expected_product=REF['product_id'])
        self.assertEqual(r.args,(UID,'--expected-product',REF['product_id']))
        self.assertFalse(r.matches({'run_id':UID,'product_id':'999999999'}))
    def test_invalid_requests(self):
        for ref in ({**REF,'run_id':'old'},{**REF,'job_id':'../x'},{**REF,'count':False}):
            with self.assertRaises(StepStopped):image_request('image_send',ref)
        with self.assertRaises(StepStopped):copy_request(UID,'test',REF['product_id'])
    def test_transition_gates(self):
        self.assertFalse(image_step_ok('image_send',{'status':'send_dispatched_unverified'}))
        self.assertTrue(image_step_ok('image_send',{'status':'send_dispatched_unverified','send_dispatched':True}))
        self.assertFalse(image_step_ok('image_download',{'status':'download_file_observed','count':6,'downloaded_count':5}))
        self.assertTrue(image_step_ok('image_download',{'status':'download_file_observed','count':6,'downloaded_count':6}))

class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.request=image_request('image_send',REF)
        self.path=self.root/self.request.report;self.path.parent.mkdir()
        self.valid={**REF,'status':'send_dispatched_unverified','send_dispatched':True}
    def write(self,r):
        self.path.write_text(json.dumps(r),encoding='utf-8')
    def launch(self,record,code=0):
        proc=Mock(returncode=code);proc.poll.return_value=code
        def spawn(*a,**kw):
            if record is not None:self.write(record)
            return proc
        return patch('product_steps.subprocess.Popen',side_effect=spawn)
    def test_fresh_bound_report(self):
        with self.launch(self.valid) as p:
            self.assertEqual(run_request(self.root,self.request),self.valid)
            p.assert_called_once()
            self.assertEqual(p.call_args.args[0],self.request.command(self.root))
    def test_stale_report_not_success(self):
        self.write(self.valid)
        with self.launch(None) as p:
            with self.assertRaisesRegex(StepStopped,'未生成本次报告'):run_request(self.root,self.request)
            p.assert_called_once()
    def test_mismatch_never_advances(self):
        for fields in ({'run_id':'b'*32},{'job_id':'other'},{'product_id':'999999999'}):
            with self.launch({**self.valid,**fields}) as p:
                with self.assertRaisesRegex(StepStopped,'报告身份未核实'):run_request(self.root,self.request)
                p.assert_called_once()
    def test_failure_exit_and_bound_ui_report(self):
        with self.launch(self.valid,2):
            with self.assertRaises(StepStopped):run_request(self.root,self.request)
        failure={**REF,'status':'send_not_ready','error':'attachment'}
        with self.launch(failure,2):
            self.assertEqual(run_request(self.root,self.request),failure)
        with self.launch(failure,2):
            with self.assertRaises(StepStopped):run_request(self.root,self.request,require_zero=True)
    def test_timeout_single_launch(self):
        proc=Mock()
        proc.poll.side_effect=[None,0]
        with patch('product_steps.subprocess.Popen',return_value=proc) as p,patch('product_steps.time.monotonic',side_effect=[0,481]):
            with self.assertRaisesRegex(StepStopped,'禁止重发'):run_request(self.root,self.request)
            p.assert_called_once();proc.kill.assert_called_once();proc.wait.assert_called_once()
    def test_batch_delegates_same_request(self):
        from batch_workflow import NativeOps
        ops=Mock();ops.root=self.root;ops.folder=self.root/'logs'
        with patch('batch_workflow.run_request',return_value=self.valid) as run:
            self.assertEqual(NativeOps.step(ops,self.request,Mock()),self.valid)
            self.assertEqual(run.call_args.args,(self.root,self.request))
            self.assertTrue(run.call_args.kwargs['require_zero'])

class PreClickWaitTests(unittest.TestCase):
    def setUp(self):
        self.t=0
        def sleep(n):self.t+=n
        self.nav=GridNavigator(Path('.'),clock=lambda:self.t,sleep=sleep)
        self.erp=Mock(product_id=None,h=2)
        self.node={'hwnd':10,'rect':(0,0,100,100)}
        self.erp.g.GetWindowRect.return_value=self.node['rect']
        self.erp.g.WindowFromPoint.return_value=10
        self.before=Mock();self.action=Mock();self.check=Mock()
    def act(self,stop=lambda:False):
        self.nav._act(self.erp,self.node,(50,50),stop,self.action,self.before,revalidate=self.check)
    def test_transient_mouse_pause_revalidate_once(self):
        with patch('erp_hover.mouse_buttons_down',side_effect=[True,False,False,False]),patch('adaptive_wait.is_hung',return_value=False):
            self.act()
        self.check.assert_called_once();self.before.assert_called_once();self.action.assert_called_once()
    def test_held_mouse_and_hung_window_distinct(self):
        for held,hung,message in [(True,False,'鼠标按键仍'),(False,True,'智赢窗口正在')]:
            self.t=0
            with patch('erp_hover.mouse_buttons_down',return_value=held),patch('adaptive_wait.is_hung',return_value=hung):
                with self.assertRaisesRegex(NavigationStopped,message):self.act()
            self.assertGreaterEqual(self.t,15)
        self.before.assert_not_called();self.action.assert_not_called()
    def test_stop_no_click_or_intent(self):
        with patch('erp_hover.mouse_buttons_down',return_value=False),patch('adaptive_wait.is_hung',return_value=False):
            with self.assertRaisesRegex(NavigationStopped,'已请求停止'):self.act(lambda:True)
        self.before.assert_not_called();self.action.assert_not_called()
    def test_target_changed_during_wait(self):
        self.check.side_effect=NavigationStopped('target changed')
        with patch('erp_hover.mouse_buttons_down',side_effect=[True,False]),patch('adaptive_wait.is_hung',return_value=False):
            with self.assertRaisesRegex(NavigationStopped,'target changed'):self.act()
        self.before.assert_not_called();self.action.assert_not_called()
    def test_last_product_needs_no_next_card_or_price(self):
        from next_product import Card
        card=Card(0,0,100,100)
        frame=Mock(size=(200,100))
        self.erp.product_id=REF['product_id'];self.erp.pid=123
        with patch.object(self.nav,'_read',return_value=(self.node,frame)),patch('next_product.detect_cards',return_value=(card,[card])),patch('next_product.choose_next') as choose,patch.object(self.nav,'_price') as price:
            plan,_=self.nav._snapshot(self.erp,verify_prices=False,need_next=False)
        self.assertEqual(plan.product_id,REF['product_id']);self.assertIsNone(plan.target)
        choose.assert_not_called();price.assert_not_called()
    def test_after_intent_never_retry(self):
        with patch('erp_hover.mouse_buttons_down',side_effect=[False,False,True]),patch('adaptive_wait.is_hung',return_value=False):
            with self.assertRaisesRegex(NavigationStopped,'已记录意图'):self.act()
        self.before.assert_called_once();self.action.assert_not_called()

if __name__=='__main__':unittest.main()
