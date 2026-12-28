"""Regression for real Doubao /chat/local_... transition after sending."""
import unittest
from unittest.mock import Mock,patch
from pathlib import Path
import numpy as np
from PIL import Image
from generation_watch import (address_state,chat_id,resolve_native_address,Observer,
                              reconcile_addresses,inspect_frame,AddressPending,AddressRejected,run)
from image_stage import StageError
from core import write_json
from test_generation_v29 import native,CHAT,CID,CANDIDATE,FRESH
import test_generation_v19 as fixture

LOCAL_ID='local_3012431201832171'
LOCAL='https://doubao.com/chat/'+LOCAL_ID
ALT_ID='local_3012431201832172'
ALT='https://doubao.com/chat/'+ALT_ID
BUSY=(None,{'state':'local_generating','local_id':LOCAL_ID})
WAIT=(None,{'state':'local_waiting','local_id':LOCAL_ID})
FORMAL_BUSY=(CID,{'state':'generating'})

class LocalAddressTests(unittest.TestCase):
    def test_actual_route_with_and_without_scheme(self):
        for value in (LOCAL,LOCAL[8:],LOCAL+'/'):
            self.assertEqual(address_state(value),('local',LOCAL_ID))
            self.assertIsNone(chat_id(value))
    def test_invalid_local_not_accepted(self):
        for value in ('https://doubao.com/chat/local_123','https://doubao.com/chat/local_abc',LOCAL+'?x=1',LOCAL+'#x','http://doubao.com/chat/'+LOCAL_ID):
            with self.subTest(value=value),self.assertRaises(AddressPending):address_state(value)
    def test_foreign_local_rejected(self):
        for value in ('https://example.com/chat/'+LOCAL_ID,'https://doubao.com:444/chat/'+LOCAL_ID):
            with self.assertRaises(AddressRejected):address_state(value)
    def test_native_local_primary_and_alternate(self):
        for a in (native(LOCAL),native('',LOCAL,LOCAL,LOCAL)):
            state,d=resolve_native_address(a);self.assertEqual(state,('local',LOCAL_ID));self.assertNotIn(LOCAL_ID,str(d))
    def test_native_local_formal_conflict(self):
        with self.assertRaises(AddressPending):resolve_native_address(native('',LOCAL,CHAT))
    def test_allowed_route_transitions(self):
        self.assertEqual(reconcile_addresses(FRESH,LOCAL),(LOCAL_ID,True))
        self.assertEqual(reconcile_addresses(LOCAL,LOCAL),(LOCAL_ID,False))
        self.assertEqual(reconcile_addresses(LOCAL,CHAT),(CID,True))
    def test_disallowed_route_transitions(self):
        for a,b,bound in [(LOCAL,ALT,None),(LOCAL,FRESH,None),(CHAT,LOCAL,None),(LOCAL,CHAT,CID)]:
            with self.subTest(a=a,b=b),self.assertRaises(StageError):reconcile_addresses(a,b,bound)

class LocalVisualTests(unittest.TestCase):
    def setUp(self):
        self.o=Mock();self.o.conversation_id=None;self.o.h=1
        self.o.g.GetClientRect.return_value=(0,0,1905,984)
        self.o.g.ClientToScreen.side_effect=lambda h,pt:pt
        self.o.root=Path(__file__).parent
        self.im=Image.new('RGB',(1905,984),'white')
        self.im.paste(Image.open(self.o.root/'test_fixtures/generation_local_composer_v32.png'),(560,860))
    def observe(self,a,b,vision=None):
        self.o.address.side_effect=[a,b]
        with patch('PIL.ImageGrab.grab',return_value=self.im):
            if vision is None:return Observer.observe(self.o,1)
            with patch('generation_watch.inspect_frame',return_value=vision) as m:
                r=Observer.observe(self.o,1);self.vision=m
                return r
    def test_real_composer_stop_detected(self):
        self.assertEqual(inspect_frame(np.asarray(self.im),1)['state'],'generating')
        self.assertEqual(self.observe(LOCAL,LOCAL),BUSY[:1]+({**BUSY[1],'discarded_transition_frame':False},))
        self.assertIsNone(self.o.conversation_id)
    def test_local_never_accepts_completed_image(self):
        cid,v=self.observe(LOCAL,LOCAL,{'state':'completion_candidate'})
        self.assertIsNone(cid);self.assertEqual(v['state'],'local_waiting')
        self.assertIsNone(self.o.conversation_id)
    def test_fresh_to_local_torn_frame_discarded(self):
        cid,v=self.observe(FRESH,LOCAL,{'state':'generating'})
        self.vision.assert_not_called();self.assertIsNone(cid);self.assertTrue(v['discarded_transition_frame']);self.assertEqual(v['state'],'local_waiting')
    def test_local_to_formal_torn_frame_discarded(self):
        cid,v=self.observe(LOCAL,CHAT,{'state':'completion_candidate'})
        self.vision.assert_not_called();self.assertEqual(cid,CID);self.assertEqual(v['state'],'chat_transition');self.assertEqual(v['local_transition_from'],LOCAL_ID)
    def test_local_id_change_during_frame_rejected(self):
        with self.assertRaises(StageError):self.observe(LOCAL,ALT,{'state':'generating'})

