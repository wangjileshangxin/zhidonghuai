import unittest
from unittest.mock import Mock
from PIL import Image
from task03abc import (wait_images,wait_clipboard,ImagesPending,ready_unique,verify_sale_ids,slot_signature)
from task03e import verified_copy
from test_adaptive_wait import Clock

class ImageReadiness(unittest.TestCase):
    def run_wait(self,values,timeout=90,guard=lambda:None):
        c=Clock(); log=[]; probe=Mock(side_effect=values)
        result=wait_images(probe,guard,log.append,timeout=timeout,clock=c.now,sleep=c.sleep)
        return result,c,log,probe
    def test_missing_right_then_recovers(self):
        r,c,log,p=self.run_wait([ImagesPending('等待控件 right'),ImagesPending('等待控件 epic'),('A',1),('A',2)])
        self.assertEqual(r,2);self.assertEqual(p.call_count,4);self.assertEqual(log[0]['state'],'等待控件 right');self.assertEqual(log[-1]['state'],'图片区域就绪')
    def test_fast(self):
        r,c,_,_=self.run_wait([('A',1),('A',2)]);self.assertEqual(c.t,.35);self.assertEqual(r,2)
    def test_long_stall(self):
        c=Clock();log=[]
        def probe():
            if c.t<47:raise ImagesPending('等待图片加载')
            return 'A',6
        self.assertEqual(wait_images(probe,lambda:None,log.append,clock=c.now,sleep=c.sleep),6);self.assertGreaterEqual(c.t,47);self.assertLess(c.t,53)
    def test_timeout_no_ready(self):
        c=Clock();p=Mock(side_effect=ImagesPending('等待控件 right'))
        with self.assertRaisesRegex(RuntimeError,'未执行复制'):wait_images(p,lambda:None,lambda x:None,timeout=13,clock=c.now,sleep=c.sleep)
        self.assertEqual(c.t,13)
    def test_different_product_immediate(self):
        c=Clock();p=Mock(side_effect=RuntimeError('商品编号已变化'))
        with self.assertRaisesRegex(RuntimeError,'商品编号'):wait_images(p,lambda:None,lambda x:None,clock=c.now,sleep=c.sleep)
        p.assert_called_once();self.assertEqual(c.t,0)
    def test_focus_lost_after_scan(self):
        c=Clock();g=Mock(side_effect=[None,RuntimeError('前台改变')]);p=Mock(return_value=('A',1))
        with self.assertRaisesRegex(RuntimeError,'前台'):wait_images(p,g,lambda x:None,clock=c.now,sleep=c.sleep)
    def test_streak_reset(self):
        r,c,log,p=self.run_wait([('A',1),ImagesPending('控件消失'),('A',2),('B',3),('B',4)]);self.assertEqual(r,4);self.assertEqual(p.call_count,5)
    def test_deadline_crossed_during_probe(self):
        c=Clock()
        def p():c.sleep(91);return 'A',1
        with self.assertRaisesRegex(RuntimeError,'超时'):wait_images(p,lambda:None,lambda x:None,clock=c.now,sleep=c.sleep)
    def test_missing_right_pending(self):
        with self.assertRaises(ImagesPending):ready_unique([],'right','ZYing.UI.EPanelEx')
    def test_ambiguous_right_fatal(self):
        n=dict(automation_id='right',type='ZYing.UI.EPanelEx',visible=True,enabled=True,hwnd=1)
        with self.assertRaisesRegex(RuntimeError,'匹配数量 2'):ready_unique([n,dict(n,hwnd=2)],'right','ZYing.UI.EPanelEx')
    def test_sale_guard(self):
        self.assertEqual(verify_sale_ids(['984469599'],'984469599'),'984469599')
        with self.assertRaises(ImagesPending):verify_sale_ids([],'984469599')
        for ids in [['123456789'],['984469599','984469599']]:
            with self.assertRaisesRegex(RuntimeError,'编号'):verify_sale_ids(ids,'984469599')
    def test_slot_signature_content_and_geometry(self):
        e={'hwnd':1,'rect':[0,0,100,100]};n={'hwnd':2,'rect':[0,0,50,50]};im=Image.new('RGB',(50,50),'white');a=slot_signature(e,[n],[im]);im.putpixel((25,25),(0,0,0));self.assertNotEqual(a,slot_signature(e,[n],[im]));n['rect'][0]=1;self.assertNotEqual(a,slot_signature(e,[n],[im]))

class ClipboardReadiness(unittest.TestCase):
    def sample(self,seq=2562,count=6):return {'sequence':seq,'owner_matches':True,'count':count,'formats':[{'id':15,'name':'CF_HDROP'}]}
    def test_delayed_clipboard_formats_and_count(self):
        c=Clock();log=[];p=Mock(side_effect=[ImagesPending('等待剪贴板序列变化'),ImagesPending('剪贴板占用'),self.sample(count=3),self.sample(),self.sample()]);r=wait_clipboard(p,lambda:None,2554,6,log.append,clock=c.now,sleep=c.sleep);self.assertEqual(r['count'],6);self.assertEqual(p.call_count,5)
        report=dict(status='clipboard_file_count_matched',product_id='984469599',visible_image_candidates=6,clipboard_file_count=6,clipboard_owner_matches=True,clipboard_sequence_before=2554,clipboard_sequence_after=r['sequence'],clipboard_sequence_final=r['sequence'],clipboard_formats=r['formats']);self.assertTrue(verified_copy(report))
    def test_stale_clipboard_never_accepted(self):
        c=Clock()
        with self.assertRaisesRegex(RuntimeError,'未重复复制'):wait_clipboard(lambda:self.sample(seq=2554),lambda:None,2554,6,lambda x:None,timeout=10,clock=c.now,sleep=c.sleep)
        self.assertEqual(c.t,10)
    def test_foreign_owner_fatal(self):
        c=Clock()
        with self.assertRaisesRegex(RuntimeError,'其他进程'):wait_clipboard(lambda:{'foreign_owner':True},lambda:None,2554,6,lambda x:None,clock=c.now,sleep=c.sleep)
        self.assertEqual(c.t,0)
    def test_count_mismatch_never_accepted(self):
        c=Clock()
        with self.assertRaisesRegex(RuntimeError,'超时'):wait_clipboard(lambda:self.sample(count=5),lambda:None,2554,6,lambda x:None,timeout=7,clock=c.now,sleep=c.sleep)
    def test_sequence_changes_reset_streak(self):
        c=Clock();p=Mock(side_effect=[self.sample(seq=2555),self.sample(seq=2556),self.sample(seq=2556)]);r=wait_clipboard(p,lambda:None,2554,6,lambda x:None,clock=c.now,sleep=c.sleep);self.assertEqual(r['sequence'],2556);self.assertEqual(p.call_count,3)
    def test_no_format_timeout(self):
        c=Clock();s=self.sample();s['formats']=[]
        with self.assertRaisesRegex(RuntimeError,'超时'):wait_clipboard(lambda:s,lambda:None,2554,6,lambda x:None,timeout=3,clock=c.now,sleep=c.sleep)
if __name__=='__main__':unittest.main()
