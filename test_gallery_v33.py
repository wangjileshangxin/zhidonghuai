"""Actual six-card screenshot plus simulated hover/carousel transitions.
The real screenshot validates layout/arrow, simulated interactions validate
only the algorithm, not the user's browser behavior.
"""
import unittest,tempfile,shutil
from pathlib import Path
from unittest.mock import patch,Mock
import numpy as np
from PIL import Image
import gallery_vision as gv
import gallery_download as gd
import generation_watch as gen
import visual_download as vd
from image_stage import StageError,decode_image
from core import write_json
import test_generation_v19 as old

T=gen.ROOT/'generation_templates'
IM=np.asarray(Image.open(gen.ROOT/'test_fixtures/gallery_idle_v33.png').convert('RGB'))
INFO=gen.inspect_frame(IM,6,T)
CID='38461044081094914'

class SimGallery:
    """Constructed replay using original screenshot geometry; last two tiles
    are distinct transformations only for the test, not real generated results."""
    def __init__(self,dl):
        self.dl=dl;self.pos=(0,0);self.offset=0;self.clicks=[];self.turns=[]
        self.l,self.top,self.r,self.bottom=gv.layout(IM,INFO,T)['strip']
        self.y=443;self.h=266;self.w=266;self.pitch=272;self.W=self.r-self.l
        self.total=6*self.pitch-6
        self.tiles=[IM[self.y:self.y+self.h,self.l+i*self.pitch:self.l+(i+1)*self.pitch-6].copy() for i in range(3)]
        self.tiles += [np.flip(self.tiles[0],axis=1).copy(),np.flip(self.tiles[1],axis=0).copy(),np.flip(self.tiles[2],axis=1).copy()]
        self.strip=np.full((self.h,self.total,3),255,np.uint8)
        for i,p in enumerate(self.tiles):self.strip[:,i*self.pitch:i*self.pitch+self.w]=p
        self.ref=np.asarray(Image.open(T/'gallery_right_arrow.png').convert('RGB'));self.tip=np.asarray(Image.open(T/'download_tooltip.png').convert('RGB'))
    def frame(self,cid):
        assert cid==CID
        a=IM.copy();a[self.top:self.bottom,self.l:self.r]=255
        a[self.y:self.y+self.h,self.l:self.r]=self.strip[:,self.offset:self.offset+self.W]
        px,py=self.pos;idx=(px-self.l+self.offset)//self.pitch
        if 0<=idx<6 and self.y<=py<self.y+self.h and self.l<=px<self.r:
            x=self.l+idx*self.pitch-self.offset;L=max(x,self.l);R=min(x+self.w,self.r)
            if L<=px<R:
                y0=self.y+100
                gradient=np.linspace(0,.63,self.y+self.h-y0)[:,None,None]
                a[y0:self.y+self.h,L:R]=(a[y0:self.y+self.h,L:R]*(1-gradient)).astype('uint8')
                if abs(px-(x+62))<=4 and abs(py-(self.y+self.h-24))<=4:
                    h,w=self.tip.shape[:2];yy=py-20-h;xx=px-w//2
                    if xx>=0:a[yy:yy+h,xx:xx+w]=self.tip
        if self.offset<self.total-self.W:
            h,w=self.ref.shape[:2];a[562:562+h,1604:1604+w]=self.ref
        if self.offset>0:
            h,w=self.ref.shape[:2];a[562:562+h,self.l+3:self.l+3+w]=self.ref[:,::-1]
        return a,(0,0)
    def address(self):return 'https://doubao.com/chat/'+CID
    def move(self,pt):self.pos=pt
    def pointer(self):return self.pos
    def click_gallery_arrow(self,pt,cid):
        self.turns.append(pt);self.offset=self.total-self.W if pt[0]>1000 else 0
    def click_download(self,pt,cid):
        i=(pt[0]-self.l+self.offset)//self.pitch
        assert i not in self.clicks,(i,self.clicks)
        self.clicks.append(i)
        Image.fromarray(self.tiles[i]).save(self.dl/f'new_{i}.png')
    def wait(self,folder,before,hashes):
        p=next(p for p in folder.glob('*.png') if p.name.casefold() not in before)
        b=p.read_bytes();return p,b,decode_image(b)

