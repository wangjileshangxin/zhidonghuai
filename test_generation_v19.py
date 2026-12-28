import unittest
from unittest.mock import Mock
from pathlib import Path
import numpy as np
from PIL import Image
from generation_watch import chat_id, inspect_frame, run, ROOT
from auto_draft import publish
from image_stage import StageError
import test_image_stage as fixture

def frame(kind,footer=False):
    im=Image.new('RGB',(1533,799),'white');p=ROOT/'generation_templates'
    for name,xy in [('toolbar',(272,749)),(kind,(1306,748))]+([('footer6',(280,570))] if footer else []):
        im.paste(Image.open(p/(name+'.png')),xy)
    return np.array(im)

class GenerationVision(unittest.TestCase):
    def test_stop(self):self.assertEqual(inspect_frame(frame('stop'),6)['state'],'generating')
    def test_mic_completion(self):self.assertEqual(inspect_frame(frame('mic',True),6)['state'],'completion_candidate')
    def test_idle_no_footer(self):self.assertEqual(inspect_frame(frame('mic'),6)['state'],'idle_unconfirmed')
    def test_wrong_count(self):self.assertEqual(inspect_frame(frame('mic',True),5)['state'],'idle_unconfirmed')
    def test_stop_with_old_footer(self):self.assertEqual(inspect_frame(frame('stop',True),6)['state'],'generating')
    def test_blank(self):self.assertEqual(inspect_frame(np.full((799,1533,3),255,dtype=np.uint8),6)['state'],'unknown')
    def test_chat_id(self):
        self.assertEqual(chat_id('doubao.com/chat/38460773373474306'),'38460773373474306')
        for a in ('https://doubao.com/chat/','http://doubao.com/chat/38460773373474306','https://doubao.com.fake/chat/38460773373474306','https://doubao.com/chat/38460773373474306?x=y','https://bad@doubao.com/chat/38460773373474306'):
            self.assertIsNone(chat_id(a))

class GenerationSequence(unittest.TestCase):
    def setUp(self):
        self.f=fixture.ImageStageTests();self.f.setUp();self.c=self.f.ctx
        publish(self.c,{'job_id':self.c['job'].name,'product_id':self.c['product_id'],'count':3,'platform':'豆包','run_id':'fresh','status':'send_dispatched_unverified','send_dispatched':True,'browser_target':{'hwnd':1,'pid':2,'browser_exe':'SunBrowser.exe'}})
        self.t=0;self.o=Mock()
    def tearDown(self):self.f.tearDown()
    def sleep(self,s):self.t+=s
    def watch(self,states,timeout=8):
        self.o.observe.side_effect=states
        return run(self.f.root,self.c['job'].name,'fresh',lambda *a,**k:self.o,timeout=timeout,clock=lambda:self.t,sleep=self.sleep)
    def test_busy_then_complete_twice(self):
        r=self.watch([('12345678',{'state':'generating'}),('12345678',{'state':'completion_candidate','completion_evidence':'text'}),('12345678',{'state':'completion_candidate','completion_evidence':'text'})]);self.assertEqual(r['status'],'completion_observed');self.assertFalse(r['actual_result_count_verified']);self.assertEqual(r['downloaded_count'],0)
    def test_old_completion_no_busy(self):
        r=self.watch([('12345678',{'state':'completion_candidate','completion_evidence':'text'})]*4);self.assertEqual(r['status'],'generation_unconfirmed')
    def test_changed_chat(self):
        r=self.watch([('12345678',{'state':'generating'}),('87654321',{'state':'completion_candidate','completion_evidence':'text'})]);self.assertEqual(r['status'],'generation_unconfirmed');self.assertIn('对话编号改变',r['error'])
    def test_fresh_only_busy_not_bound(self):
        r=self.watch([(None,{'state':'generating'}),('12345678',{'state':'completion_candidate','completion_evidence':'text'})]*2);self.assertEqual(r['status'],'generation_unconfirmed')
    def test_one_completion_not_enough(self):
        r=self.watch([('12345678',{'state':'generating'}),('12345678',{'state':'completion_candidate','completion_evidence':'text'}),('12345678',{'state':'generating'}),('12345678',{'state':'completion_candidate','completion_evidence':'text'})]);self.assertEqual(r['status'],'generation_unconfirmed')
    def test_no_resend_or_repeat_observe(self):
        self.watch([('12345678',{'state':'generating'})]*4)
        with self.assertRaises(StageError):self.watch([])
    def test_wrong_run(self):
        with self.assertRaises(StageError):run(self.f.root,self.c['job'].name,'old',lambda *a,**k:self.o)
    def test_failed_window(self):
        r=self.watch([RuntimeError('focus lost')]);self.assertEqual(r['status'],'generation_unconfirmed');self.assertEqual(r['error'],'focus lost')
if __name__=='__main__':unittest.main()
