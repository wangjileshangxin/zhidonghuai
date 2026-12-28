import unittest
from unittest.mock import Mock
from pathlib import Path
import tempfile,hashlib
import test_image_stage as fixture
from batch_paste import confirm_count,marker,report_base,persist,read
from prompt_editor import save_rules,read_rules,batch_text,copy_confirmed_prompt,validate_rules,read_default_rules
from image_stage import StageError

class PromptEditorTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.ImageStageTests();self.f.setUp();self.ctx=self.f.ctx;self.root=self.f.root
        self.old=(self.ctx['job']/'prompt.txt').read_bytes();self.clip=Mock()
        self.rules=self.root/'prompts'/'image_prompt.txt';self.rules.parent.mkdir();self.rules.write_text('原有规则',encoding='utf-8')
    def tearDown(self):self.f.tearDown()
    def confirmed(self,n=3):
        r=report_base(self.ctx,'editor-test');r.update(paste_dispatched=True,status='paste_dispatched_unverified');persist(self.ctx,r,True);return confirm_count(self.ctx,n)
    def test_save_exact_unicode(self):
        text='中文规则\nEnglish rules\n\n保持结构。';save_rules(self.root,text);self.assertEqual(read_rules(self.root),text);self.assertEqual((self.ctx['job']/'prompt.txt').read_bytes(),self.old)
    def test_blank_does_not_overwrite(self):
        old=self.rules.read_bytes()
        with self.assertRaises(StageError):save_rules(self.root,'  \n')
        self.assertEqual(self.rules.read_bytes(),old)
    def test_invalid(self):
        for v in ('a\x00b','字'*45000):
            with self.assertRaises(StageError):validate_rules(v)
    def test_batch_count(self):
        self.assertIn('本次任务共 3 张',batch_text('保留原始规则',3));self.assertTrue(batch_text('保留原始规则',3).startswith('保留原始规则\n'))
    def test_no_marker(self):
        with self.assertRaises(StageError):copy_confirmed_prompt(self.ctx,'新规则',self.clip)
        self.clip.assert_not_called()
    def test_mismatch(self):
        self.confirmed(2)
        with self.assertRaises(StageError):copy_confirmed_prompt(self.ctx,'新规则',self.clip)
        self.clip.assert_not_called()
    def test_new_prompt_current_job(self):
        self.confirmed();r=copy_confirmed_prompt(self.ctx,'新规则',self.clip);actual=batch_text('新规则',3);self.clip.assert_called_once_with(actual)
        self.assertTrue(r['prompt_copied']);self.assertFalse(r['generation_submitted']);self.assertEqual(r['copied_prompt_sha256'],hashlib.sha256(actual.encode()).hexdigest());self.assertEqual((self.ctx['job']/r['copied_prompt_file']).read_bytes(),actual.encode());self.assertEqual((self.ctx['job']/'prompt.txt').read_bytes(),self.old)
    def test_copy_again_no_upload(self):
        self.confirmed();copy_confirmed_prompt(self.ctx,'规则一',self.clip);r=copy_confirmed_prompt(self.ctx,'规则二',self.clip);self.assertEqual(self.clip.call_count,2);self.assertTrue(r['attachment_count_verified']);self.assertEqual(len(list(self.ctx['job'].glob('batch_prompt_*.txt'))),2)
    def test_clip_error(self):
        self.confirmed();self.clip.side_effect=RuntimeError('clipboard unavailable')
        with self.assertRaises(RuntimeError):copy_confirmed_prompt(self.ctx,'新规则',self.clip)
        self.assertFalse(read(marker(self.ctx))['prompt_copied'])
    def test_bad_job(self):
        self.confirmed();r=read(marker(self.ctx));r['product_id']='000000000';persist(self.ctx,r,True)
        with self.assertRaises(StageError):copy_confirmed_prompt(self.ctx,'新规则',self.clip)
        self.clip.assert_not_called()
    def test_independent_copy_rules(self):
        (self.root/'prompts'/'copy_prompt.txt').write_text('原文案',encoding='utf8')
        save_rules(self.root,'新文案','copy')
        self.assertEqual(read_rules(self.root,'copy'),'新文案')
        self.assertEqual(read_rules(self.root),'原有规则')
    def test_default_read_does_not_overwrite(self):
        (self.root/'default_prompts').mkdir()
        (self.root/'default_prompts'/'image_prompt.txt').write_text('精简默认',encoding='utf8')
        self.assertEqual(read_default_rules(self.root),'精简默认')
        self.assertEqual(read_rules(self.root),'原有规则')
    def test_invalid_type(self):
        with self.assertRaises(StageError):save_rules(self.root,'内容','../outside')
    def test_batch_isolation_suffix(self):
        out=batch_text('原有规则',6)
        self.assertIn('仅处理本批',out);self.assertIn('不拼图、不漏图、不重复',out)
if __name__=='__main__':unittest.main()
