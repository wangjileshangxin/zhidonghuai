"""Regression for the observed URL-creation race and current composer."""
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from PIL import Image
import numpy as np
from generation_watch import address_state,reconcile_addresses,Observer,inspect_frame
from image_stage import StageError
import test_generation_v19 as old_tests

FRESH='https://www.doubao.com/chat/'
CHAT='https://www.doubao.com/chat/12345678901234'
OTHER='https://www.doubao.com/chat/98765432109876'

class AddressTransitionTests(unittest.TestCase):
    def test_fresh_to_formal_chat_allowed(self):
        self.assertEqual(reconcile_addresses(FRESH,CHAT),(CHAT.rsplit('/',1)[1],True))
    def test_canonical_address_same_chat(self):
        self.assertEqual(reconcile_addresses(CHAT,'doubao.com/chat/12345678901234/', '12345678901234'),('12345678901234',False))
    def test_equivalent_fresh(self):
        self.assertEqual(reconcile_addresses(FRESH,'doubao.com/chat'),(None,False))
    def test_different_chat_rejected(self):
        with self.assertRaises(StageError):reconcile_addresses(CHAT,OTHER)
    def test_return_to_fresh_rejected(self):
        with self.assertRaises(StageError):reconcile_addresses(CHAT,FRESH)
    def test_second_transition_rejected(self):
        with self.assertRaises(StageError):reconcile_addresses(FRESH,OTHER,'12345678901234')
    def test_unknown_url_rejected(self):
        with self.assertRaises(StageError):reconcile_addresses(FRESH,'https://doubao.com.example/chat/12345678901234')
    def test_transition_discards_torn_frame(self):
        a=Mock();a.h=1;a.g.GetClientRect.return_value=(0,0,100,100);a.g.ClientToScreen.side_effect=lambda h,pt:pt
        a.address.side_effect=[FRESH,CHAT];a.conversation_id=None
        with patch('PIL.ImageGrab.grab',return_value=Image.new('RGB',(100,100))),patch('generation_watch.inspect_frame') as vision:
            cid,v=Observer.observe(a,1)
            self.assertEqual(cid,'12345678901234');self.assertEqual(v['state'],'chat_transition');self.assertTrue(v['discarded_transition_frame']);self.assertEqual(a.conversation_id,cid)
            vision.assert_not_called()
    def test_next_frame_inspected(self):
        a=Mock();a.h=1;a.g.GetClientRect.return_value=(0,0,100,100);a.g.ClientToScreen.side_effect=lambda h,pt:pt
        a.address.side_effect=[CHAT,'doubao.com/chat/12345678901234/'];a.conversation_id='12345678901234';a.root=Path(__file__).parent
        with patch('PIL.ImageGrab.grab',return_value=Image.new('RGB',(100,100))),patch('generation_watch.inspect_frame',return_value={'state':'generating'}) as vision:
            cid,v=Observer.observe(a,1);self.assertEqual(v['state'],'generating');vision.assert_called_once()
    def test_current_composer_stop(self):
        # Real user composer crop; blank surrounding area to exclude account/chat details.
        im=Image.new('RGB',(1906,984),'white')
        im.paste(Image.open(Path(__file__).parent/'test_fixtures'/'generation_composer_v25.png'),(560,850))
        v=inspect_frame(np.asarray(im),1)
        self.assertEqual(v['state'],'generating');self.assertGreater(v['stop_score'],.9)

class RaceSequenceTests(unittest.TestCase):
    def setUp(self):
        self.f=old_tests.GenerationSequence();self.f.setUp()
    def tearDown(self):self.f.tearDown()
    def test_observed_race_then_busy_and_complete(self):
        r=self.f.watch([('12345678',{'state':'chat_transition'}),('12345678',{'state':'generating'}),('12345678',{'state':'completion_candidate','completion_evidence':'text'}),('12345678',{'state':'completion_candidate','completion_evidence':'text'})])
        self.assertEqual(r['status'],'completion_observed');self.assertTrue(r['chat_transition_seen']);self.assertTrue(r['busy_seen']);self.assertEqual(r['conversation_id'],'12345678')
    def test_first_unknown_chat_is_locked(self):
        r=self.f.watch([('12345678',{'state':'unknown'}),('87654321',{'state':'generating'})])
        self.assertEqual(r['status'],'generation_unconfirmed');self.assertIn('对话编号改变',r['error']);self.assertFalse(r['busy_seen'])
    def test_transition_alone_never_completion(self):
        r=self.f.watch([('12345678',{'state':'chat_transition'})]+[('12345678',{'state':'completion_candidate','completion_evidence':'text'})]*12)
        self.assertEqual(r['status'],'generation_unconfirmed');self.assertFalse(r['busy_seen'])
    def test_early_fresh_then_stable_chat(self):
        r=self.f.watch([(None,{'state':'unknown'}),('12345678',{'state':'generating'}),('12345678',{'state':'completion_candidate','completion_evidence':'text'}),('12345678',{'state':'completion_candidate','completion_evidence':'text'})])
        self.assertEqual(r['status'],'completion_observed');self.assertTrue(r['busy_seen'])
