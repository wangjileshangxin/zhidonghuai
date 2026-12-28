import unittest
from pathlib import Path
from PIL import Image
import numpy as np
from generation_watch import address_state,AddressPending,completion_text,inspect_frame
from image_stage import StageError
import test_generation_v25 as prior
import test_generation_v19 as old

class AddressGraceTests(unittest.TestCase):
    def test_empty_and_loading_values(self):
        for v in ('',None,'about:blank','https://doubao.com/','https://doubao.com/chat/?x=1','地址栏'):
            with self.subTest(v=v),self.assertRaises(AddressPending):address_state(v)
    def test_formal_chat_query_does_not_change_identity(self):
        self.assertEqual(address_state("https://doubao.com/chat/12345678?x=1#fragment"),("chat","12345678"))
    def test_other_site_still_stops(self):
        for v in ('https://example.com','https://doubao.com.example/chat/12345678','https://bad@doubao.com/chat/'):
            with self.subTest(v=v),self.assertRaises(StageError) as e:address_state(v)
            self.assertNotIsInstance(e.exception,AddressPending)
    def test_complete_new_real_caption(self):
        rgb=np.asarray(Image.open(Path(__file__).parent/'test_fixtures/generation_complete_v26.png').convert('RGB'))
        self.assertEqual(inspect_frame(rgb,1)['state'],'completion_candidate')
        self.assertEqual(inspect_frame(rgb,2)['state'],'idle_unconfirmed')
    def test_positive_text_and_counts(self):
        for text in ('已完成本批 1 张白底产品图。','已按顺序完成 1 张白底精修图','本批已完成1张白底图片'):
            self.assertTrue(completion_text(text,1))
            self.assertFalse(completion_text(text,2))
    def test_negations_or_extra_sentences_rejected(self):
        for text in ('尚未完成本批 1 张白底产品图','如果已完成本批1张白底产品图','已完成本批11张白底产品图'):
            self.assertFalse(completion_text(text,1))

class WatchGraceTests(unittest.TestCase):
    def setUp(self):self.f=old.GenerationSequence();self.f.setUp()
    def tearDown(self):self.f.tearDown()
    def test_pending_then_busy_complete(self):
        cid='12345678'
        r=self.f.watch([AddressPending('address_empty_or_loading'),AddressPending('doubao_address_not_canonical'),(cid,{'state':'generating'}),(cid,{'state':'completion_candidate','completion_evidence':'text'}),(cid,{'state':'completion_candidate','completion_evidence':'text'})])
        self.assertEqual(r['status'],'completion_observed');self.assertEqual(r['address_wait_count'],2)
    def test_pending_budget_is_bounded(self):
        r=self.f.watch([AddressPending('address_control_missing_or_ambiguous')]*100,timeout=25)
        self.assertEqual(r['status'],'generation_unconfirmed');self.assertGreaterEqual(self.f.t,20);self.assertLess(self.f.t,21)
        self.assertGreaterEqual(r['address_wait_count'],40)
    def test_pending_resets_completion_streak(self):
        cid='12345678'
        r=self.f.watch([(cid,{'state':'generating'}),(cid,{'state':'completion_candidate','completion_evidence':'text'}),AddressPending('address_control_missing_or_ambiguous'),(cid,{'state':'completion_candidate','completion_evidence':'text'}),(cid,{'state':'generating'})])
        self.assertEqual(r['status'],'generation_unconfirmed')
    def test_other_chat_after_pending_never_accepted(self):
        cid='12345678'
        r=self.f.watch([(cid,{'state':'generating'}),AddressPending('address_control_missing_or_ambiguous'),('87654321',{'state':'generating'})])
        self.assertEqual(r['status'],'generation_unconfirmed');self.assertIn('对话编号改变',r['error'])