class GalleryVisionTests(unittest.TestCase):
    def test_real_six_completion_not_fixed_text(self):
        self.assertEqual(INFO['state'],'completion_candidate')
        self.assertEqual(INFO['completion_evidence'],'gallery_system_marker')
        self.assertGreater(INFO['marker_score'],.99)
    def test_real_arrow(self):
        g=gv.layout(IM,INFO,T)
        self.assertEqual(gv.arrows(IM,g,T)['right']['point'],(1620,578))
        self.assertNotIn('left',gv.arrows(IM,g,T))
    def test_real_single_is_not_gallery(self):
        a=np.asarray(Image.open(gen.ROOT/'test_fixtures/download_idle_v30.png'))
        self.assertEqual(gen.inspect_frame(a,6,T)['state'],'idle_unconfirmed')
    def test_no_hover_no_card_or_tooltip(self):
        g=gv.layout(IM,INFO,T);self.assertIsNone(gv.hover_card(IM,IM,g,(635,577)))
        self.assertIsNone(gv.tooltip(IM,(590,438,856,710),(652,686),g,T))
    def test_actual_previous_single_hover_overlay_and_tooltip(self):
        a=np.asarray(Image.open(gen.ROOT/'test_fixtures/download_idle_v30.png'))
        h=np.asarray(Image.open(gen.ROOT/'test_fixtures/download_hover_v30.png'))
        aligned=a.copy();aligned[4:4+h.shape[0],:h.shape[1]]=h
        g=gv.layout(a,vd.geometry(a,T),T)
        card=gv.hover_card(a,aligned,g,(652,679))
        self.assertEqual(card,(590,430,793,703))
        self.assertGreater(gv.tooltip(aligned,card,(652,679),g,T)['tooltip_score'],.98)
    def test_simulated_hover_card_and_clip(self):
        a=SimGallery(None);base,_=a.frame(CID);g=gv.layout(base,INFO,T);nav=gv.arrows(base,g,T)
        a.move((635,577));h,_=a.frame(CID);card=gv.hover_card(base,h,g,(635,577))
        self.assertIsNotNone(card);self.assertAlmostEqual(card[0],590,delta=5);self.assertTrue(gv.full_card(card,g,nav,0))
        a.move((1520,577));h,_=a.frame(CID);card=gv.hover_card(base,h,g,(1520,577));self.assertIsNotNone(card);self.assertFalse(gv.full_card(card,g,nav,0))
    def test_simulated_pan_unique_overlap(self):
        a=SimGallery(None);b,_=a.frame(CID);a.offset=a.total-a.W;c,_=a.frame(CID);g=gv.layout(b,INFO,T)
        self.assertAlmostEqual(gv.pan_shift(b,c,g),a.offset,delta=1)
        self.assertIsNone(gv.pan_shift(b,b,g))
    def test_tooltip_only_at_own_card(self):
        a=SimGallery(None);b,_=a.frame(CID);g=gv.layout(b,INFO,T);a.move((652,685));h,_=a.frame(CID)
        self.assertTrue(gv.tooltip(h,(590,438,856,709),(652,685),g,T))
        self.assertIsNone(gv.tooltip(h,(862,438,1128,709),(652,685),g,T))

class GallerySessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.job=self.root/'job';self.job.mkdir();self.dl=self.root/'downloads';self.dl.mkdir()
        shutil.copytree(T,self.root/'generation_templates');self.ctx={'root':self.root,'job':self.job,'count':6,'files':[{'sha256':'orig'}]};self.ob=SimGallery(self.dl)
        self.out={'viewport_events':[],'count':6,'click_intent':False,'downloaded_count':0}
    def tearDown(self):self.tmp.cleanup()
    def run_gallery(self):
        with patch('gallery_download.inspect_frame',return_value=INFO):
            return gd.gallery_session(self.ctx,self.ob,CID,self.dl,vd.snapshot(self.dl),self.out,lambda:None,self.ob.wait,vd.snapshot,sleep=lambda _:None)
    def test_all_six_ordered_once(self):
        r=self.run_gallery();self.assertEqual(r['status'],'download_file_observed');self.assertEqual(self.ob.clicks,list(range(6)));self.assertEqual(len(self.ob.turns),1)
        self.assertTrue(r['actual_result_count_verified']);self.assertEqual(r['downloaded_count'],6)
        self.assertEqual([x['index'] for x in r['gallery_items']],list(range(1,7)))
    def test_current_gallery_starts_at_end_then_reset(self):
        self.ob.offset=self.ob.total-self.ob.W
        r=self.run_gallery();self.assertEqual(self.ob.clicks,list(range(6)));self.assertEqual(len(self.ob.turns),2)
    def test_no_tooltip_never_click(self):
        with patch('gallery_download.tooltip',return_value=None),self.assertRaises(StageError):self.run_gallery()
        self.assertEqual(self.ob.clicks,[]);self.assertFalse(self.out['click_intent'])
    def test_partial_count_never_mark_complete(self):
        self.ctx['count']=5
        with self.assertRaises(StageError):self.run_gallery()
        self.assertNotEqual(self.out.get('status'),'download_file_observed')
        self.assertFalse(self.out.get('actual_result_count_verified',False))

