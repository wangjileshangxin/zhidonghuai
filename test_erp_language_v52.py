"""Regression for the V0.51C description-label stop (before any ERP write)."""
import unittest
from unittest.mock import Mock
from erp_field_language import classify_label,strictly_grouped,label_regions,ORDER
from copy_native_v39 import ERP

def nodes():
    group={'hwnd':90,'aid':'lans','type':'ZYing.UI.ETabMulti','enabled':True,'rect':[546,260,1896,691]}
    fields={}
    for i,(key,(t,b)) in enumerate(zip(ORDER,[(300,377),(382,439),(444,501),(506,563),(568,687)])):
        fields[key]={'hwnd':100+i,'aid':key,'type':'ZYing.UI.ETextAreaMulti','enabled':True,'rect':[546,t,1896,b]}
    scroll={'hwnd':12,'rect':[535,90,1910,1000]}
    return group,fields,scroll

class LanguageTests(unittest.TestCase):
    def test_description_text_and_crop(self):
        self.assertEqual(classify_label('txtIntro','产品描述：不要输入html标签（英语）'),'verified')
        self.assertEqual(classify_label('txtIntro','产品描述：不要输入html标签（德语）'),'conflict')
        self.assertEqual(classify_label('txtIntro','产品描述：不要输入html标签（英 语）'),'verified')
        self.assertEqual(classify_label('txtIntro','产品描述：不要输入html标签'),'unreadable')
        self.assertEqual(classify_label('txtIntro','要点说明（英语）'),'conflict')
        for region in label_regions([546,568,1896,687]):
            self.assertLessEqual(region[2]-region[0],560)
            self.assertLessEqual(region[3]-region[1],25)
    def test_native_parent_and_order(self):
        g,f,s=nodes()
        self.assertTrue(strictly_grouped(g,f,lambda a,b:a==90 and b in range(100,105)))
        self.assertFalse(strictly_grouped(g,f,lambda a,b:b!=104))
        f['txtIntro']['rect']=[546,520,1896,687]
        self.assertFalse(strictly_grouped(g,f,lambda a,b:True))
    def test_group_duplicates_rejected(self):
        g,f,s=nodes();f['txtIntro']['hwnd']=f['txtBullet']['hwnd']
        self.assertFalse(strictly_grouped(g,f,lambda a,b:True))

class FallbackTests(unittest.TestCase):
    def make(self,states):
        e=ERP.__new__(ERP);e.field_diagnostics={};e.field_progress=Mock()
        g,f,s=nodes();e.guard=Mock();e.language_group=Mock(return_value=(g,f,s))
        e.label_evidence=Mock(side_effect=lambda n,aid:(states.get(aid,'unreadable'),[{'text':aid,'state':states.get(aid,'unreadable')}],None))
        return e,g,f,s
    def test_latest_failure_two_anchors_now_pass(self):
        e,g,f,s=self.make({'txtIntro':'unreadable','txtBullet':'verified','txtKeys':'verified'})
        e.english(f['txtIntro'],'txtIntro')
        self.assertEqual(e.field_diagnostics['txtIntro']['label_method'],'native_group_two_english_headers')
        self.assertEqual(e.field_diagnostics['txtIntro']['state'],'label_verified')
        e.field_event('txtIntro','reading');e.field_event('txtIntro','verified',method='fresh_clipboard')
        self.assertEqual(e.field_diagnostics['txtIntro']['label_method'],'native_group_two_english_headers')
    def test_direct_label_no_fallback(self):
        e,g,f,s=self.make({'txtIntro':'verified'})
        e.english(f['txtIntro'],'txtIntro');e.language_group.assert_not_called()
    def test_target_wrong_language_stops_even_with_english_neighbors(self):
        e,g,f,s=self.make({'txtIntro':'conflict','txtBullet':'verified','txtKeys':'verified'})
        with self.assertRaises(RuntimeError):e.english(f['txtIntro'],'txtIntro')
        e.language_group.assert_not_called()
    def test_target_capture_failure_does_not_infer_language(self):
        e,g,f,s=self.make({'txtIntro':'capture_failed','txtBullet':'verified','txtKeys':'verified'})
        with self.assertRaises(RuntimeError):e.english(f['txtIntro'],'txtIntro')
        e.language_group.assert_not_called()
    def test_only_one_anchor_stops(self):
        e,g,f,s=self.make({'txtBullet':'verified'})
        with self.assertRaises(RuntimeError):e.english(f['txtIntro'],'txtIntro')
        self.assertEqual(e.field_diagnostics['txtIntro']['state'],'label_unverified')
    def test_neighbor_conflict_stops(self):
        e,g,f,s=self.make({'txtBullet':'verified','txtKeys':'conflict','txtBrief':'verified'})
        with self.assertRaises(RuntimeError):e.english(f['txtIntro'],'txtIntro')
    def test_changed_group_stops(self):
        e,g,f,s=self.make({'txtBullet':'verified','txtKeys':'verified'})
        e.language_group.side_effect=[(g,f,s),({**g,'hwnd':91},f,s)]
        with self.assertRaises(RuntimeError):e.english(f['txtIntro'],'txtIntro')
    def test_clipped_anchors_not_used(self):
        e,g,f,s=self.make({'txtBullet':'verified','txtKeys':'verified','txtBrief':'verified'})
        s['rect']=[535,565,1910,1000]
        with self.assertRaises(RuntimeError):e.english(f['txtIntro'],'txtIntro')
    def test_old_evidence_cleared_on_new_locate(self):
        e,g,f,s=self.make({'txtIntro':'verified'})
        e.english(f['txtIntro'],'txtIntro');e.field_event('txtIntro','locating_for_write')
        self.assertNotIn('label_method',e.field_diagnostics['txtIntro'])
