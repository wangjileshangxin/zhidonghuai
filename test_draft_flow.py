import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import test_image_stage as fixture
from batch_paste import report_base,persist,confirm_count,marker,read
from prompt_editor import copy_confirmed_prompt
from draft_flow import status,publish,verify_draft,confirm_sent,snapshot,review_path,REPORT
from image_stage import StageError
from workflow_integrated import latest_report
from core import write_json

class DraftFlowTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.ImageStageTests();self.f.setUp();self.c=self.f.ctx;self.root=self.f.root
    def tearDown(self):self.f.tearDown()
    def attempted(self):
        r=report_base(self.c,'old');r.update(version='V0.10',paste_dispatched=True,status='paste_dispatched_unverified');persist(self.c,r,True)
    def copied(self):
        self.attempted();confirm_count(self.c,3);copy_confirmed_prompt(self.c,'白底，保留结构。',lambda s:None)
        r=read(marker(self.c));r.update(version='V0.10',prompt_paste_intent=True,prompt_paste_dispatched=True,prompt_paste_status='prompt_paste_dispatched_unverified');persist(self.c,r,True)
        return r['copied_prompt_sha256']
    def test_fresh_route(self):self.assertEqual(status(self.c)['next_action'],'paste')
    def test_attempt_routes_to_count(self):self.attempted();self.assertEqual(status(self.c)['next_action'],'count')
    def test_mismatch_routes_to_count_not_paste(self):self.attempted();confirm_count(self.c,2);self.assertEqual(status(self.c)['next_action'],'count')
    def test_v010_resume_review(self):
        sha=self.copied();r=publish(self.c);self.assertEqual(r['next_action'],'review');self.assertFalse(r['prompt_verified_by_operator']);self.assertEqual(snapshot(self.c,read(marker(self.c)))[1],sha)
    def test_draft_verified(self):
        sha=self.copied();r=verify_draft(self.c,3,sha);self.assertTrue(r['prompt_verified_by_operator']);self.assertEqual(r['next_action'],'confirm_sent');self.assertFalse(r['generation_submitted_by_program']);self.assertFalse(r['manual_submission_confirmed'])
    def test_mismatch_block(self):
        sha=self.copied()
        with self.assertRaises(StageError):verify_draft(self.c,2,sha)
        self.assertFalse(review_path(self.c).exists())
    def test_sha_mismatch(self):
        self.copied()
        with self.assertRaises(StageError):verify_draft(self.c,3,'0'*64)
    def test_tampered_snapshot(self):
        sha=self.copied();(self.c['job']/f'batch_prompt_{sha}.txt').write_text('changed')
        with self.assertRaises(StageError):status(self.c)
    def test_manual_confirm_then_collect(self):
        sha=self.copied();verify_draft(self.c,3,sha);r=confirm_sent(self.c);self.assertEqual(r['next_action'],'collect');self.assertTrue(r['manual_submission_confirmed']);self.assertFalse(r['generation_submitted_by_program']);self.assertEqual(read(self.root/'data'/REPORT)['status'],'manual_submission_confirmed')
        with self.assertRaises(StageError):confirm_sent(self.c)
    def test_sent_before_review_block(self):
        self.copied()
        with self.assertRaises(StageError):confirm_sent(self.c)
    def test_uncertain_without_snapshot_stops(self):
        self.attempted();r=read(marker(self.c));r.update(prompt_paste_intent=True);persist(self.c,r,True);self.assertEqual(status(self.c)['next_action'],'stop')
    def test_wrong_product_block(self):
        self.attempted();r=read(marker(self.c));r['product_id']='111111111';persist(self.c,r,True)
        with self.assertRaises(StageError):status(self.c)

class ReportRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.root=Path(self.t.name);self.data=self.root/'data';self.uid='20261216-063812-82592125';self.current={'run_id':self.uid,'started_at':'start','status':'running'};self.latest=self.data/'workflow_integrated_result.json';self.history=self.data/'integrated_runs'/self.uid/'result.json';write_json(self.latest,self.current)
    def tearDown(self):self.t.cleanup()
    def test_recover_final(self):
        final={**self.current,'status':'local_workflow_complete','finished_at':'end'};write_json(self.history,final);self.assertEqual(latest_report(self.root),final)
    def test_wrong_run_ignored(self):
        write_json(self.history,{**self.current,'run_id':'other','status':'local_workflow_complete','finished_at':'end'});self.assertEqual(latest_report(self.root),self.current)
    def test_wrong_start_ignored(self):
        write_json(self.history,{**self.current,'started_at':'other','status':'local_workflow_complete','finished_at':'end'});self.assertEqual(latest_report(self.root),self.current)
    def test_incomplete_history_ignored(self):
        write_json(self.history,{**self.current,'status':'local_workflow_complete'});self.assertEqual(latest_report(self.root),self.current)
    def test_transient_replace_failure(self):
        import os
        real=os.replace;calls=[]
        def replace(a,b):
            calls.append(1)
            if len(calls)<3:raise PermissionError('busy')
            return real(a,b)
        with patch('core.os.replace',side_effect=replace),patch('core.time.sleep'):
            write_json(self.latest,{'done':True})
        self.assertEqual(len(calls),3);self.assertEqual(read(self.latest),{'done':True})
    def test_persistent_failure_keeps_old(self):
        with patch('core.os.replace',side_effect=PermissionError('busy')),patch('core.time.sleep'):
            with self.assertRaises(PermissionError):write_json(self.latest,{'new':True})
        self.assertEqual(read(self.latest),self.current);self.assertEqual(list(self.data.glob('*.tmp')),[])
