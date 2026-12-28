import json,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from doubao_draft_bridge import DraftSession,canonical_doubao,normalized
from copy_native_v39 import Browser
URL='https://www.doubao.com/chat/38459492191987714'
CLIENT='a'*32

class DraftTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);(self.root/'data').mkdir()
        (self.root/'data'/'amazon_dom_client.json').write_text(json.dumps({'client_id':CLIENT}))
    def session(self,text):
        self.diag={};return DraftSession(self.root,URL,text,self.diag)
    def job(self,s,**kw):return s.route('/job',{'client_id':CLIENT,'protocol':2,'draft_protocol':1,**kw})
    def result(self,s,**kw):
        return s.route('/result',{'client_id':CLIENT,'job_id':s.job,'url':URL,'status':'ok','count':1,'focused':True,'text':'Title: part A\nDescription: part B',**kw})
    def test_exact_and_rendered_whitespace(self):
        s=self.session('Title: part A\r\nDescription: part B')
        self.assertEqual(self.job(s)[1]['kind'],'doubao_draft')
        self.assertTrue(self.result(s,text='Title:\u00a0part A\n\nDescription: part B')[1]['accepted'])
        self.assertTrue(self.diag['verified'])
        self.assertNotIn('text',self.diag)
        self.assertEqual(self.job(s)[1],{})
    def test_wrong_content_never_accepts_then_right(self):
        s=self.session('Title: part A\nDescription: part B');self.job(s)
        for value in ('Title: part A','Title: part A\nDescription: part C','Title: part A\nDescription: part B extra'):
            self.assertFalse(self.result(s,text=value)[1]['accepted'])
            self.assertEqual(self.diag['state'],'text_mismatch')
            self.assertFalse(s.finished)
        self.assertTrue(self.result(s)[1]['accepted'])
    def test_old_extension_wrong_profile_and_job(self):
        s=self.session('');self.assertEqual(self.job(s,draft_protocol=0)[0],409)
        self.assertEqual(self.job(s,client_id='b'*32)[0],409)
        self.job(s);self.assertEqual(self.result(s,job_id='old')[0],409)
    def test_empty_preflight(self):
        s=self.session('');self.job(s)
        self.assertFalse(self.result(s,text='an old draft')[1]['accepted'])
        self.assertTrue(self.result(s,text='\n\u200b')[1]['accepted'])
    def test_wrong_page_and_focus(self):
        s=self.session('Title: part A\nDescription: part B');self.job(s)
        for kw in ({'url':'https://doubao.com/chat/38461098374282242'},{'focused':False},{'count':2},{'count':True},{'status':'not_focused'},{'status':'editor_attachment'}):
            self.assertFalse(self.result(s,**kw)[1]['accepted'])
        self.assertFalse(s.finished)
    def test_url(self):
        self.assertEqual(canonical_doubao(URL),'https://doubao.com/chat/38459492191987714')
        self.assertEqual(canonical_doubao('https://www.doubao.com/chat/'),'https://doubao.com/chat/')
        for u in (None,'https://evil.com/chat/38459492191987714','https://doubao.com/chat/local_1234',URL+'?x=1'):
            self.assertIsNone(canonical_doubao(u))
    def test_native_visual_single_paste(self):
        b=Browser.__new__(Browser);b.root=self.root;b.target={};b.platform='豆包';b.fixed_chat_id='38459492191987714'
        b.check_copy=Mock();b.composer=Mock(side_effect=ValueError('no UIA'));b.verify_doubao_draft=Mock()
        a=Mock();a.preflight.return_value=((10,20),{})
        with patch('auto_draft.AutoAdapter',return_value=a):b.paste_prompt('prompt')
        a.paste.assert_called_once()
        self.assertEqual([x.args for x in b.verify_doubao_draft.call_args_list],[('before_paste',''),('after_paste','prompt')])
        self.assertTrue(b.draft_diagnostics['paste_dispatched'])
    def test_preflight_failure_no_paste(self):
        b=Browser.__new__(Browser);b.root=self.root;b.target={};b.platform='豆包'
        b.check_copy=Mock();b.composer=Mock(side_effect=ValueError('no UIA'));b.verify_doubao_draft=Mock(side_effect=RuntimeError('old extension'))
        a=Mock();a.preflight.return_value=((10,20),{})
        with patch('auto_draft.AutoAdapter',return_value=a):
            with self.assertRaises(RuntimeError):b.paste_prompt('prompt')
        a.paste.assert_not_called()
    def test_after_paste_failure_never_repastes(self):
        b=Browser.__new__(Browser);b.root=self.root;b.target={};b.platform='豆包'
        b.check_copy=Mock();b.composer=Mock(side_effect=ValueError('no UIA'));b.verify_doubao_draft=Mock(side_effect=[None,RuntimeError('mismatch')])
        a=Mock();a.preflight.return_value=((10,20),{})
        with patch('auto_draft.AutoAdapter',return_value=a):
            with self.assertRaises(RuntimeError):b.paste_prompt('prompt')
        a.paste.assert_called_once()
        self.assertFalse(getattr(b,'visual_draft',False))
    def test_send_guard_prevents_invoke(self):
        b=Browser.__new__(Browser);b.platform='豆包';b.expected_prompt='prompt';b.check_copy=Mock();b.verify_doubao_draft=Mock(side_effect=RuntimeError('draft changed'))
        button=Mock();button.element_info.name='发送';b.document=Mock();b.document.return_value.descendants.return_value=[button]
        with self.assertRaises(RuntimeError):b.send()
        button.invoke.assert_not_called()
if __name__=='__main__':unittest.main()
