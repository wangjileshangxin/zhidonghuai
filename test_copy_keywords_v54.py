import json,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from amazon_copy_flow import run
from core import write_json
from copy_contract_v39 import field_values,legacy_field_values,keywords_for
from copy_native_v39 import ERP
from test_amazon_copy_v39 import FakeERP,reply,Clock
from test_copy_task_router_v51 import task,ID1

class KeywordTests(unittest.TestCase):
    def test_actual_style_title_mapping_and_keywords(self):
        r=reply()
        r.update(short_title='H4381070001A0 Electronic Pressure Sensor Alarm',
                 long_title='H4381070001A0 Electronic Pressure Sensor Alarm for Heavy Equipment')
        v=field_values(r)
        self.assertEqual(list(v),['txtTitle','txtBrief','txtKeys','txtBullet','txtIntro'])
        self.assertEqual(v['txtTitle'],r['short_title'])
        self.assertEqual(v['txtBrief'],r['long_title'])
        self.assertEqual(v['txtKeys'],'H4381070001A0 Electronic Pressure Sensor Alarm Heavy Equipment')
    def test_dedup_and_models(self):
        self.assertEqual(keywords_for({'short_title':'AB-123 Oil Seal',
                                      'long_title':'AB-123 oil seal for 25X52X9.5 Replacement'}),'AB-123 Oil Seal 25X52X9.5 Replacement')
    def test_blank_no_write(self):
        with self.assertRaises(ValueError):keywords_for({'short_title':'For','long_title':'The'})
    def test_bounded_no_fabrication(self):
        r={'short_title':'AB-123 '+('Seal '*10),'long_title':' '.join('Model'+str(n) for n in range(150))}
        k=keywords_for(r)
        self.assertLessEqual(len(k.encode()),249)
        self.assertEqual(len(k.split()),len(set(k.casefold().split())))
        self.assertTrue(all(x in r['short_title']+' '+r['long_title'] for x in k.split()))

class LegacyTests(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory();self.addCleanup(td.cleanup);self.root=Path(td.name)
        self.e=FakeERP();self.prior=task();self.legacy=legacy_field_values(self.prior['result'])
        self.oldpath=self.root/'data'/'copy_history'/ID1/'report.json'
        self.no=Mock(side_effect=AssertionError('no new AI'))
    def go(self,**kwargs):
        return run(self.root,erp_factory=lambda _:self.e,browser_factory=self.no,public_fetch=self.no,**kwargs)
    def store(self,**kwargs):
        self.prior.update(kwargs);write_json(self.oldpath,self.prior)
    def submitted(self):
        self.store(status='submit_dispatched_unverified',write_started=True,fields_verified=True,
                   expected_fields=self.legacy,before_fields={k:'' for k in self.legacy},submit_clicked=True,submit_intent=True)
        self.e.values.update(self.legacy)
    def test_old_partial_adds_fifth_only_after_verified_snapshot(self):
        self.store(status='erp_write_incomplete',write_started=True,expected_fields=self.legacy,before_fields={k:'' for k in self.legacy})
        self.e.values['txtTitle']=self.legacy['txtTitle']
        r=self.go();self.assertEqual(r['status'],'submission_ui_completed')
        self.assertTrue(r['legacy_four_field_snapshot_migrated']);self.assertEqual(self.e.writes,['txtTitle','txtBrief','txtKeys','txtBullet','txtIntro'])
        self.assertEqual(self.e.clicks,1);self.no.assert_not_called()
    def test_old_submitted_never_automatically_repeats(self):
        self.submitted();r=self.go()
        self.assertEqual(r['status'],'blocked_previous_task');self.assertTrue(r['can_supplement_keywords'])
        self.assertFalse(self.e.writes);self.assertEqual(self.e.clicks,0)
    def test_explicit_keyword_supplement_only(self):
        self.submitted();r=self.go(supplement_only=True)
        self.assertEqual(r['status'],'submission_ui_completed')
        self.assertEqual(self.e.writes,['txtKeys']);self.assertEqual(self.e.clicks,1)
        self.assertTrue(r['operator_confirmed_reopened'])
        old=json.loads((self.oldpath.parent/'before_keyword_supplement.json').read_text())
        self.assertEqual(old['status'],'submit_dispatched_unverified');self.assertTrue(old['submit_clicked'])
        self.go(supplement_only=True);self.assertEqual(self.e.clicks,1)
        self.no.assert_not_called()
    def test_supplement_refuses_unsaved_other_fields(self):
        self.submitted();self.e.values['txtIntro']=''
        r=self.go(supplement_only=True)
        self.assertFalse(self.e.writes);self.assertEqual(self.e.clicks,0)
        self.assertIn('不完全一致',r['error'])
    def test_supplement_refuses_existing_keywords(self):
        self.submitted();self.e.values['txtKeys']='my existing keywords'
        r=self.go(supplement_only=True)
        self.assertFalse(self.e.writes);self.assertEqual(self.e.clicks,0)
        self.assertIn('关键词不为空',r['error'])
    def test_new_keyword_failure_no_click(self):
        self.store();self.e.fail='txtKeys'
        r=self.go();self.assertEqual(r['status'],'erp_write_incomplete');self.assertEqual(self.e.clicks,0)

class SaveTests(unittest.TestCase):
    def observe(self,signals,values=None,pre='unknown'):
        e=ERP.__new__(ERP);e.h=1;e.product_id='123456789';e.g=Mock()
        e.g.GetForegroundWindow.return_value=1;e.g.IsWindowEnabled.return_value=True
        e.guard=Mock();e.before_save_signal=pre
        e.save_diagnostics={'loading_observed':False,'foreground_wait_count':0}
        e.save_signal=Mock(side_effect=signals);e.nodes=Mock(return_value=({'aid':e.product_id},[],{}))
        e.inspect_all=Mock(return_value=values or {'txtKeys':'Seal'});e.submit_button=Mock()
        clock=Clock()
        with patch('copy_native_v39.time.monotonic',clock.now),patch('copy_native_v39.time.sleep',clock.sleep):
            ok=e.observe_saved({'txtKeys':'Seal'})
        return ok,e
    def test_explicit_loading_then_five_field_readback(self):
        ok,e=self.observe(['loading','unknown','unknown'])
        self.assertTrue(ok);self.assertEqual(e.inspect_all.call_count,2)
        self.assertEqual(e.save_diagnostics['verification_method'],'save_loading_then_same_product_readback')
    def test_new_receipt(self):
        ok,e=self.observe(['success','unknown']);self.assertTrue(ok)
    def test_no_receipt_no_confirmation(self):
        ok,e=self.observe(['unknown']*300);self.assertFalse(ok);e.inspect_all.assert_not_called()
    def test_stale_success_no_confirmation(self):
        ok,e=self.observe(['success']*300,pre='success');self.assertFalse(ok);e.inspect_all.assert_not_called()
    def test_error_never_complete(self):
        ok,e=self.observe(['loading','error']);self.assertFalse(ok)
    def test_readback_mismatch_never_complete(self):
        ok,e=self.observe(['loading']+['unknown']*300,values={'txtKeys':'wrong'});self.assertFalse(ok)

if __name__=='__main__':unittest.main()
