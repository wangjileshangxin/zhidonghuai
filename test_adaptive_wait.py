import unittest, tempfile, types, sys, json
from pathlib import Path
from unittest.mock import patch, Mock
import adaptive_wait as a
import task04b86_engine as b
from task03_start import verified
from workflow_integrated import run_child
from task02f2 import ready_state
class Clock:
    def __init__(self):self.t=0;self.sleeps=[]
    def now(self):return self.t
    def sleep(self,n):self.sleeps.append(n);self.t+=n

class WaitTests(unittest.TestCase):
    def test_schedule(self):self.assertEqual([a.delay_for(i) for i in range(7)],[.25,.5,1,2,3,4,4])
    def test_quick_ready_no_sleep(self):
        c=Clock();self.assertTrue(a.wait_responsive(1,lambda:None,hung=lambda h:False,clock=c.now,sleep=c.sleep));self.assertEqual(c.t,0)
    def test_variable_stall(self):
        for t in (.2,2.5,11,47):
            c=Clock();self.assertTrue(a.wait_responsive(1,lambda:None,60,hung=lambda h:c.t<t,clock=c.now,sleep=c.sleep));self.assertGreaterEqual(c.t,t);self.assertLessEqual(c.t,t+4)
    def test_permanent_stall(self):
        c=Clock();self.assertFalse(a.wait_responsive(1,lambda:None,17,hung=lambda h:True,clock=c.now,sleep=c.sleep));self.assertEqual(c.t,17)
    def test_guard_fails_immediately(self):
        c=Clock();g=Mock(side_effect=[None,RuntimeError('identity changed')]);
        with self.assertRaises(RuntimeError):a.wait_responsive(1,g,60,hung=lambda h:True,clock=c.now,sleep=c.sleep)
        self.assertEqual(c.t,.25)
    def test_verification_fast(self):
        c=Clock();self.assertTrue(a.pause(180,20,verified=True,clock=c.now,sleep=c.sleep));self.assertEqual(c.t,.35)
    def test_no_overshoot(self):
        c=Clock();self.assertFalse(a.pause(.1,30,clock=c.now,sleep=c.sleep));self.assertEqual(c.t,.1)
    def test_read_only_focus_wait(self):
        c=Clock();m=Mock(side_effect=[None,None,None,'address']);self.assertEqual(a.wait_value(m,lambda:None,20,clock=c.now,sleep=c.sleep),'address');self.assertEqual(m.call_count,4);self.assertEqual(c.t,1.75)
    def test_focus_timeout(self):
        c=Clock();self.assertIsNone(a.wait_value(lambda:None,lambda:None,8,clock=c.now,sleep=c.sleep));self.assertEqual(c.t,8)
    def test_focus_value_after_deadline_not_accepted(self):
        c=Clock();def_read=lambda:(c.sleep(21) or 'address');self.assertIsNone(a.wait_value(def_read,lambda:None,20,clock=c.now,sleep=c.sleep))
    def test_ocr_reused(self):
        mock=Mock();mod=types.SimpleNamespace(RapidOCR=mock)
        with patch.dict(sys.modules,{'rapidocr_onnxruntime':mod}),patch.object(a,'_ocr_engine',None):
            self.assertIs(a.get_ocr_engine(),a.get_ocr_engine());mock.assert_called_once()
    def test_product_loading_not_verified(self):
        self.assertEqual(ready_state([{'text':'983515690','score':.99}],[{'text':'读取产品数据','score':.99}]),('loading',None))
    def test_report_requires_two_matching_triples(self):
        p='983515690';good={'state':'verified','tab_ids':[p],'body_ids':[p],'sale_ids':[p]};r={'status':'detail_id_verified','product_id':p,'history':[good]};self.assertFalse(verified(r));r['history'].append(good.copy());self.assertTrue(verified(r));r['history'][1]['sale_ids']=['123456789'];self.assertFalse(verified(r))
    def test_archive_watchdog_kills_worker_not_erp(self):
        import subprocess
        with tempfile.TemporaryDirectory() as t:
            r=Path(t);exe=r/'.venv'/'Scripts'/'python.exe';exe.parent.mkdir(parents=True);exe.touch();(r/'data').mkdir();(r/'data'/'task03e6_run.json').write_text('{"phase":"detail"}')
            proc=Mock();proc.wait.side_effect=[subprocess.TimeoutExpired('worker',420),0]
            with patch('workflow_integrated.subprocess.Popen',return_value=proc) as pp:
                self.assertEqual(run_child(r,'task03_start.py',r/'log.txt'),124);pp.assert_called_once();proc.kill.assert_called_once()
            report=json.loads((r/'data'/'task03e6_run.json').read_text());self.assertEqual(report['status'],'watchdog_timeout');self.assertEqual(report['phase'],'detail')

