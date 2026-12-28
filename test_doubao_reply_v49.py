import json,tempfile,unittest
from pathlib import Path
from doubao_reply_bridge import ReplySession
from doubao_draft_bridge import DraftSession
from copy_contract_v39 import reply_markers
from workbench_visibility import InstanceLock,AlreadyRunning

URL='https://www.doubao.com/chat/38459492191987714'
CLIENT='a'*32;PID='986682379';TOKEN='2c7595ddd1614b268aabbd3d3cab47d4'
START,END=reply_markers(PID,TOKEN)
TEXT=START+'\nShort Title: Oil Seal\nLong Title: Oil Seal Shaft Seal Replacement Part\nFive Bullet Points:\n1. Size: 25x52x9.5\n2. Type: Oil seal\n3. Design: Shaft seal\n4. Use: Replacement\n5. Fit: Check the dimensions\nProduct Description: Replacement oil seal.\n'+END

class ReplyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        (self.root/'data').mkdir();(self.root/'data'/'amazon_dom_client.json').write_text(json.dumps({'client_id':CLIENT}))
        self.now=0;self.diag={};self.s=ReplySession(self.root,URL,PID,TOKEN,self.diag,clock=lambda:self.now)
    def job(self,**kw):return self.s.route('/job',{'client_id':CLIENT,'protocol':2,'reply_protocol':1,**kw})
    def result(self,**kw):
        return self.s.route('/result',{'client_id':CLIENT,'job_id':self.s.job,'status':'ok','url':URL,'generating':False,'text':TEXT,**kw})
    def test_stable_complete(self):
        self.assertEqual(self.job()[1]['kind'],'doubao_reply')
        self.assertFalse(self.result()[1]['accepted'])
        self.now=2;self.assertFalse(self.result()[1]['accepted'])
        self.now=4;self.assertTrue(self.result()[1]['accepted'])
        self.assertEqual(self.s.result['short_title'],'Oil Seal')
        self.assertEqual(self.diag['state'],'verified')
    def test_reject_wrong_profile_job_url_token_or_skeleton(self):
        self.assertEqual(self.job(client_id='b'*32)[0],409)
        self.assertEqual(self.job(reply_protocol=0)[0],409)
        self.job()
        self.assertEqual(self.result(job_id='stale')[0],409)
        for kw in ({'url':'https://doubao.com/chat/38461098374282242'},
                   {'text':TEXT.replace(TOKEN,'a'*32)},
                   {'text':START+'\nShort Title:\nLong Title:\nFive Bullet Points:\nProduct Description:\n'+END},
                   {'text':TEXT.replace(END,'')},{'generating':True},
                   {'status':'ambiguous_reply'},{'text':TEXT.replace('5. Fit: Check the dimensions','')}):
            self.assertFalse(self.result(**kw)[1]['accepted']);self.assertFalse(self.s.finished)
    def test_generating_resets_stability(self):
        self.job();self.result();self.now=3;self.result(status='generating');self.now=8
        self.assertFalse(self.result()[1]['accepted']);self.now=10;self.assertFalse(self.result()[1]['accepted']);self.now=12
        self.assertTrue(self.result()[1]['accepted'])
    def test_changed_reply_resets_stability(self):
        self.job();self.result();self.now=3
        changed=TEXT.replace('Replacement oil seal.','Replacement shaft oil seal.')
        self.assertFalse(self.result(text=changed)[1]['accepted'])
        self.now=5;self.assertFalse(self.result(text=changed)[1]['accepted'])
        self.now=7;self.assertTrue(self.result(text=changed)[1]['accepted'])
    def test_preflight_requires_new_extension_for_fixed_copy(self):
        s=DraftSession(self.root,URL,'',{},require_reply=True)
        body={'client_id':CLIENT,'protocol':2,'draft_protocol':1}
        self.assertEqual(s.route('/job',body)[0],409)
        self.assertEqual(s.route('/job',{**body,'reply_protocol':1})[0],200)
    def test_lock_excludes_duplicate_and_releases(self):
        p=self.root/'data'/'lock'
        with InstanceLock(p):
            with self.assertRaises(AlreadyRunning):
                with InstanceLock(p):pass
        with InstanceLock(p):pass

if __name__=='__main__':unittest.main()
