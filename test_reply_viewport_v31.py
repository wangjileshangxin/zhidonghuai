"""Reproduce the user-provided clipped-image viewport and the recovery flow."""
import sys,types,unittest,shutil
from unittest.mock import Mock,patch
import numpy as np
from PIL import Image
from pathlib import Path
import generation_watch as g
import visual_download as d
from image_stage import StageError
from core import write_json
from reply_viewport import stable_cue
import test_visual_download_v27 as old

CID='12345678'
def fixture(name):return np.asarray(Image.open(g.ROOT/'test_fixtures'/name).convert('RGB'))

class ViewportVisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a=fixture('result_below_view_v31.png');cls.t=g.ROOT/'generation_templates';cls.cue=g.inspect_frame(cls.a,1,cls.t)
    def test_real_clipped_image_and_arrow(self):
        self.assertEqual(self.cue['state'],'result_below_view')
        self.assertEqual(self.cue['scroll_method'],'latest_reply_arrow')
        self.assertEqual(self.cue['scroll_point'],(1119,799));self.assertGreater(self.cue['scroll_score'],.98)
        self.assertIsNone(self.cue['completion_evidence'])
    def test_arrow_position_relative_to_composer(self):
        a=np.full_like(self.a,255);a[8:,25:]=self.a[:-8,:-25]
        v=g.inspect_frame(a,1,self.t)
        self.assertEqual(v['scroll_point'],(1144,807))
    def test_missing_arrow_uses_verified_marker_and_wheel(self):
        a=self.a.copy();a[770:830,1090:1150]=255
        v=g.inspect_frame(a,1,self.t)
        self.assertEqual(v['state'],'result_below_view');self.assertEqual(v['scroll_method'],'conversation_wheel')
    def test_missing_arrow_and_marker_no_scroll(self):
        a=self.a.copy();a[770:830,1090:1150]=255;a[650:690,580:730]=255
        self.assertEqual(g.inspect_frame(a,1,self.t)['state'],'idle_unconfirmed')
    def test_not_scroll_during_generation(self):
        a=self.a.copy();a[896:941,1610:1660]=255
        stop=Image.open(self.t/'stop.png').convert('RGB')
        a[909:909+stop.height,1620:1620+stop.width]=np.asarray(stop)
        self.assertEqual(g.inspect_frame(a,1,self.t)['state'],'generating')
    def test_full_result_no_scroll(self):
        self.assertEqual(g.inspect_frame(fixture('download_idle_v30.png'),1,self.t)['state'],'completion_candidate')
    def test_arrow_before_old_completion(self):
        a=fixture('download_idle_v27.png').copy()
        # Put the exact arrow in its position relative to that screenshot's toolbar.
        from generation_vision import grayscale,match
        y0=int(a.shape[0]*.65)
        toolbar=np.asarray(Image.open(self.t/'toolbar.png').convert('L'))
        _,(x,y,w,h)=match(grayscale(a[y0:]),toolbar,1);y+=y0
        ref=np.asarray(Image.open(self.t/'latest_reply_arrow.png').convert('RGB'))
        a[y-135:y-135+ref.shape[0],x+510:x+510+ref.shape[1]]=ref
        self.assertEqual(g.inspect_frame(a,1,self.t)['state'],'result_below_view')
    def test_wrong_position_arrow_not_clicked(self):
        a=self.a.copy();a[770:830,1090:1150]=255;a[650:690,580:730]=255
        a[730:779,900:947]=np.asarray(Image.open(self.t/'latest_reply_arrow.png').convert('RGB'))
        self.assertEqual(g.inspect_frame(a,1,self.t)['state'],'idle_unconfirmed')
    def test_multi_image_arrow_can_reveal_latest(self):
        self.assertEqual(g.inspect_frame(self.a,2,self.t)['state'],'result_below_view')
    def test_hidden_image_not_download_geometry(self):
        with self.assertRaises(StageError):d.geometry(self.a,self.t)

