"""Regression for the fixed-dialog prompt layout and safe unsent-only resume."""
import unittest
import sys,types
from pathlib import Path
from unittest.mock import Mock,patch
import numpy as np
from send_evidence import fixed_footer, fixed_footer_matches, norm, footer_region
from fixed_dialogs import image_prompt, save
from batch_workflow import image_history, BatchStopped
from batch_paste import marker
from auto_draft import load_state,resume_send
from image_stage import load_job
from task04a import read,write,digest
import test_image_stage as fixture

TOKEN='3917b0349ee059e25a3a'
CID='38459178173362178'
def quantity(n):return f'本次任务共 {n} 张原始图片，仅处理本批，按顺序一图一结果，不拼图、不漏图、不重复。'
def expected(n):return norm(quantity(n))
def prompt(n=3,token=TOKEN):return image_prompt(quantity(n),token)
def ocr(text,score=.99):return [([],text,score)],0

class FixedFooterTests(unittest.TestCase):
    def setUp(self):
        # Geometry of the user's 1095 x 405 cropped composer; positions are
        # relative to that crop, and the token appears before the final rule.
        self.rgb=np.full((405,1095,3),255,dtype=np.uint8)
        self.v={'cards':[(5,20,60,60),(73,20,60,60),(141,20,60,60)],'scale':1,
                'footer_box':(9,254,1082,351),'composer_rect':(14,20,1082,386)}
    def test_real_layout_count_plus_token_then_instruction(self):
        self.assertTrue(fixed_footer_matches(prompt(),3,TOKEN,expected))
        # The instruction itself mentions 本批图号 again; only a real
        # 20-character binding counts.
        self.assertEqual(prompt().count('本批图号'),2)
        self.assertEqual(fixed_footer(self.rgb,self.v,3,TOKEN,Mock(return_value=ocr(prompt())),expected),'fixed_batch_count_and_token_ocr')
    def test_stale_token_rejected(self):
        self.assertFalse(fixed_footer_matches(prompt(token='a'*20),3,TOKEN,expected))
    def test_wrong_count_rejected(self):
        self.assertFalse(fixed_footer_matches(prompt(6),3,TOKEN,expected))
    def test_only_old_quantity_line_rejected(self):
        self.assertFalse(fixed_footer_matches(quantity(3),3,TOKEN,expected))
    def test_truncated_token_rejected(self):
        self.assertFalse(fixed_footer_matches(prompt().replace(TOKEN,TOKEN[:-1]),3,TOKEN,expected))
    def test_multiple_actual_tokens_rejected(self):
        self.assertFalse(fixed_footer_matches(prompt()+'\n本批图号：'+'b'*20,3,TOKEN,expected))
    def test_suffix_is_not_old_quantity(self):
        self.assertFalse(norm(prompt()).endswith(expected(3)))
    def test_second_ocr_scale(self):
        reader=Mock(side_effect=[ocr(prompt(token='a'*20)),ocr(prompt())])
        self.assertEqual(fixed_footer(self.rgb,self.v,3,TOKEN,reader,expected),'fixed_batch_count_and_token_ocr')
        self.assertEqual(reader.call_count,2)
    def test_low_confidence_rejected(self):
        self.assertIsNone(fixed_footer(self.rgb,self.v,3,TOKEN,Mock(return_value=ocr(prompt(),.65)),expected))
    def test_clipped_region_excludes_cards_and_toolbar(self):
        x,t,r,b=footer_region(self.v)
        self.assertGreater(t,80);self.assertLess(t,210);self.assertGreater(b,280);self.assertLess(b,365)
    def test_no_cards_no_ocr(self):
        reader=Mock()
        self.assertIsNone(fixed_footer(self.rgb,{**self.v,'cards':[]},3,TOKEN,reader,expected))
        reader.assert_not_called()

class UnsentHistoryTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.ImageStageTests();self.f.setUp();self.addCleanup(self.f.tearDown)
        f=self.f;self.root=f.root
        save(f.root,'https://www.doubao.com/chat/'+CID,'https://www.doubao.com/chat/38459492191987714')
        p=f.job/'prompt.txt';p.write_text(prompt(),encoding='utf-8')
        fields={'fixed_chat_id':CID,'image_turn_token':TOKEN}
        j=read(f.job/'job.json');j.update(fields,prompt_sha256=digest(p));write(f.job/'job.json',j)
        write(f.data/'task04a_result.json',{**f.report,**fields})
        self.c=load_job(f.root)
        self.a={'job_id':f.job.name,'product_id':f.pid,'count':3,'platform':'豆包','run_id':'original',
                'phase':'send_not_ready','status':'draft_input_dispatched_unverified','prompt_paste_dispatched':True,
                'send_intent':False,'send_dispatched':False,**fields}
        self.record(self.a)
    def record(self,a,m=None):
        write(self.f.job/'auto_draft.json',a);write(marker(self.c),m if m is not None else a)
    def history(self):return image_history(self.root,self.f.pid,allow_current_unsent=True)
    def test_exact_unsent_current_job_can_be_resumed(self):
        self.assertEqual(self.history(),{'resume_unsent_draft':True,'job_id':self.f.job.name,'product_id':self.f.pid,'count':3})
        self.assertEqual(load_state(self.c),self.a)
    def test_default_history_keeps_old_stop(self):
        with self.assertRaises(BatchStopped):image_history(self.root,self.f.pid)
    def test_send_intent_never_recovered(self):
        self.record({**self.a,'send_intent':True})
        with self.assertRaises(BatchStopped):self.history()
    def test_mismatched_marker_never_recovered(self):
        self.record(self.a,{**self.a,'run_id':'other'})
        with self.assertRaises(BatchStopped):self.history()
    def test_token_mismatch_never_recovered(self):
        self.record({**self.a,'image_turn_token':'b'*20})
        with self.assertRaises(BatchStopped):self.history()
    def test_other_uncertain_job_never_recovered(self):
        write(self.f.job.parent/'other'/'auto_draft.json',self.a)
        with self.assertRaises(BatchStopped):self.history()
    def test_resume_uses_same_fixed_dialog_then_no_repaste(self):
        from prompt_paste import request_path
        c=self.c
        sha=c['prompt_sha256'];p=request_path(c,sha);p.write_text(c['prompt'],encoding='utf-8')
        target={'hwnd':10,'pid':20,'browser_exe':'SunBrowser.exe'}
        r={**self.a,'copied_prompt_sha256':sha,'copied_prompt_file':p.name,'browser_target':target}
        self.record(r)
        adapter=Mock();adapter.empty_address.side_effect=[False,True]
        factory=Mock(return_value=adapter);checker=Mock()
        checker.wait_ready.return_value=((10,20),np.zeros((20,30,3),dtype=np.uint8),{'fixed_batch_count_and_token_ocr':True})
        with patch.dict(sys.modules,{'auto_send':types.SimpleNamespace(SendCheck=Mock())}),patch('fixed_dialogs.select_image') as select:
            out=resume_send(self.root,self.f.job.name,'recovered',factory,lambda a:checker)
        select.assert_called_once_with(self.root,target)
        self.assertEqual(checker.image_turn_token,TOKEN)
        self.assertEqual(out['status'],'send_dispatched_unverified')
        adapter.paste.assert_not_called();adapter.open_fresh.assert_not_called()
        checker.dispatch.assert_called_once()
        with self.assertRaises(Exception):resume_send(self.root,self.f.job.name,'again',factory)
    def test_generation_record_never_recovered(self):
        write(self.f.job/'generation.json',{})
        with self.assertRaises(BatchStopped):self.history()

if __name__=='__main__':unittest.main()
