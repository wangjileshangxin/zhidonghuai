import tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from fixed_dialogs import (load,save,chat_id,select_existing,image_token,image_prompt,marker_text,verify_turn_rect,check_result_binding)
from auto_draft import AutoAdapter
from copy_native_v39 import Browser
from copy_contract_v39 import extract_reply
from test_amazon_copy_v39 import text_reply,PID,TOKEN
from generation_watch import run,inspect_frame
from test_generation_v19 import frame
from image_stage import StageError
A='38461025357377282';B='38461052294251778';C='38461044081094914'
def url(x):return 'https://www.doubao.com/chat/'+x
class Tabs:
    def __init__(self,root):
        self.root=root;self.session={'pid':1};self.selected=(3,);self.addresses={(1,):url(A),(2,):url(B),(3,):url(C)};self.switches=[]
    def guard(self):pass
    def selected_id(self):return self.selected
    def address(self):return self.addresses[self.selected]
    def tabs(self):return [(rid,None,rid==self.selected) for rid in self.addresses]
    def select_tab(self,rid):self.switches.append(rid);self.selected=rid
    def new_tab(self):raise AssertionError('fixed mode never creates a tab')
    def navigate_tab(self,*args):raise AssertionError('fixed mode never navigates')
class FixedTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name);(self.root/'data').mkdir()
    def test_config_roles(self):
        self.assertIsNone(load(self.root));save(self.root,url(A),url(B))
        self.assertEqual(load(self.root),{'image':A,'copy':B})
    def test_same_conversation_rejected(self):
        with self.assertRaises(ValueError):save(self.root,url(A),url(A))
    def test_bad_url_rejected(self):
        for x in ('https://doubao.com/chat/','https://doubao.com/chat/local_12345678','https://evil.com/chat/'+A,'https://doubao.com/chat/'+A+'?x=1','http://doubao.com/chat/'+A):
            self.assertIsNone(chat_id(x))
    def test_pending_never_falls_back_to_fresh(self):
        from fixed_dialogs import initialize_pending
        initialize_pending(self.root)
        with self.assertRaises(ValueError):load(self.root)
        save(self.root,url(A),url(B));initialize_pending(self.root);self.assertEqual(load(self.root)['copy'],B)
    def test_disable(self):
        save(self.root,url(A),url(B));save(self.root,'','',False);self.assertIsNone(load(self.root))
    def test_two_roles_reuse_without_navigation(self):
        t=Tabs(self.root)
        self.assertEqual(select_existing(t,'image',A),(1,))
        self.assertEqual(select_existing(t,'copy',B),(2,))
        t.switches=[]
        self.assertEqual(select_existing(t,'image',A),(1,))
        self.assertEqual(t.switches,[(1,)])
    def test_missing_chat_no_new_tab(self):
        t=Tabs(self.root)
        with self.assertRaises(ValueError):select_existing(t,'copy','12345678')
        self.assertEqual(t.selected,(3,))
    def test_cache_rechecks_live_url(self):
        t=Tabs(self.root);select_existing(t,'image',A)
        t.addresses[(1,)]=url(C);t.addresses[(3,)]=url(A);t.selected=(2,)
        self.assertEqual(select_existing(t,'image',A),(3,))
    def test_fixed_image_never_opens_new(self):
        save(self.root,url(A),url(B));a=Mock();a.root=self.root;a.empty_address.return_value=True
        with patch('task04_ads.open_in_running_window') as nav:
            AutoAdapter.open_fresh(a);nav.assert_not_called();a.require_fixed_idle.assert_called_once()
        self.assertEqual(a.fixed_chat_id,A)
    def test_image_marker_unique_by_job(self):
        q=image_token(PID,'job1','rules',A);r=image_token(PID,'job2','rules',A)
        self.assertNotEqual(q,r);p=image_prompt('rules',q);self.assertIn(q,p);self.assertNotIn(marker_text(q),p)
    def test_fixed_copy_no_new_or_navigation(self):
        save(self.root,url(A),url(B));b=Mock();b.root=self.root;b.platform='豆包';b.idle.return_value=True;b.address.return_value=url(B)
        with patch('fixed_dialogs.select_existing',return_value=(2,)),patch('auto_draft.AutoAdapter') as adapter:
            self.assertEqual(Browser.prepare_copy(b),'reuse_fixed_conversation')
            adapter.return_value.require_fixed_idle.assert_called_once()
        b.new_tab.assert_not_called();b.navigate_tab.assert_not_called()
        self.assertEqual(b.fixed_chat_id,B)
    def test_fixed_copy_busy_blocks(self):
        save(self.root,url(A),url(B));b=Mock();b.root=self.root;b.platform='豆包';b.idle.return_value=False
        with patch('fixed_dialogs.select_existing',return_value=(2,)),self.assertRaises(ValueError):Browser.prepare_copy(b)
        b.new_tab.assert_not_called()
    def test_copy_history_not_current(self):
        current=text_reply(TOKEN);old=text_reply('b'*32)
        self.assertEqual(extract_reply(old+'\n'+current,PID,TOKEN,allow_json=False)['short_title'],'TF229C Thermal Cutoff')
        with self.assertRaises(ValueError):extract_reply(old,PID,TOKEN,allow_json=False)
    def test_marker_rect_must_belong_to_current_reply(self):
        info={'result_marker_rect':(300,200,100,20),'result_actions_rect':(302,630,150,20),'scale':1}
        self.assertTrue(verify_turn_rect((300,597,550,617),info,(0,0)))
        self.assertFalse(verify_turn_rect((300,130,550,150),info,(0,0)))
        self.assertFalse(verify_turn_rect((300,720,550,740),info,(0,0)))
        self.assertFalse(verify_turn_rect((900,597,1150,617),info,(0,0)))
        self.assertFalse(verify_turn_rect((300,597,550,617),{'footer_rect':(300,590,100,20),'scale':1},(0,0)))
    def test_old_footer_only_insufficient(self):
        self.assertEqual(inspect_frame(frame('mic',True),6,force_marker=True)['state'],'idle_unconfirmed')
    def test_return_requires_same_turn(self):
        ctx={'fixed_chat_id':A,'image_turn_token':'a'*20}
        a={**ctx};g={**ctx,'current_turn_verified':True};d={**g}
        check_result_binding(ctx,a,g,d)
        with self.assertRaises(ValueError):check_result_binding(ctx,a,g,{**d,'image_turn_token':'b'*20})
        with self.assertRaises(ValueError):check_result_binding(ctx,a,g,{**d,'current_turn_verified':False})