class IntegratedFallbackTests(unittest.TestCase):
    def test_saved_result_fills_once_without_browser(self):
        import tempfile
        from pathlib import Path
        from core import write_json
        from test_amazon_copy_v39 import FakeERP,PID,URL
        from test_copy_task_router_v51 import task,ID1
        from amazon_copy_flow import run
        class SimulatedNative(FakeERP):
            def __init__(self):
                super().__init__()
                self.g,self.fields,self.sc=nodes()
                self.native=ERP.__new__(ERP)
                self.native.field_diagnostics={};self.native.field_progress=None
                self.native.guard=Mock()
                self.native.language_group=Mock(return_value=(self.g,self.fields,self.sc))
                self.native.label_evidence=Mock(side_effect=lambda n,aid:('unreadable' if aid=='txtIntro' else 'verified',[],None))
            def inspect_all(self):
                for key in self.values:self.native.english(self.fields[key],key)
                return super().inspect_all()
            def apply_one(self,key,value,old):
                self.native.english(self.fields[key],key)
                super().apply_one(key,value,old)
        e=SimulatedNative()
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);write_json(root/'data'/'copy_history'/ID1/'report.json',task())
            forbidden=Mock(side_effect=AssertionError('must not regenerate'))
            r=run(root,erp_factory=lambda _:e,browser_factory=forbidden,public_fetch=forbidden)
            self.assertEqual(r['status'],'submission_ui_completed')
            self.assertEqual(e.writes,list(e.values));self.assertEqual(e.clicks,1)
            self.assertFalse(r['ai_regenerated']);forbidden.assert_not_called()
            r2=run(root,erp_factory=lambda _:e,browser_factory=forbidden,public_fetch=forbidden)
            self.assertEqual(r2['status'],'already_saved');self.assertEqual(e.clicks,1)
    def test_failed_label_never_writes(self):
        import tempfile
        from pathlib import Path
        from core import write_json
        from test_amazon_copy_v39 import FakeERP
        from test_copy_task_router_v51 import task,ID1
        from amazon_copy_flow import run
        e=FakeERP()
        native=ERP.__new__(ERP);native.field_diagnostics={};native.field_progress=None
        g,f,s=nodes();native.label_evidence=Mock(return_value=('conflict',[],None))
        e.inspect_all=lambda:native.english(f['txtIntro'],'txtIntro')
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);write_json(root/'data'/'copy_history'/ID1/'report.json',task())
            forbidden=Mock(side_effect=AssertionError('must not regenerate'))
            r=run(root,erp_factory=lambda _:e,browser_factory=forbidden,public_fetch=forbidden)
            self.assertEqual(r['status'],'stopped_before_erp_write')
            self.assertFalse(r['write_started']);self.assertEqual(e.clicks,0);self.assertFalse(e.writes)
            forbidden.assert_not_called()
if __name__=='__main__':unittest.main()
