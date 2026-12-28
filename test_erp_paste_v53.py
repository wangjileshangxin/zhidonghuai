"""V0.52C live report regression: title written, short title remained blank."""
import ctypes,unittest,tempfile
from pathlib import Path
from unittest.mock import Mock,patch
from copy_native_v39 import ERP,NativeClipboard
from test_erp_language_v52 import nodes
from copy_contract_v39 import field_values

class PasteTests(unittest.TestCase):
    def make(self,aid='txtBrief',old='',expected='Short title'):
        e=ERP.__new__(ERP);e.field_diagnostics={};e.field_progress=None
        _,fields,_=nodes();n=fields[aid]
        e.ensure_visible=Mock(return_value=n);e.english=Mock();e.guarded_wait=Mock();e.focused=Mock(return_value=n['hwnd'])
        e.value=old;e.expected=expected;e.read_field=Mock(side_effect=lambda *a,**k:e.value)
        e.dispatch_field=Mock()
        return e,n
    def test_first_paste_success_confirmed_once(self):
        e,n=self.make()
        e.dispatch_field.side_effect=lambda *a:setattr(e,'value',e.expected)
        e.apply_one('txtBrief',e.expected,'')
        self.assertEqual(e.dispatch_field.call_count,1)
        self.assertEqual(e.field_diagnostics['txtBrief']['paste_attempts'][0]['result'],'verified')
        self.assertTrue(any(c.kwargs.get('preserve_clipboard') for c in e.read_field.call_args_list))
        self.assertTrue(any(c.kwargs.get('keep_focus') and not c.kwargs.get('preserve_clipboard') for c in e.read_field.call_args_list))
    def test_short_title_second_attempt_recovers(self):
        e,n=self.make()
        def dispatch(n,v,mode):
            if mode=='ctrl_v_slow':e.value=v
        e.dispatch_field.side_effect=dispatch
        e.apply_one('txtBrief',e.expected,'')
        self.assertEqual([c.args[2] for c in e.dispatch_field.call_args_list],['ctrl_v','ctrl_v_slow'])
        self.assertEqual([x['result'] for x in e.field_diagnostics['txtBrief']['paste_attempts']],['unchanged','verified'])
    def test_delay_without_repeating(self):
        e,n=self.make()
        # preflight, pre-dispatch, initial old, then delayed content and confirmation
        e.read_field.side_effect=['','','',e.expected,e.expected]
        e.apply_one('txtBrief',e.expected,'')
        self.assertEqual(e.dispatch_field.call_count,1)
    def test_fallback_single_line_literal(self):
        e,n=self.make(expected='Sensor + A% {X}')
        e.dispatch_field.side_effect=lambda n,v,mode:setattr(e,'value',v) if mode=='unicode_literal' else None
        e.apply_one('txtBrief',e.expected,'')
        self.assertEqual([c.args[2] for c in e.dispatch_field.call_args_list],['ctrl_v','ctrl_v_slow','shift_insert','unicode_literal'])
    def test_multiline_no_typing(self):
        e,n=self.make('txtBullet',expected='First\nSecond')
        with self.assertRaisesRegex(RuntimeError,'多种输入方式'):e.apply_one('txtBullet',e.expected,'')
        self.assertEqual([c.args[2] for c in e.dispatch_field.call_args_list],['ctrl_v','ctrl_v_slow','shift_insert'])
    def test_paste_unexpected_partial_never_repeats(self):
        e,n=self.make()
        e.dispatch_field.side_effect=lambda *a:setattr(e,'value','Short')
        with self.assertRaisesRegex(RuntimeError,'非预期'):e.apply_one('txtBrief',e.expected,'')
        self.assertEqual(e.dispatch_field.call_count,1)
    def test_mismatch_confirmation_stops(self):
        e,n=self.make()
        e.read_field.side_effect=['','',e.expected,'not expected']
        with self.assertRaisesRegex(RuntimeError,'二次读回'):e.apply_one('txtBrief',e.expected,'')
        self.assertEqual(e.dispatch_field.call_count,1)
    def test_focus_failure_never_retries(self):
        e,n=self.make();e.dispatch_field.side_effect=RuntimeError('焦点变化')
        with self.assertRaisesRegex(RuntimeError,'焦点变化'):e.apply_one('txtBrief',e.expected,'')
        self.assertEqual(e.dispatch_field.call_count,1)
    def test_unknown_read_never_retries(self):
        e,n=self.make();e.read_field.side_effect=['','',RuntimeError('无法读取')]
        with self.assertRaisesRegex(RuntimeError,'无法读取'):e.apply_one('txtBrief',e.expected,'')
        self.assertEqual(e.dispatch_field.call_count,1)
    def test_existing_expected_not_pasted(self):
        e,n=self.make()
        e.read_field.side_effect=['',e.expected]
        e.apply_one('txtBrief',e.expected,'')
        e.dispatch_field.assert_not_called()
    def test_changed_original_before_retry_stops(self):
        e,n=self.make()
        e.read_field.side_effect=['','','','','Changed outside']
        with self.assertRaisesRegex(ValueError,'重试前'):e.apply_one('txtBrief',e.expected,'')
        self.assertEqual(e.dispatch_field.call_count,1)
    def test_preserving_clipboard_capture_requires_new_sequence(self):
        c=NativeClipboard.__new__(NativeClipboard)
        c.seq=Mock(side_effect=[7,7,8]);c.get=Mock(return_value='copied')
        c.set=Mock(side_effect=AssertionError('preserving read must not mutate'))
        k=Mock();guard=Mock()
        with patch('copy_native_v39.time.sleep'):
            self.assertEqual(c.capture(k,guard,attempts=3,preserve=True),'copied')
        c.set.assert_not_called()
        self.assertEqual([x.args[0] for x in k.send_keys.call_args_list],['^a','^c'])
    def test_unicode_literal_is_not_command(self):
        e,n=self.make(expected='A+%{中}')
        e.field_binding=Mock(return_value=n['hwnd'])
        sent=[]
        u=Mock()
        u.GetAsyncKeyState.return_value=0
        def record(count,events,size):
            sent.append((events[0].event.ki.wScan,events[0].event.ki.dwFlags,events[1].event.ki.dwFlags));return count
        u.SendInput.side_effect=record
        with patch.object(ctypes,'windll',Mock(user32=u),create=True):e.type_literal(n,e.expected)
        self.assertEqual(sent,[(ord(c),4,6) for c in e.expected])
        with self.assertRaises(ValueError):e.type_literal(n,'first\nsecond')
    def test_clipboard_rechecked_after_selection(self):
        e,n=self.make();e.focus_field=Mock();e.field_binding=Mock(return_value=n['hwnd'])
        e.keyboard=Mock();e.clip=Mock();e.clip.set.return_value=1;e.clip.seq.return_value=2
        with self.assertRaisesRegex(ValueError,'剪贴板'):ERP.dispatch_field(e,n,e.expected,'ctrl_v')
        e.keyboard.send_keys.assert_called_once_with('^a',pause=.1)