class LocalWatchTests(unittest.TestCase):
    def setUp(self):self.f=fixture.GenerationSequence();self.f.setUp()
    def tearDown(self):self.f.tearDown()
    def watch(self,seq,timeout=120):
        return self.f.watch(seq,timeout)
    def test_wait_over_twenty_seconds_then_formal_busy_and_complete(self):
        r=self.watch([BUSY]*35+[FORMAL_BUSY,CANDIDATE,CANDIDATE])
        self.assertEqual(r['status'],'completion_observed',r.get('error'))
        self.assertGreater(self.f.t,70);self.assertEqual(r['local_observation_count'],35)
        self.assertTrue(r['formal_busy_seen']);self.assertEqual(r['conversation_id'],CID);self.assertEqual(r['address_wait_count'],0)
    def test_short_completion_with_continuous_local_busy(self):
        r=self.watch([BUSY]*12+[(CID,{'state':'chat_transition','local_transition_from':LOCAL_ID}),CANDIDATE,CANDIDATE])
        self.assertEqual(r['status'],'completion_observed',r.get('error'));self.assertTrue(r['local_busy_carried_to_formal'])
        self.assertEqual(r['completion_basis'],'observed_local_busy_then_formal_complete');self.assertFalse(r['formal_busy_seen'])
        self.assertNotIn(LOCAL_ID,str(r))
    def test_remains_local_at_total_budget(self):
        r=self.watch([BUSY]*100,timeout=30)
        self.assertEqual(self.f.t,30);self.assertEqual(r['status'],'generation_unconfirmed');self.assertNotIn('conversation_id',r)
        self.assertFalse(r['busy_seen']);self.f.o.reveal_latest.assert_not_called()
    def test_pending_gap_clears_local_busy_proof(self):
        r=self.watch([BUSY,AddressPending('native_address_unconfirmed')]+[CANDIDATE]*10,timeout=7)
        self.assertEqual(r['status'],'generation_unconfirmed');self.assertFalse(r['local_busy_carried_to_formal'])
    def test_pending_gap_then_formal_busy_still_passes(self):
        r=self.watch([BUSY,AddressPending('native_address_unconfirmed'),FORMAL_BUSY,CANDIDATE,CANDIDATE])
        self.assertEqual(r['status'],'completion_observed');self.assertFalse(r['local_busy_carried_to_formal']);self.assertTrue(r['formal_busy_seen'])
    def test_no_busy_cannot_use_old_result(self):
        r=self.watch([WAIT]*12+[CANDIDATE]*10,timeout=28)
        self.assertEqual(r['status'],'generation_unconfirmed');self.assertFalse(r['busy_seen'])
    def test_local_route_changed(self):
        r=self.watch([BUSY,(None,{'state':'local_generating','local_id':ALT_ID}),CANDIDATE,CANDIDATE])
        self.assertEqual(r['status'],'generation_unconfirmed');self.assertIn('临时对话编号改变',r['error'])
    def test_wrong_local_transition(self):
        r=self.watch([BUSY,(CID,{'state':'chat_transition','local_transition_from':ALT_ID}),CANDIDATE,CANDIDATE])
        self.assertEqual(r['status'],'generation_unconfirmed')
    def test_fresh_after_local_stops(self):
        r=self.watch([BUSY,(None,{'state':'unknown'}),CANDIDATE,CANDIDATE])
        self.assertEqual(r['status'],'generation_unconfirmed');self.assertIn('空白页',r['error'])
    def test_formal_then_local_stops(self):
        r=self.watch([FORMAL_BUSY,BUSY,CANDIDATE,CANDIDATE])
        self.assertEqual(r['status'],'generation_unconfirmed');self.assertEqual(r['conversation_id'],CID)
    def test_unknown_after_local_still_bounded(self):
        r=self.watch([BUSY]*15+[AddressPending('native_address_unconfirmed')]*100)
        self.assertEqual(r['status'],'generation_unconfirmed');self.assertEqual(self.f.t,50)
    def test_foreign_after_local_stops(self):
        r=self.watch([BUSY,AddressRejected(),CANDIDATE,CANDIDATE])
        self.assertEqual(r['status'],'generation_unconfirmed');self.assertEqual(self.f.t,2)
    def test_resume_does_not_accept_local(self):
        c=self.f.c
        write_json(c['job']/'generation.json',{'status':'generation_unconfirmed','job_id':c['job'].name,'run_id':'fresh','product_id':c['product_id'],'count':c['count']})
        self.f.o.observe.return_value=BUSY
        r=run(self.f.f.root,c['job'].name,'fresh',lambda *a,**k:self.f.o,resume=True,timeout=5,clock=lambda:self.f.t,sleep=self.f.sleep)
        self.assertEqual(r['status'],'generation_unconfirmed');self.assertFalse(r['busy_seen'])

if __name__=='__main__':unittest.main()
