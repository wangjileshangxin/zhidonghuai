import queue, unittest
from unittest.mock import Mock, patch
from pathlib import Path
from core import write_json
from image_stage import StageError, decode_image
from auto_draft import publish, load_state
from draft_flow import status
from erp_return import current, checked_paths, publish as publish_return, record
from return_handoff import automatic_paths, prepare_automatic
from workflow_console import App
from test_image_stage import pic
import test_auto_draft_v15 as fixture

class BatchTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.AutoDraftTests();self.f.setUp();self.c=self.f.c
        # Real local draft snapshot, then recorded send/generation evidence.
        a=self.f.runit();self.a=publish(self.c,{**a,'status':'send_dispatched_unverified','send_intent':True,'send_dispatched':True})
        self.g={**self.a,'status':'completion_observed','conversation_id':'38461044505584898'}
        write_json(self.c['job']/'generation.json',self.g)
        self.path=self.c['job']/'visual_download.json'
        rows=[]
        for i,color in enumerate(('white','yellow','black'),1):
            p=self.c['job']/f'scheme_b_result_{i:03d}.png';p.write_bytes(pic(color))
            rows.append({'index':i,'status':'download_file_observed','download_file':str(p),'metadata':decode_image(p.read_bytes())})
        self.d={**self.g,'status':'download_file_observed','downloaded_count':3,'click_intent':True,'conversation_binding':'generation_record','actual_result_count_verified':True,'manual_test':False,'gallery_items':rows}
        write_json(self.path,self.d)
    def tearDown(self):self.f.tearDown()
    def test_handoff_archives_exact_order_and_authorizes(self):
        r=prepare_automatic(self.c,self.d)
        self.assertEqual(r['status'],'prepared')
        self.assertEqual([p.read_bytes() for p in checked_paths(self.c,r)],[p.read_bytes() for p in automatic_paths(self.c)])
        self.assertEqual(load_state(self.c)['return_authorized_by'],'verified_automatic_download')
        self.assertFalse(status(self.c)['manual_submission_confirmed'])
        self.assertFalse(r['originals_deleted']);self.assertFalse(r['save_clicked'])
    def test_recovery_prepared_same_files(self):
        r=prepare_automatic(self.c,self.d)
        self.assertEqual(prepare_automatic(self.c,self.d),r)
    def test_after_click_never_repeats(self):
        r=prepare_automatic(self.c,self.d)
        for st in ('dispatch_intent','dispatched_unverified','addition_count_observed','existing_additions_observed'):
            publish_return(self.c,{**r,'status':st})
            with self.assertRaises(StageError):prepare_automatic(self.c,self.d)
    def test_partial_unbound_old_or_missing(self):
        for changes in ({'status':'download_outcome_unverified'},{'downloaded_count':2},{'conversation_binding':'operator_selected_current_chat'},{'run_id':'old'},{'conversation_id':'11111111'},{'actual_result_count_verified':False},{'product_id':'111111111'}):
            with self.subTest(changes=changes):
                write_json(self.path,{**self.d,**changes})
                with self.assertRaises(StageError):prepare_automatic(self.c)
                self.assertFalse(record(self.c).exists())
        self.path.unlink()
        with self.assertRaises(StageError):prepare_automatic(self.c)
    def test_stale_gui_notification(self):
        with self.assertRaises(StageError):prepare_automatic(self.c,{**self.d,'run_id':'other'})
        self.assertFalse(record(self.c).exists())
    def test_file_tampered(self):
        Path(self.d['gallery_items'][0]['download_file']).write_bytes(pic('purple'))
        with self.assertRaises(StageError):prepare_automatic(self.c,self.d)
        self.assertFalse(record(self.c).exists())
    def test_not_sent(self):
        publish(self.c,{**self.a,'send_dispatched':False})
        with self.assertRaises(StageError):prepare_automatic(self.c,self.d)
    def test_mismatched_prepared(self):
        r=prepare_automatic(self.c,self.d)
        # A valid but different newly recorded batch must not silently substitute old files.
        p=Path(self.d['gallery_items'][0]['download_file']);p.write_bytes(pic('purple'))
        self.d['gallery_items'][0]['metadata']=decode_image(p.read_bytes());write_json(self.path,self.d)
        with self.assertRaises(StageError):prepare_automatic(self.c,self.d)
    def test_gui_actual_preparation_schedules_worker_without_picker(self):
        a=Mock();a.busy=False;a.buttons=[]
        with patch('image_stage.load_job',return_value=self.c),patch('tkinter.filedialog.askopenfilenames') as picker:
            App.return_images(a,automatic=True,download_report=self.d)
        picker.assert_not_called();self.assertTrue(a.busy)
        a.root.after.assert_called_once();self.assertEqual(current(self.c)['status'],'prepared')
    def test_resume_completed_archive_does_not_download_or_send(self):
        a=Mock();a.busy=False
        with patch('image_stage.load_job',return_value=self.c):
            App.resume_draft(a)
        a.return_images.assert_called_once_with(automatic=True,download_report=self.d)
        a.start_visual_download.assert_not_called();a.start_generation_watch.assert_not_called();a.start_auto_draft.assert_not_called()
    def test_auto_single_download_legacy_count_flag(self):
        c={**self.c,'count':1}
        d={**self.d,'count':1,'downloaded_count':1,'actual_result_count_verified':False}
        a={**self.a,'count':1};g={**self.g,'count':1}
        p=c['job']/'scheme_b_result.png';p.write_bytes(pic('white'))
        d.update(download_file=str(p),metadata=decode_image(p.read_bytes()))
        publish(c,a);write_json(c['job']/'generation.json',g);write_json(self.path,d)
        self.assertEqual(automatic_paths(c,d),(p,))

class ConsoleTests(unittest.TestCase):
    def app(self):
        a=Mock();a.q=queue.Queue();a.buttons=[];a.busy=True;return a
    def test_download_event_auto_handoff_single_six(self):
        for n in (1,6):
            a=self.app();r={'status':'download_file_observed','count':n,'downloaded_count':n}
            a.q.put(('download_done',r))
            with patch('workflow_console.latest_report',return_value={}):App.poll(a)
            a.return_images.assert_called_once_with(automatic=True,download_report=r)
    def test_partial_no_auto_handoff(self):
        a=self.app();a.q.put(('download_done',{'status':'download_outcome_unverified','downloaded_count':3,'count':6}))
        with patch('workflow_console.latest_report',return_value={}):App.poll(a)
        a.return_images.assert_not_called();a.root.deiconify.assert_called_once()
    def test_auto_never_file_picker(self):
        a=self.app();a.busy=False
        with patch('image_stage.load_job',return_value={'product_id':'984469599','count':6}),patch('draft_flow.status',return_value={}),patch('return_handoff.prepare_automatic',side_effect=StageError('缺图')),patch('tkinter.filedialog.askopenfilenames') as picker,patch('workflow_console.messagebox.showerror') as popup,patch('core.write_json') as diagnostic:
            App.return_images(a,automatic=True,download_report={})
            picker.assert_not_called();popup.assert_not_called();a.root.deiconify.assert_called_once();diagnostic.assert_called_once()

if __name__=='__main__':unittest.main()
