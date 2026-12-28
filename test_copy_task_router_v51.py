"""Current-product history routing and interruption recovery regression tests."""
import json,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock
from core import write_json
from copy_task_router import route,classify
from amazon_copy_flow import run,REPORT
from copy_contract_v39 import field_values
from test_amazon_copy_v39 import FakeERP,FakeBrowser,Clock,reply,text_reply,PID,URL,TOKEN,SOURCE
from fixed_dialogs import save
P2='986682379'
U2='https://amazon.com/dp/B0H1M1LVPB'
ID1='1'*32
ID2='2'*32
CID='38459492191987714'

def task(uid=ID1,pid=PID,url=URL,**kw):
    data=reply();data.pop('product_id');data.pop('task_token')
    return {'version':'V0.50C','stage':'amazon_copy','run_id':uid,'product_id':pid,'amazon_url':url,
        'status':'stopped_before_erp_write','phase':'return_erp','task_token':TOKEN,'prompt':'original',
        'send_intent':True,'send_dispatched':True,'write_started':False,'submit_intent':False,
        'format_validated':True,'result':data,**kw}
def unsent(**kw):
    return task(status='stopped_before_send',phase='paste_ai',send_intent=False,send_dispatched=False,
                paste_intent=True,format_validated=False,result=None,**kw)
def waiting(**kw):
    return task(status='ai_outcome_unverified',phase='wait_ai_reply',format_validated=False,result=None,**kw)

class RouterTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name)
        self.erp=FakeERP();self.browser=FakeBrowser();self.clock=Clock()
        (self.root/'prompts').mkdir();(self.root/'prompts'/'copy_prompt.txt').write_text('Use only original product facts',encoding='utf-8')
        write_json(self.root/'data'/'config.json',{'copy_ai':'豆包'})
    def history(self,r,alias=None):
        write_json(self.root/'data'/'copy_history'/(alias or r['run_id'])/'report.json',r)
    def go(self,**kw):
        return run(self.root,erp_factory=lambda _:self.erp,browser_factory=lambda *_:self.browser,
                   public_fetch=lambda _:SOURCE,clock=self.clock.now,sleep=self.clock.sleep,timeout=10,**kw)
    def test_old_pasted_but_not_sent_retries(self):
        self.history(unsent());self.assertEqual(route(self.root,PID,URL)[0],'retry_unsent')
        r=self.go();self.assertEqual(r['status'],'submission_ui_completed');self.assertEqual(self.browser.sent,1)
        self.assertEqual(r['task_route'],'retry_unsent')
    def test_old_unknown_send_never_retries(self):
        self.history(waiting());r=self.go()
        self.assertEqual(r['status'],'blocked_previous_task');self.assertEqual(r['task_route'],'await_reply');self.assertEqual(self.browser.sent,0);self.assertFalse(self.erp.writes)
    def test_new_product_ignores_other_product_pending(self):
        self.history(waiting());self.erp.product_id=P2;self.erp.url=U2
        # Fake browser generates its own exact current markers (adapt its response).
        def response():
            import re
            token=re.search(r'文案开始：\d{9} ([a-f0-9]{32})',self.browser.pasted).group(1)
            return text_reply(token,P2)
        self.browser.response_text=response
        r=self.go();self.assertEqual(r['task_route'],'new');self.assertEqual(r['status'],'submission_ui_completed');self.assertEqual(self.browser.sent,1)
    def test_history_only_resume_no_source_or_ai(self):
        self.history(task());r=self.go()
        self.assertEqual(r['status'],'submission_ui_completed');self.assertEqual(r['run_id'],ID1)
        self.assertFalse(r['ai_regenerated']);self.assertEqual(self.browser.sent,0);self.assertEqual(len(self.erp.writes),5)
        self.assertTrue((self.root/'data'/REPORT).exists())
        self.assertEqual(route(self.root,PID,URL)[0],'completed')
    def test_global_latest_other_product_ignored(self):
        self.history(task());write_json(self.root/'data'/REPORT,task(ID2,P2,U2))
        r=self.go();self.assertEqual(r['run_id'],ID1);self.assertEqual(self.browser.sent,0)
    def test_legacy_latest_only_migrated_before_other_product(self):
        write_json(self.root/'data'/REPORT,task(ID2,P2,U2))
        self.go(recover_only=True)
        self.assertTrue((self.root/'data'/'copy_history'/ID2/'report.json').exists())
        self.assertEqual(route(self.root,P2,U2)[0],'ready_to_fill')
    def test_canonical_report_preferred_to_alias(self):
        self.history(task(status='submission_ui_completed',submit_intent=True,ui_completion_observed=True))
        self.history(task(),alias=ID2)
        self.assertEqual(route(self.root,PID,URL)[0],'completed')
    def test_multiple_real_incomplete_runs_stop(self):
        self.history(task());self.history(task(ID2))
        r=self.go();self.assertEqual(r['task_route'],'ambiguous_history');self.assertEqual(self.browser.sent,0);self.assertFalse(self.erp.writes)
    def test_source_change_refused(self):
        self.history(task());self.erp.url=U2
        r=self.go();self.assertEqual(r['task_route'],'source_changed');self.assertFalse(self.erp.writes)
    def test_prior_confirmed_submit_not_repeated(self):
        self.history(task(status='submission_ui_completed',submit_intent=True,ui_completion_observed=True))
        r=self.go();self.assertEqual(r['status'],'already_saved');self.assertEqual(self.erp.clicks,0);self.assertEqual(self.browser.sent,0)
    def test_prior_uncertain_submit_not_repeated(self):
        self.history(task(status='submit_dispatched_unverified',submit_intent=True))
        r=self.go();self.assertEqual(r['task_route'],'submit_uncertain');self.assertEqual(self.erp.clicks,0)
    def test_partial_only_remaining_fields(self):
        r=task(write_started=True,status='erp_write_incomplete')
        vals=field_values(r['result']);r['before_fields']=self.erp.values.copy();r['expected_fields']=vals
        self.erp.values['txtTitle']=vals['txtTitle'];self.history(r)
        out=self.go();self.assertEqual(out['status'],'submission_ui_completed');self.assertNotIn('txtTitle',self.erp.writes)
        self.assertEqual(len(self.erp.writes),4);self.assertEqual(self.erp.clicks,1);self.assertEqual(self.browser.sent,0)
    def test_partial_unknown_edit_refused(self):
        r=task(write_started=True,status='erp_write_incomplete')
        r['before_fields']=self.erp.values.copy();r['expected_fields']=field_values(r['result'])
        self.erp.values['txtTitle']='Edited by user';self.history(r)
        out=self.go();self.assertEqual(out['status'],'erp_write_incomplete');self.assertFalse(self.erp.writes);self.assertEqual(self.erp.clicks,0)
    def test_recover_only_unsent_does_not_generate(self):
        self.history(unsent());r=self.go(recover_only=True)
        self.assertEqual(r['status'],'no_recoverable_task');self.assertEqual(self.browser.sent,0)
    def test_old_exact_fixed_reply_recovery(self):
        save(self.root,'https://doubao.com/chat/38461098374282242','https://doubao.com/chat/'+CID)
        self.history(waiting(platform='豆包',fixed_chat_id=CID,reply_format='plain_v1'))
        data=task()['result'];reader=Mock(return_value=data)
        r=self.go(recovery_reader=reader)
        self.assertEqual(r['status'],'submission_ui_completed');self.assertEqual(self.browser.sent,0);self.assertEqual(self.erp.clicks,1)
        self.assertEqual(reader.call_args.args[1:4],('https://doubao.com/chat/'+CID,PID,TOKEN))
    def test_old_wrong_fixed_reply_config_never_calls_reader(self):
        save(self.root,'https://doubao.com/chat/38461098374282242','https://doubao.com/chat/38459492191987715')
        self.history(waiting(platform='豆包',fixed_chat_id=CID));reader=Mock()
        r=self.go(recovery_reader=reader);reader.assert_not_called();self.assertFalse(self.erp.writes);self.assertEqual(self.browser.sent,0)
    def test_manual_reply_does_not_apply_to_ready_product(self):
        self.history(task());r=self.go(recover_only=True,reply_text=text_reply(TOKEN,P2))
        self.assertEqual(r['status'],'resume_stopped');self.assertFalse(self.erp.writes)
    def test_test_history_cannot_authorize_writes(self):
        self.history(task(test_only=True));r=self.go(recover_only=True)
        self.assertEqual(r['status'],'no_recoverable_task');self.assertFalse(self.erp.writes)
    def test_explicit_action_started_blocks_even_false_send_flag(self):
        r=unsent(doubao_draft_diagnostics={'send_action_started':True})
        self.assertEqual(classify(r),'await_reply')
    def test_missing_send_flag_not_safe_retry(self):
        r=unsent();r.pop('send_intent');self.assertEqual(classify(r),'await_reply')
if __name__=='__main__':unittest.main()