class NativeScrollTests(unittest.TestCase):
    def setUp(self):
        self.cue=g.inspect_frame(fixture('result_below_view_v31.png'),1)
        self.a=Mock();self.a.address.return_value='https://doubao.com/chat/'+CID
        self.a.observe.return_value=(CID,self.cue);self.a.last_frame_origin=(10,20);self.a.last_frame_size=(1920,959)
        self.a.g.GetClientRect.return_value=(0,0,1920,959);self.a.g.ClientToScreen.return_value=(10,20);self.a.h=1
        self.mouse=Mock()
    def call(self):
        with patch.dict(sys.modules,{'pywinauto':types.SimpleNamespace(mouse=self.mouse)}):
            return g.Observer.reveal_latest(self.a,CID,self.cue)
    def test_revalidates_and_clicks_only_arrow(self):
        r=self.call();self.assertTrue(r['dispatched']);self.mouse.click.assert_called_once_with(coords=(1129,819));self.mouse.scroll.assert_not_called()
        self.a.hit.assert_called_once_with((1129,819))
    def test_no_action_when_arrow_disappeared(self):
        self.a.observe.return_value=(CID,{'state':'completion_candidate'})
        self.assertFalse(self.call()['dispatched']);self.mouse.click.assert_not_called();self.mouse.scroll.assert_not_called()
    def test_changed_chat_blocks_scroll(self):
        self.a.address.return_value='https://doubao.com/chat/87654321'
        with self.assertRaises(StageError):self.call()
        self.mouse.click.assert_not_called()
    def test_moved_arrow_blocks_scroll(self):
        self.a.observe.return_value=(CID,{**self.cue,'scroll_point':(1139,799)})
        self.assertFalse(self.call()['dispatched']);self.mouse.click.assert_not_called()
    def test_wheel_not_click(self):
        self.cue={**self.cue,'scroll_method':'conversation_wheel'}
        self.a.observe.return_value=(CID,self.cue)
        self.assertTrue(self.call()['dispatched']);self.mouse.scroll.assert_called_once();self.mouse.click.assert_not_called()
    def test_window_moved_blocks_action(self):
        self.a.g.ClientToScreen.return_value=(50,20)
        with self.assertRaises(StageError):self.call()
        self.mouse.click.assert_not_called()

class WatchFlowTests(unittest.TestCase):
    def setUp(self):
        self.f=old.DispatchTests();self.f.setUp();self.t=0
        self.state={**self.f.state,'status':'send_dispatched_unverified'}
        self.cue=g.inspect_frame(fixture('result_below_view_v31.png'),1)
        self.full=g.inspect_frame(fixture('download_idle_v30.png'),1)
        self.f.ob.reveal_latest.return_value={'dispatched':True,'method':'latest_reply_arrow'}
        (self.f.job/'generation.json').unlink()
    def tearDown(self):self.f.tearDown()
    def run_watch(self,seq,resume=False,timeout=20):
        self.f.ob.observe.side_effect=seq
        def sleep(s):self.t+=s
        with patch.object(g,'load_job',return_value=self.f.ctx),patch.object(g,'load_state',return_value=self.state):
            return g.run(self.f.root,'job','run',observer_factory=lambda *a,**k:self.f.ob,timeout=timeout,clock=lambda:self.t,sleep=sleep,resume=resume)
    def test_busy_then_reveal_then_complete_twice(self):
        r=self.run_watch([(CID,{'state':'generating'}),(CID,self.cue),(CID,self.full),(CID,self.full)])
        self.assertEqual(r['status'],'completion_observed');self.assertEqual(len(r['viewport_events']),1)
        self.f.ob.reveal_latest.assert_called_once_with(CID,self.cue)
    def test_resume_already_generated(self):
        write_json(self.f.job/'generation.json',{**self.f.state,'status':'generation_unconfirmed','conversation_id':CID,'busy_seen':True})
        r=self.run_watch([(CID,self.cue),(CID,self.full),(CID,self.full)],resume=True)
        self.assertEqual(r['status'],'completion_observed');self.f.ob.reveal_latest.assert_called_once()
    def test_bound_chat_change_never_scroll(self):
        r=self.run_watch([(CID,{'state':'generating'}),('87654321',self.cue)])
        self.assertEqual(r['status'],'generation_unconfirmed');self.f.ob.reveal_latest.assert_not_called()
    def test_maximum_three_attempts(self):
        r=self.run_watch([(CID,{'state':'generating'})]+[(CID,self.cue)]*4)
        self.assertEqual(r['status'],'generation_unconfirmed');self.assertEqual(self.f.ob.reveal_latest.call_count,3);self.assertIn('遮挡',r['error'])
    def test_no_busy_no_automatic_scroll(self):
        r=self.run_watch([(CID,self.cue)]*5,timeout=3)
        self.assertEqual(r['status'],'generation_unconfirmed');self.f.ob.reveal_latest.assert_not_called()

