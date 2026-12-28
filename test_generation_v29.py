"""Regression for the actual V0.28B first-read failure and explicit recovery."""
import unittest
from unittest.mock import Mock,patch
from pathlib import Path
from PIL import Image
import numpy as np
from generation_watch import (address_state,parse_address,resolve_native_address,
                              AddressPending,AddressRejected,Observer,run,inspect_frame)
from image_stage import StageError
from core import write_json
import test_generation_v19 as fixture

CHAT='https://doubao.com/chat/12345678901234567'
OTHER='https://doubao.com/chat/98765432101234567'
FRESH='https://doubao.com/chat/'
CID='12345678901234567'
CANDIDATE=(CID,{'state':'completion_candidate','completion_evidence':'text'})

def native(value='',pattern=None,legacy=None,text=None):
    a=Mock();a.get_value.return_value=value;a.iface_value.CurrentValue=pattern
    a.legacy_properties.return_value={'Value':legacy}
    a.iface_text.DocumentRange.GetText.return_value=text
    return a

class NativeAddressTests(unittest.TestCase):
    def test_real_address_shape(self):
        self.assertEqual(address_state('doubao.com/chat/38461026812363778'),('chat','38461026812363778'))
    def test_partial_same_domain_waits(self):
        for val in ('doubao.com/chat/3846','https://doubao.com/chat/new','doubao.com/chat/undefined','doubao.com/chat/3846…','doubao.com/chat/ 正在加载','电商白底产品图精修 - 豆包','http://doubao.com/chat/12345678901234567'):
            with self.subTest(val=val),self.assertRaises(AddressPending):address_state(val)
    def test_display_marks(self):
        state,d=parse_address('\u200e '+CHAT+'\u200f');self.assertEqual(state,('chat',CID));self.assertEqual(d['display_marks_removed'],2);self.assertNotIn(CID,str(d))
    def test_explicit_foreign_rejected(self):
        for val in ('https://evil.example/chat/'+CID,'doubao.com.evil.example/chat/'+CID,'https://doubao.com:444/chat/'+CID,'https://foo@doubao.com/chat/'+CID):
            with self.subTest(val=val),self.assertRaises(AddressRejected):address_state(val)
    def test_primary_fast_path(self):
        a=native(CHAT);state,d=resolve_native_address(a)
        self.assertEqual(state,('chat',CID));self.assertEqual(d['source'],'get_value');a.legacy_properties.assert_not_called()
    def test_alternate_legacy_recovers(self):
        state,d=resolve_native_address(native('豆包 - 加载中',None,CHAT,CHAT))
        self.assertEqual(state,('chat',CID));self.assertEqual(d['source'],'alternate_native')
        self.assertNotIn(CID,str(d))
    def test_read_exception_recovers(self):
        a=native(pattern=CHAT);a.get_value.side_effect=RuntimeError('UIA transient')
        self.assertEqual(resolve_native_address(a)[0],('chat',CID))
    def test_alternate_conflict_waits(self):
        with self.assertRaises(AddressPending) as e:resolve_native_address(native('',CHAT,OTHER))
        self.assertEqual(e.exception.kind,'native_address_conflict')
    def test_alternate_foreign_stops(self):
        with self.assertRaises(AddressRejected):resolve_native_address(native('',CHAT,'https://example.com'))
    def test_primary_foreign_not_overridden(self):
        a=native('https://example.com',CHAT,CHAT)
        with self.assertRaises(AddressRejected):resolve_native_address(a)
        a.legacy_properties.assert_not_called()
    def test_unavailable_sources_have_diagnostics(self):
        with self.assertRaises(AddressPending) as e:resolve_native_address(native('doubao.com/chat/new'))
        self.assertEqual(len(e.exception.diagnostic['reads']),4)
    def test_torn_first_formal_read_not_bound(self):
        a=Mock();a.h=1;a.g.GetClientRect.return_value=(0,0,100,100);a.g.ClientToScreen.side_effect=lambda h,pt:pt
        a.address.side_effect=[CHAT,AddressPending('native_address_unconfirmed')];a.conversation_id=None
        with patch('PIL.ImageGrab.grab',return_value=Image.new('RGB',(100,100))),patch('generation_watch.inspect_frame') as vision:
            with self.assertRaises(AddressPending):Observer.observe(a,1)
            self.assertIsNone(a.conversation_id);vision.assert_not_called()
    def test_latest_screenshot_generating(self):
        im=Image.new('RGB',(1908,1000),'white')
        im.paste(Image.open(Path(__file__).parent/'test_fixtures/generation_composer_v29.png'),(560,860))
        v=inspect_frame(np.array(im),1);self.assertEqual(v['state'],'generating');self.assertGreater(v['stop_score'],.95)