class ResumeTests(unittest.TestCase):
    def test_partial_history_skips_title_and_retries_short_title(self):
        from test_amazon_copy_v39 import FakeERP
        from test_copy_task_router_v51 import task,ID1,PID,URL
        from amazon_copy_flow import run
        from core import write_json
        prior=task()
        values=field_values(prior['result'])
        prior.update(status='erp_write_incomplete',phase='write_erp',write_started=True,before_fields={k:'' for k in values},
                     expected_fields=values,written_fields=['txtTitle'],writing_field='txtBrief')
        class Replayed(FakeERP):
            def __init__(self):
                super().__init__();self.values['txtTitle']=values['txtTitle'];self.attempt_modes=[]
            def apply_one(self,key,value,old):
                native,n=PasteTests().make(key,old,value)
                def dispatch(n,v,mode):
                    self.attempt_modes.append((key,mode))
                    if key!='txtBrief' or mode=='ctrl_v_slow':native.value=v
                native.dispatch_field.side_effect=dispatch
                native.apply_one(key,value,old)
                super().apply_one(key,value,old)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);write_json(root/'data'/'copy_history'/ID1/'report.json',prior)
            e=Replayed();no=Mock(side_effect=AssertionError('no new AI call'))
            result=run(root,erp_factory=lambda _:e,browser_factory=no,public_fetch=no)
            self.assertEqual(result['status'],'submission_ui_completed')
            self.assertEqual(e.writes,['txtBrief','txtKeys','txtBullet','txtIntro']);self.assertEqual(e.clicks,1)
            self.assertEqual(e.attempt_modes[:2],[('txtBrief','ctrl_v'),('txtBrief','ctrl_v_slow')])
            no.assert_not_called()
            self.assertEqual(run(root,erp_factory=lambda _:e,browser_factory=no,public_fetch=no)['status'],'already_saved')
            self.assertEqual(e.clicks,1)
    def test_only_proven_unchanged_field_allows_others_and_no_submit(self):
        from copy_native_v39 import FieldPasteUnchanged
        from test_amazon_copy_v39 import FakeERP
        from test_copy_task_router_v51 import task,ID1
        from amazon_copy_flow import run
        from core import write_json
        class E(FakeERP):
            blocked=True
            def apply_one(self,k,v,old):
                if k=='txtBrief' and self.blocked:raise FieldPasteUnchanged('verified unchanged')
                super().apply_one(k,v,old)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);write_json(root/'data'/'copy_history'/ID1/'report.json',task())
            e=E();no=Mock(side_effect=AssertionError('no AI'))
            r=run(root,erp_factory=lambda _:e,browser_factory=no,public_fetch=no)
            self.assertEqual(r['status'],'erp_write_incomplete')
            self.assertEqual(e.writes,['txtTitle','txtKeys','txtBullet','txtIntro'])
            self.assertEqual(list(r['failed_fields']),['txtBrief']);self.assertEqual(e.clicks,0)
            e.blocked=False
            r=run(root,erp_factory=lambda _:e,browser_factory=no,public_fetch=no)
            self.assertEqual(r['status'],'submission_ui_completed')
            self.assertEqual(e.writes,['txtTitle','txtKeys','txtBullet','txtIntro','txtBrief'])
            self.assertEqual(e.clicks,1);no.assert_not_called()
if __name__=='__main__':unittest.main()