class FocusTests(unittest.TestCase):
    def setUp(self):self.f=old.GenerationSequence();self.f.setUp()
    def tearDown(self):self.f.tearDown()
    def test_known_chat_focus_recovery_then_two_new_frames(self):
        cid='12345678';self.f.o.conversation_id=cid;self.f.o.restore_generation_focus.return_value=True
        cand=(cid,{'state':'completion_candidate','completion_evidence':'gallery'})
        r=self.f.watch([(cid,{'state':'generating'}),cand,gen.GenerationFocusLost(),cand,cand],timeout=20)
        self.assertEqual(r['status'],'completion_observed',r.get('error'));self.assertEqual(len(r['focus_events']),1)
    def test_focus_no_bound_stops_without_recovery(self):
        self.f.o.conversation_id=None
        r=self.f.watch([gen.GenerationFocusLost()],timeout=20)
        self.assertEqual(r['status'],'generation_unconfirmed');self.f.o.restore_generation_focus.assert_not_called()
    def test_focus_recovery_cap(self):
        cid='12345678';self.f.o.conversation_id=cid;self.f.o.restore_generation_focus.return_value=True
        r=self.f.watch([(cid,{'state':'generating'})]+[gen.GenerationFocusLost()]*3,timeout=20)
        self.assertEqual(r['status'],'generation_unconfirmed');self.assertEqual(len(r['focus_events']),2)


class AutomaticHandoffTests(unittest.TestCase):
    def test_gui_handoff_single_and_six_without_manual_button(self):
        import queue
        from workflow_console import App
        for n in (1,6):
            a=Mock();a.q=queue.Queue();a.buttons=[];a.busy=True
            r={'status':'completion_observed','count':n,'platform':'豆包','completion_basis':'observed_busy_then_complete'}
            a.q.put(('generation_done',r))
            with patch('workflow_console.latest_report',return_value={}):App.poll(a)
            a.start_visual_download.assert_called_once_with(r,manual=False);a.download_current.assert_not_called()
    def test_generation_unconfirmed_does_not_handoff(self):
        import queue
        from workflow_console import App
        a=Mock();a.q=queue.Queue();a.buttons=[];a.busy=True
        a.q.put(('generation_done',{'status':'generation_unconfirmed','count':6,'platform':'豆包'}))
        with patch('workflow_console.latest_report',return_value={}):App.poll(a)
        a.start_visual_download.assert_not_called()
    def test_multi_run_archives_order_and_verified_return(self):
        f=GallerySessionTests();f.setUp()
        try:
            c={**f.ctx,'product_id':'984469599','platform':'豆包'}
            a={'job_id':'job','run_id':'run','product_id':c['product_id'],'count':6,'platform':'豆包','send_dispatched':True,'status':'send_dispatched_unverified','browser_target':{'hwnd':1,'pid':1,'browser_exe':'test.exe'}}
            write_json(c['job']/'generation.json',{**a,'status':'completion_observed','conversation_id':CID,'busy_seen':True})
            write_json(c['root']/'data/config.json',{'download':str(f.dl)})
            # Native interactors replaced by screenshot replay, real job/download/return gates remain.
            with patch.object(vd,'load_job',return_value=c),patch.object(vd,'load_state',return_value=a),patch('gallery_download.inspect_frame',return_value=INFO),patch('gallery_download.gallery_session',side_effect=lambda *args:gd_original(*args,sleep=lambda _:None)):
                r=vd.run(c['root'],'job','run',observer_factory=lambda *args,**kwargs:f.ob,wait=f.ob.wait)
                self.assertEqual(r['status'],'download_file_observed',r.get('error'));self.assertFalse(r['manual_test'])
                self.assertEqual(len(vd.verified_return_files(c)),6)
                with self.assertRaises(StageError):vd.run(c['root'],'job','run',observer_factory=lambda *args,**kwargs:f.ob,wait=f.ob.wait)
                self.assertEqual(f.ob.clicks,list(range(6)))
                Path(r['gallery_items'][0]['download_file']).write_bytes(b'changed')
                with self.assertRaises(StageError):vd.verified_return_files(c)
        finally:f.tearDown()

gd_original=gd.gallery_session
if __name__=='__main__':unittest.main()