class RecoveryTests(unittest.TestCase):
    def setUp(self):self.f=fixture.GenerationSequence();self.f.setUp()
    def tearDown(self):self.f.tearDown()
    def recovery(self,states,resume=True):
        self.f.o.observe.side_effect=states
        return run(self.f.f.root,self.f.c['job'].name,'fresh',lambda *a,**k:self.f.o,timeout=8,clock=lambda:self.f.t,sleep=self.f.sleep,resume=resume)
    def previous(self,bound=None):
        c=self.f.c
        out={'status':'generation_unconfirmed','job_id':c['job'].name,'run_id':'fresh','product_id':c['product_id'],'count':c['count'],'error':'old first-read failure','busy_seen':False}
        if bound:out['conversation_id']=bound
        write_json(c['job']/'generation.json',out)
    def test_old_sent_task_recovers_without_resend(self):
        self.previous()
        r=self.recovery([CANDIDATE,CANDIDATE])
        self.assertEqual(r['status'],'completion_observed');self.assertFalse(r['busy_seen']);self.assertEqual(r['completion_basis'],'operator_selected_current_chat')
        self.assertEqual(r['previous_observation']['error'],'old first-read failure')
    def test_recovery_while_busy(self):
        self.previous();r=self.recovery([(CID,{'state':'generating'}),CANDIDATE,CANDIDATE])
        self.assertEqual(r['status'],'completion_observed');self.assertTrue(r['busy_seen'])
    def test_recovery_cannot_switch_bound_chat(self):
        self.previous('98765432101234567')
        self.assertEqual(self.recovery([CANDIDATE,CANDIDATE])['status'],'generation_unconfirmed')
    def test_recovery_rejects_fresh(self):
        self.previous();r=self.recovery([(None,{'state':'unknown'})]);self.assertIn('正式对话',r['error'])
    def test_recovery_no_duplicate_download(self):
        self.previous();write_json(self.f.c['job']/'visual_download.json',{'click_intent':True})
        with self.assertRaises(StageError):self.recovery([])
        self.f.o.observe.assert_not_called()
    def test_recovery_ignores_single_completion(self):
        self.previous();r=self.recovery([CANDIDATE,AddressPending('native_address_unconfirmed'),CANDIDATE,(CID,{'state':'unknown'})]);self.assertEqual(r['status'],'generation_unconfirmed')
    def test_regular_auto_still_rejects_old_idle_completion(self):
        r=self.recovery([CANDIDATE]*12,resume=False);self.assertEqual(r['status'],'generation_unconfirmed')
    def test_pending_diagnosis_and_recovery(self):
        r=self.recovery([AddressPending('native_address_unconfirmed',{'reads':[{'source':'get_value','kind':'address_partial'}]}),(CID,{'state':'generating'}),CANDIDATE,CANDIDATE],resume=False)
        self.assertEqual(r['status'],'completion_observed');self.assertEqual(r['address_wait_count'],1);self.assertEqual(r['observations'][0]['address_diagnostic']['reads'][0]['kind'],'address_partial')
    def test_recovery_refuses_completed_record(self):
        self.previous();self.recovery([CANDIDATE,CANDIDATE])
        with self.assertRaises(StageError):self.recovery([])

class WorkbenchRecoveryTests(unittest.TestCase):
    def test_recovery_button_uses_monitor_not_paste_or_return(self):
        import tempfile
        from workflow_console import App
        with tempfile.TemporaryDirectory() as td:
            c={'job':Path(td),'count':1};write_json(c['job']/'generation.json',{'status':'generation_unconfirmed'})
            a={'status':'send_dispatched_unverified','send_dispatched':True,'run_id':'test','job_id':'job'}
            app=Mock();app.busy=False
            with patch('image_stage.load_job',return_value=c),patch('draft_flow.status',return_value={'next_action':'collect','status':a['status']}),patch('auto_draft.load_state',return_value=a),patch('workflow_console.messagebox.askyesno',return_value=True):
                App.resume_draft(app)
            app.start_generation_watch.assert_called_once_with(a,resume=True)
            app.start_auto_draft.assert_not_called();app.return_images.assert_not_called()
    def test_recovery_cancel_does_nothing(self):
        import tempfile
        from workflow_console import App
        with tempfile.TemporaryDirectory() as td:
            a={'status':'send_dispatched_unverified','send_dispatched':True};app=Mock();app.busy=False
            with patch('image_stage.load_job',return_value={'job':Path(td),'count':1}),patch('draft_flow.status',return_value={'next_action':'collect','status':a['status']}),patch('auto_draft.load_state',return_value=a),patch('workflow_console.messagebox.askyesno',return_value=False):
                App.resume_draft(app)
            app.start_generation_watch.assert_not_called();app.start_auto_draft.assert_not_called();app.return_images.assert_not_called()