class DownloadViewportTests(unittest.TestCase):
    def test_scroll_then_existing_hover_and_download(self):
        f=old.DispatchTests();f.setUp();shutil.copytree(g.ROOT/'generation_templates',f.root/'generation_templates')
        try:
            clipped=fixture('result_below_view_v31.png')
            a=fixture('download_idle_v30.png');b=fixture('download_hover_v30.png')
            aligned=a.copy();aligned[4:4+b.shape[0],:b.shape[1]]=b
            f.ob.frame.side_effect=[(clipped,(0,0)),(a,(0,0)),(a,(0,0)),(aligned,(0,0)),(aligned,(0,0)),(aligned,(0,0))]
            f.ob.reveal_latest.return_value={'dispatched':True,'method':'latest_reply_arrow'}
            with patch.object(d,'load_job',return_value=f.ctx),patch.object(d,'load_state',return_value=f.state),patch.object(d.time,'sleep'):
                r=d.run(f.root,'job','run',observer_factory=lambda *a,**k:f.ob,wait=f.wait)
            self.assertEqual(r['status'],'download_file_observed',r.get('error'))
            f.ob.reveal_latest.assert_called_once();f.ob.click_download.assert_called_once_with((652,679),CID)
            self.assertEqual(len(r['viewport_events']),1)
        finally:f.tearDown()
    def test_never_download_if_still_obscured(self):
        f=old.DispatchTests();f.setUp();shutil.copytree(g.ROOT/'generation_templates',f.root/'generation_templates')
        try:
            f.ob.frame.return_value=(fixture('result_below_view_v31.png'),(0,0))
            f.ob.reveal_latest.return_value={'dispatched':True,'method':'latest_reply_arrow'}
            with patch.object(d,'load_job',return_value=f.ctx),patch.object(d,'load_state',return_value=f.state),patch.object(d.time,'sleep'):
                r=d.run(f.root,'job','run',observer_factory=lambda *a,**k:f.ob,wait=f.wait)
            self.assertEqual(r['status'],'stopped_before_click');self.assertEqual(f.ob.reveal_latest.call_count,3);f.ob.click_download.assert_not_called()
        finally:f.tearDown()
    def test_scroll_animation_settles_before_download(self):
        f=old.DispatchTests();f.setUp();shutil.copytree(g.ROOT/'generation_templates',f.root/'generation_templates')
        try:
            clipped=fixture('result_below_view_v31.png')
            a=fixture('download_idle_v30.png');b=fixture('download_hover_v30.png')
            aligned=a.copy();aligned[4:4+b.shape[0],:b.shape[1]]=b
            blank=np.full_like(a,255)
            f.ob.frame.side_effect=[(clipped,(0,0)),(blank,(0,0)),(a,(0,0)),(a,(0,0)),(aligned,(0,0)),(aligned,(0,0)),(aligned,(0,0))]
            f.ob.reveal_latest.return_value={'dispatched':True,'method':'latest_reply_arrow'}
            with patch.object(d,'load_job',return_value=f.ctx),patch.object(d,'load_state',return_value=f.state),patch.object(d.time,'sleep'):
                r=d.run(f.root,'job','run',observer_factory=lambda *a,**k:f.ob,wait=f.wait)
            self.assertEqual(r['status'],'download_file_observed',r.get('error'));f.ob.click_download.assert_called_once()
        finally:f.tearDown()