class FixedWatch(unittest.TestCase):
    def go(self,states):
        token='a'*20;ctx={'root':Path('.'),'job':Path('test-job'),'product_id':PID,'count':1,'platform':'豆包','fixed_chat_id':A,'image_turn_token':token}
        a={'run_id':'fresh','send_dispatched':True,'status':'send_dispatched_unverified','fixed_chat_id':A,'image_turn_token':token}
        o=Mock();o.observe.side_effect=states;t=[0]
        with patch('generation_watch.load_job',return_value=ctx),patch('generation_watch.load_state',return_value=a),patch('generation_watch.JobLock'),patch('generation_watch.resume_target'),patch('generation_watch.write_json'):
            return run(Path('.'),'test-job','fresh',lambda *args,**kw:o,timeout=8,clock=lambda:t[0],sleep=lambda n:t.__setitem__(0,t[0]+n))
    def test_same_chat_old_reply_rejected_despite_busy(self):
        old=(A,{'state':'completion_candidate','completion_evidence':'old'})
        r=self.go([(A,{'state':'generating'}),old,old,old,old]);self.assertEqual(r['status'],'generation_unconfirmed')
    def test_current_reply_verified(self):
        new=(A,{'state':'completion_candidate','completion_evidence':'current','current_turn_verified':True})
        r=self.go([(A,{'state':'generating'}),new,new]);self.assertEqual(r['status'],'completion_observed');self.assertTrue(r['current_turn_verified'])
    def test_other_chat_rejected(self):
        r=self.go([(B,{'state':'generating'})]);self.assertEqual(r['status'],'generation_unconfirmed')
if __name__=='__main__':unittest.main()
