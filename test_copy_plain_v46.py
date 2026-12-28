"""Plain source and result transport, task isolation, and foreground-safe reply read."""
import json,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from types import SimpleNamespace
from copy_contract_v39 import prompt_for,extract_reply,field_values,result_text,reply_markers
from prompt_editor import install_copy_template_once
from test_amazon_copy_v39 import PID,TOKEN,URL,SOURCE,reply,text_reply,FakeERP,FakeBrowser,Clock
from amazon_copy_flow import run
from copy_native_v39 import Browser,BrowserIdentityChanged,BrowserFocusLost
from core import write_json

class TextContract(unittest.TestCase):
    def test_exact_user_template_fields(self):
        rules=Path('default_prompts/copy_prompt.txt').read_text()
        prompt,_=prompt_for(PID,URL,SOURCE,rules,TOKEN)
        self.assertIn('我会发给你亚马逊的标题以及5点描述、产品描述',prompt)
        self.assertIn('标题：\n'+SOURCE['title']+'\n\n五点描述：\n'+'\n'.join(SOURCE['bullets'])+'\n\n产品描述：\n'+SOURCE['description'],prompt)
        self.assertEqual(prompt.count('\n标题：'),1)
        self.assertNotIn('Original Title',prompt);self.assertNotIn('"product_id"',prompt)
    def test_partial_keeps_blank_placeholders(self):
        p,_=prompt_for(PID,URL,{'title':'','bullets':[],'description':'Only known product description'},'Rules',TOKEN)
        self.assertIn('标题：\n\n\n五点描述：\n\n\n产品描述：\nOnly known product description',p)
        self.assertNotIn('Missing Original Sections',p)
    def test_plain_result_four_sections_without_metadata(self):
        r=extract_reply(text_reply(),PID,TOKEN,allow_json=False)
        self.assertEqual(r['short_title'],reply()['short_title'])
        self.assertEqual(len(r['bullet_points']),5)
        t=result_text(r);self.assertNotIn(TOKEN,t);self.assertNotIn(PID,t)
        self.assertIn('1. Model: TF229C',t)
        vals=field_values(r);self.assertEqual(vals['txtTitle'],r['short_title']);self.assertEqual(vals['txtBrief'],r['long_title'])
        self.assertFalse(any(TOKEN in x or '{' in x for x in vals.values()))
    def test_prompt_echo_does_not_pass_even_with_markers(self):
        p,_=prompt_for(PID,URL,SOURCE,'Rules',TOKEN)
        with self.assertRaises(ValueError):extract_reply(p,PID,TOKEN,allow_json=False)
        self.assertEqual(extract_reply(p+'\n'+text_reply(),PID,TOKEN,allow_json=False)['short_title'],reply()['short_title'])
    def test_stale_unterminated_or_json_rejected_new_protocol(self):
        for t in [text_reply('b'*32),text_reply(pid='984417764'),text_reply().rsplit('\n',1)[0],json.dumps(reply())]:
            with self.assertRaises(ValueError):extract_reply(t,PID,TOKEN,allow_json=False)
    def test_conflicting_replies_rejected(self):
        b=text_reply().replace('Short Title:\nTF229C Thermal Cutoff','Short Title:\nDifferent title')
        with self.assertRaises(ValueError):extract_reply(text_reply()+'\n'+b,PID,TOKEN,allow_json=False)
    def test_bold_wrapped_bullets_supported(self):
        t=text_reply().replace('Five Bullet Points:','**Five Bullet Points:**').replace('2. Fit: Listed equipment','2. Fit: Listed\nequipment')
        self.assertEqual(extract_reply(t,PID,TOKEN,allow_json=False)['bullet_points'][1],'Fit: Listed equipment')
    def test_wrong_number_and_html_rejected(self):
        for t in [text_reply().replace('2. Fit:','3. Fit:'),text_reply().replace('Model: TF229C','Model: <b>TF229C</b>')]:
            with self.assertRaises(ValueError):extract_reply(t,PID,TOKEN,allow_json=False)
    def test_legacy_json_still_supported_for_old_recovery(self):
        self.assertEqual(extract_reply(json.dumps(reply()),PID,TOKEN)['short_title'],reply()['short_title'])

