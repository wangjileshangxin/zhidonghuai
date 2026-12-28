import unittest,struct,tempfile
from pathlib import Path
from unittest.mock import Mock
import test_image_stage as fixture
from batch_paste import (drop_payload,fresh_url,point_for,matching_paths,execute,confirm_count,marker,read,REPORT)
from image_stage import StageError
class BatchPasteTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.ImageStageTests();self.f.setUp();self.ctx=self.f.ctx;self.root=self.f.root;self.a=Mock();self.a.preflight.return_value=((700,900),{'placeholder_score':.99,'toolbar_score':.99});self.a.set_clipboard.return_value=123
    def tearDown(self):self.f.tearDown()
    def runit(self,uid='test'):
        return execute(self.root,uid,self.ctx['job'].name,lambda root:self.a)
    def test_dropfiles(self):
        names=[r'C:\商品\01.jpg',r'C:\商品\02.png'];v=drop_payload(names);self.assertEqual(struct.unpack('<IiiII',v[:20]),(20,0,0,0,1));self.assertEqual(v[20:].decode('utf-16-le'),'\0'.join(names)+'\0\0')
    def test_empty_payload(self):
        with self.assertRaises(StageError):drop_payload([])
    def test_path_order(self):
        self.assertTrue(matching_paths([r'C:\A\01.jpg',r'C:\A\02.jpg'],[r'c:\a\01.jpg',r'c:\a\02.jpg']));self.assertFalse(matching_paths(['b','a'],['a','b']))
    def test_new_chat_url(self):
        for s in ['https://www.doubao.com/chat/','www.doubao.com/chat','https://doubao.com/chat/']:self.assertTrue(fresh_url(s),s)
        for s in ['https://www.doubao.com/chat/123','http://www.doubao.com/chat/','https://www.doubao.com.evil.test/chat/','https://www.doubao.com@evil.test/chat/','https://www.doubao.com/chat/?old=1','https://www.doubao.com:444/chat/','https://www.doubao.com/chat/#old']:self.assertFalse(fresh_url(s),s)
    def test_geometry(self):
        v={'status':'visual_composer_detected','placeholder_score':.995,'toolbar_score':.999,'placeholder_rect':[582,923,199,24],'toolbar_rect':[582,970,328,27]};self.assertEqual(point_for(v,(0,0),(1920,1032)),(681,935));v['toolbar_score']=.8
        with self.assertRaises(StageError):point_for(v,(0,0),(1920,1032))
    def test_font_variation(self):
        v={'status':'visual_composer_detected','placeholder_score':.864,'toolbar_score':.999,'placeholder_rect':[582,923,199,24],'toolbar_rect':[582,970,328,27]};self.assertEqual(point_for(v,(0,0),(1920,1032)),(681,935));v['toolbar_score']=.94
        with self.assertRaises(StageError):point_for(v,(0,0),(1920,1032))
    def test_second_preflight_fails(self):
        self.a.preflight.side_effect=[((700,900),{}),StageError('page changed')];r=self.runit();self.assertEqual(r['status'],'stopped_before_paste');self.a.paste.assert_not_called();self.assertFalse(marker(self.ctx).exists())
    def test_success_not_confirmed(self):
        r=self.runit();self.assertEqual(r['status'],'paste_dispatched_unverified');self.assertTrue(r['paste_dispatched']);self.assertTrue(r['image_upload_possible']);self.assertFalse(r['attachment_count_verified']);self.assertFalse(r['generation_submitted']);self.a.paste.assert_called_once();self.a.set_clipboard.assert_called_once_with([self.ctx['job']/'input'/f['filename'] for f in self.ctx['files']]);self.assertEqual(read(marker(self.ctx))['status'],r['status'])
    def test_no_repeat(self):
        self.runit();r=self.runit('next');self.assertEqual(r['status'],'already_attempted');self.a.paste.assert_called_once()
    def test_preflight_fail_can_retry(self):
        self.a.preflight.side_effect=StageError('not ready');r=self.runit();self.assertEqual(r['status'],'stopped_before_paste');self.a.paste.assert_not_called();self.assertFalse(marker(self.ctx).exists());self.a.preflight.side_effect=None;self.assertEqual(self.runit('retry')['status'],'paste_dispatched_unverified')
    def test_clipboard_overwritten(self):
        self.a.verify_clipboard.side_effect=[None,None,StageError('clipboard changed')];r=self.runit();self.assertEqual(r['status'],'paste_outcome_unverified');self.a.paste.assert_not_called();self.assertTrue(marker(self.ctx).exists())
    def test_key_failure_unknown(self):
        self.a.paste.side_effect=RuntimeError('keyboard interrupted');r=self.runit();self.assertEqual(r['status'],'paste_outcome_unverified');self.assertTrue(r['image_upload_possible']);self.assertFalse(r['paste_dispatched']);self.runit('retry');self.a.paste.assert_called_once()
    def test_click_failure_stops(self):
        self.a.click.side_effect=StageError('focus lost');r=self.runit();self.assertEqual(r['status'],'paste_outcome_unverified');self.a.paste.assert_not_called()
    def test_count(self):
        self.runit();r=confirm_count(self.ctx,3);self.assertTrue(r['attachment_count_verified']);self.assertEqual(r['count_verified_by'],'operator_visual_confirmation');self.assertFalse(r['generation_submitted']);self.assertFalse(r['prompt_copied'])
    def test_mismatch(self):
        self.runit();r=confirm_count(self.ctx,2);self.assertEqual(r['status'],'attachment_count_mismatch');self.assertFalse(r['attachment_count_verified'])
    def test_no_attempt_no_confirmation(self):
        with self.assertRaises(StageError):confirm_count(self.ctx,3)
    def test_changed_job(self):
        with self.assertRaises(StageError):execute(self.root,'test','other',lambda root:self.a)
        self.a.paste.assert_not_called()
if __name__=='__main__':unittest.main()
