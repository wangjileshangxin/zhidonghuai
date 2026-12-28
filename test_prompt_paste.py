import unittest
from unittest.mock import Mock
import test_image_stage as fixture
from batch_paste import report_base,persist,marker,read,confirm_count
from prompt_paste import prepare_request,execute,request_path,REPORT
from image_stage import StageError
from prompt_editor import batch_text

class PromptPasteTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.ImageStageTests();self.f.setUp();self.c=self.f.ctx;self.root=self.f.root
        self.a=Mock();self.a.preflight.return_value=((700,900),{'placeholder_score':.99,'toolbar_score':.99});self.a.set_text.return_value=123;self.a.empty_address.return_value=True
        self.text='保持产品原始结构。\n纯白背景。'
    def tearDown(self):self.f.tearDown()
    def confirm(self,n=3):
        r=report_base(self.c,'old-run');r.update(version='V0.9',paste_dispatched=True,status='paste_dispatched_unverified');persist(self.c,r,True);return confirm_count(self.c,n)
    def prepare(self):self.confirm();return prepare_request(self.c,self.text)
    def runit(self,sha,job=None,uid='new-run'):
        return execute(self.root,uid,job or self.c['job'].name,sha,lambda root:self.a)
    def test_existing_v09_confirmation(self):
        sha=self.prepare();r=self.runit(sha);self.assertEqual(r['status'],'prompt_paste_dispatched_unverified');self.assertTrue(r['prompt_paste_dispatched']);self.assertFalse(r['prompt_verified']);self.assertFalse(r['generation_submitted']);self.a.paste.assert_called_once();self.a.set_text.assert_called_once_with(batch_text(self.text,3));self.a.set_clipboard.assert_not_called();self.assertEqual(read(marker(self.c))['copied_prompt_sha256'],sha)
    def test_no_confirmation(self):
        with self.assertRaises(StageError):prepare_request(self.c,self.text)
    def test_count_mismatch(self):
        self.confirm(2)
        with self.assertRaises(StageError):prepare_request(self.c,self.text)
    def test_wrong_job(self):
        r=self.runit(self.prepare(),'wrong-job');self.assertEqual(r['status'],'stopped_before_paste');self.a.preflight.assert_not_called()
    def test_tamper(self):
        sha=self.prepare();request_path(self.c,sha).write_text('changed');r=self.runit(sha);self.assertEqual(r['status'],'stopped_before_paste');self.a.paste.assert_not_called()
    def test_missing_placeholder(self):
        sha=self.prepare();self.a.preflight.side_effect=StageError('未定位');r=self.runit(sha);self.assertEqual(r['status'],'stopped_before_paste');self.a.set_text.assert_not_called();self.a.paste.assert_not_called();self.assertFalse(read(marker(self.c)).get('prompt_paste_intent',False))
    def test_changed_clipboard(self):
        sha=self.prepare();self.a.verify_text.side_effect=[None,None,StageError('剪贴板变化')];r=self.runit(sha);self.assertEqual(r['status'],'stopped_before_paste');self.a.paste.assert_not_called()
    def test_wrong_address(self):
        sha=self.prepare();self.a.empty_address.return_value=False;r=self.runit(sha);self.assertEqual(r['status'],'stopped_before_paste');self.a.paste.assert_not_called()
    def test_no_repeat(self):
        sha=self.prepare();self.runit(sha);r=self.runit(sha,uid='second');self.assertEqual(r['status'],'stopped_before_paste');self.a.paste.assert_called_once()
        with self.assertRaises(StageError):prepare_request(self.c,self.text)
    def test_uncertain_no_retry(self):
        sha=self.prepare();self.a.paste.side_effect=RuntimeError('interrupted');r=self.runit(sha);self.assertEqual(r['status'],'prompt_outcome_unverified');self.assertTrue(read(marker(self.c))['prompt_paste_intent']);self.runit(sha,uid='second');self.a.paste.assert_called_once()
    def test_wrong_sha(self):
        self.prepare();r=self.runit('../other');self.assertEqual(r['status'],'stopped_before_paste');self.a.paste.assert_not_called()
    def test_output_not_claimed_verified(self):
        r=self.runit(self.prepare());saved=read(self.root/'data'/REPORT);self.assertEqual(r,saved);self.assertFalse(saved['prompt_verified']);self.assertFalse(saved['erp_modified'])
if __name__=='__main__':unittest.main()