class Migration(unittest.TestCase):
    def test_install_once_preserves_image_and_saved_old_copy_then_user_edits(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'prompts').mkdir();(root/'default_prompts').mkdir()
            (root/'prompts'/'copy_prompt.txt').write_text('Old copy')
            (root/'prompts'/'image_prompt.txt').write_text('Keep image')
            (root/'default_prompts'/'copy_prompt.txt').write_text('New requested template')
            self.assertTrue(install_copy_template_once(root))
            self.assertEqual((root/'prompts'/'copy_prompt_before_v46.txt').read_text(),'Old copy')
            self.assertEqual((root/'prompts'/'image_prompt.txt').read_text(),'Keep image')
            self.assertEqual((root/'prompts'/'copy_prompt.txt').read_text(),'New requested template')
            (root/'prompts'/'copy_prompt.txt').write_text('My new edit')
            self.assertFalse(install_copy_template_once(root))
            self.assertEqual((root/'prompts'/'copy_prompt.txt').read_text(),'My new edit')

class BackgroundTests(unittest.TestCase):
    def test_response_read_no_foreground_guard_or_copy(self):
        b=Browser.__new__(Browser)
        b.reply_read_guard=Mock();b.document=Mock(return_value='doc');b.read_document_text=Mock(return_value='text')
        self.assertEqual(b.response_text(),'text')
        b.document.assert_called_once_with(background=True);self.assertEqual(b.reply_read_guard.call_count,2)
    def test_identity_change_never_activates(self):
        b=Browser.__new__(Browser);b.reply_read_guard=Mock(side_effect=BrowserIdentityChanged('changed'));b.ensure_reply_foreground=Mock()
        with self.assertRaises(BrowserIdentityChanged):b.response_text()
        b.ensure_reply_foreground.assert_not_called()
    def test_background_path_exact_tab_checked(self):
        b=Browser.__new__(Browser);b.copy_id=(1,);b.platform='豆包';b.chat_id=None
        b.browser_identity=Mock();b.selected_id=Mock(return_value=(2,));b.address=Mock()
        with self.assertRaises(ValueError):b.check_copy(False,background=True)
        b.address.assert_not_called()
    def test_foreground_recovery_rejects_unrelated_tab(self):
        b=Browser.__new__(Browser);b.copy_id=(1,);b.browser_identity=Mock();b.selected_id=Mock(return_value=(2,))
        with self.assertRaises(ValueError):b.ensure_reply_foreground()
    def test_background_check_unchanged_formal_chat(self):
        b=Browser.__new__(Browser);b.copy_id=(1,);b.platform='豆包';b.chat_id='1234'
        b.browser_identity=Mock();b.selected_id=Mock(return_value=(1,));b.address=Mock(return_value='https://doubao.com/chat/1234')
        b.check_copy(False,background=True)
        b.address.assert_called_once_with(background=True)
        b.address.return_value='https://doubao.com/chat/5678'
        with self.assertRaises(ValueError):b.check_copy(False,background=True)

class PlainWorkflow(unittest.TestCase):
    def test_verified_fallback_copies_once_and_saves_clean_text(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'prompts').mkdir();(root/'prompts'/'copy_prompt.txt').write_text('Rules')
            write_json(root/'data'/'config.json',{'copy_ai':'豆包'})
            erp=FakeERP();clock=Clock();b=FakeBrowser()
            b.response_text=lambda:'unreadable'
            b.copy_current_reply=Mock(side_effect=lambda pid,token:text_reply(token,pid))
            r=run(root,erp_factory=lambda _:erp,browser_factory=lambda *_:b,bridge_fetch=lambda *a,**k:SOURCE,clock=clock.now,sleep=clock.sleep,timeout=10,test_only=True)
            self.assertEqual(r['status'],'copy_test_passed');self.assertEqual(r['reply_read_method'],'verified_response_copy_button')
            b.copy_current_reply.assert_called_once();self.assertFalse(erp.writes)
            content=(root/r['result_text_file']).read_text()
            self.assertNotIn(r['task_token'],content);self.assertNotIn('product_id',content)
if __name__=='__main__':unittest.main()