class BrowserTests(unittest.TestCase):
    target={'hwnd':123,'pid':456,'browser_exe':r'C:\test\SunBrowser.exe'}
    def snapshot(self,ready=False,*,err=None,pid=456,foreground=True,platform='豆包',recognized=True):
        diag={'hwnd':123,'pid':pid,'foreground':foreground,'chrome_address_count':int(ready or recognized)}
        page={'hwnd':123,'pid':pid,'foreground':foreground,'platform':platform,'address_verified':True,'browser':'adspower','browser_exe':self.target['browser_exe'],'state':'page_controls_unverified','document_detected':False,'composer_detected':False,'login_indicator_present':False,'verification_indicator_present':False}
        return {'pages':[page] if ready else [],'scan_errors':[err] if err else [],'window_diagnostics':[diag]}
    def run_engine(self,scans,visual=None):
        from contextlib import ExitStack
        c=Clock(); open_page=Mock(return_value=True);last=[None]; it=iter(scans)
        def probe(**kw):
            try:last[0]=next(it)
            except StopIteration:pass
            return last[0]
        v={'status':'visual_composer_detected','placeholder_rect':[1,2,3,4],'toolbar_rect':[5,6,7,8]}
        with ExitStack() as s:
            for target,value in [('validate_job',({'product_id':'983515690','count':3},{'primary':'豆包','mode':'doubao'})),('load_browser',{'browser':'adspower','exe':''}),('resolve_browser',None),('bring_browser',True),('local_screenshot',{'status':'saved_local_only','filename':'x.png','screen_origin':[0,0]})]:s.enter_context(patch.object(b,target,return_value=value))
            s.enter_context(patch.object(b,'probe',side_effect=probe));s.enter_context(patch.object(b,'visual_check',side_effect=visual) if visual else patch.object(b,'visual_check',return_value=v))
            s.enter_context(patch('fixed_dialogs.role_id',return_value=None))
            s.enter_context(patch('task04_ads.select_running_window',return_value=self.target));s.enter_context(patch('task04_ads.open_in_running_window',open_page));s.enter_context(patch.object(b.time,'monotonic',c.now));s.enter_context(patch.object(b.time,'sleep',c.sleep))
            result=b.check(Path('.'))
        return result,c,open_page
    def test_existing_page_fast(self):
        r,c,o=self.run_engine([self.snapshot(True)]);self.assertEqual(r['status'],'visual_ready_unverified');self.assertEqual(c.t,.5);o.assert_not_called();self.assertFalse(r['action_authorized'])
    def test_slow_page_after_navigation(self):
        empty=self.snapshot(False);ready=self.snapshot(True);r,c,o=self.run_engine([empty]*5+[self.snapshot(False,err='browser_not_responding')]*12+[ready]*3);self.assertEqual(r['status'],'visual_ready_unverified');o.assert_called_once();self.assertGreater(c.t,20);self.assertLess(c.t,180)
    def test_stalled_existing_page_reused(self):
        r,c,o=self.run_engine([self.snapshot(False,err='browser_not_responding',recognized=False)]*8+[self.snapshot(True)]*3);self.assertEqual(r['status'],'visual_ready_unverified');o.assert_not_called()
    def test_persistent_stall_no_navigation(self):
        r,c,o=self.run_engine([self.snapshot(False,err='browser_not_responding',recognized=False)]);self.assertEqual(r['status'],'browser_stall_unverified');o.assert_not_called();self.assertLessEqual(c.t,185.1)
    def test_ui_lost_after_verified_then_recovered(self):
        r,c,o=self.run_engine([self.snapshot(True),self.snapshot(False,recognized=False),self.snapshot(False,err='uia_probe_timeout',recognized=False),self.snapshot(True),self.snapshot(True)]);self.assertEqual(r['status'],'visual_ready_unverified');o.assert_not_called();self.assertEqual(r['readiness_attempts'],4)
    def test_identity_change_stops(self):
        r,c,o=self.run_engine([self.snapshot(True),self.snapshot(False,pid=999)]);self.assertNotEqual(r['status'],'visual_ready_unverified');o.assert_not_called()
    def test_no_ready_not_success(self):
        r,c,o=self.run_engine([self.snapshot(True)],visual=lambda *a,**kw:{'status':'visual_unverified'});self.assertEqual(r['status'],'page_load_timeout');self.assertFalse(r.get('visual_ready',False));o.assert_not_called()
    def test_login_required_not_success(self):
        x=self.snapshot(True);x['pages'][0]['login_indicator_present']=True;r,c,o=self.run_engine([x]);self.assertEqual(r['status'],'login_indicator_present');self.assertFalse(r.get('visual_ready',False))
if __name__=='__main__':unittest.main()
