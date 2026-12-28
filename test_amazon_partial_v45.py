"""V0.45C: any verified subset can be archived and sent; zero may not."""
import itertools,json,tempfile,unittest
from pathlib import Path
from amazon_content import check_content
from amazon_dom_bridge import Session
from amazon_source_archive import source_text
from amazon_copy_flow import run
from copy_contract_v39 import prompt_for
from test_amazon_copy_v39 import PID,URL,SOURCE,FakeERP,FakeBrowser,Clock
from core import write_json

KEYS=('title','bullets','description')
EMPTY={'title':'','bullets':[],'description':''}
CLIENT='a'*32
def subset(keys):return {k:SOURCE[k] if k in keys else EMPTY[k] for k in KEYS}

class PartialTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name)
        (self.root/'prompts').mkdir();(self.root/'prompts'/'copy_prompt.txt').write_text('Use known facts.')
        write_json(self.root/'data'/'config.json',{'copy_ai':'豆包'})
    def bridge(self,source,counts=None,**extra):
        diag={};s=Session(self.root,URL,diag)
        _,j=s.route('/job',{'client_id':CLIENT,'protocol':2})
        body={'client_id':CLIENT,'job_id':j['job_id'],'status':'ok','url':URL,
              'source':source,'counts':counts if counts is not None else {k:int(bool(source[k])) for k in KEYS},**extra}
        code,answer=s.route('/result',body);return s,code,answer,diag
    def test_every_nonempty_subset_validated_by_bridge(self):
        for n in (1,2,3):
            for keys in itertools.combinations(KEYS,n):
                with self.subTest(keys=keys):
                    s,code,answer,diag=self.bridge(subset(keys))
                    self.assertEqual(code,200);self.assertTrue(answer['accepted'])
                    self.assertEqual(s.result['missing_sections'],[k for k in KEYS if k not in keys])
                    self.assertEqual(diag['available_sections'],n)
    def test_old_extension_never_gets_a_background_job(self):
        diag={};session=Session(self.root,URL,diag)
        code,answer=session.route('/job',{'client_id':CLIENT})
        self.assertEqual(code,409);self.assertNotIn('job_id',answer)
        self.assertTrue(diag['outdated_extension_observed']);self.assertFalse(session.connected)
        self.assertEqual(session.route('/job',{'client_id':CLIENT,'protocol':2})[0],200)
    def test_zero_fields_rejected(self):
        s,code,_,_=self.bridge(EMPTY)
        self.assertEqual(code,400);self.assertIsNone(s.result)
    def test_unverified_title_cannot_be_passed_to_ai(self):
        s,code,_,_=self.bridge(SOURCE,counts={'title':0,'bullets':1,'description':1})
        self.assertEqual(code,400);self.assertIsNone(s.result)
    def test_duplicate_title_resolved_and_logged(self):
        s,code,_,diag=self.bridge(SOURCE,raw_counts={'title':2,'bullets':1,'description':1},
                                 title_strategy='main_product_heading',visible_title_count=2,
                                 main_title_count=1,background_only=True)
        self.assertEqual(code,200);self.assertEqual(diag['raw_dom_counts']['title'],2)
        self.assertEqual(diag['dom_counts']['title'],1);self.assertTrue(diag['background_only'])
    def test_conflicting_titles_omitted(self):
        s,code,_,diag=self.bridge(subset(('bullets','description')),raw_counts={'title':2,'bullets':1,'description':1},
                                  field_status={'title':'ambiguous_omitted'})
        self.assertEqual(code,200);self.assertEqual(s.result['title'],'')
        self.assertEqual(diag['field_status']['title'],'ambiguous_omitted')
    def test_empty_title_archive_and_prompt_labels(self):
        source=subset(('description',))
        self.assertIn('未读取到原标题',source_text(source))
        p,_=prompt_for(PID,URL,source,'Use known facts.')
        self.assertIn('产品描述：\n'+SOURCE['description'],p);self.assertNotIn('Missing Original Sections',p);self.assertIn('不得把 ASIN 当作型号',p)
        self.assertIn(SOURCE['description'],p)
    def test_all_seven_subsets_reach_ai_test_without_erp_write(self):
        for i,keys in enumerate(k for n in (1,2,3) for k in itertools.combinations(KEYS,n)):
            with self.subTest(keys=keys):
                erp=FakeERP();browser=FakeBrowser();clock=Clock();src=subset(keys)
                def fetch(root,url,diag,progress):
                    return check_content(**src,allow_partial=True)
                r=run(self.root,run_id=f'{i+1:032x}',erp_factory=lambda _:erp,browser_factory=lambda *_:browser,
                      bridge_fetch=fetch,clock=clock.now,sleep=clock.sleep,timeout=10,test_only=True)
                self.assertEqual(r['status'],'copy_test_passed');self.assertEqual(browser.sent,1)
                self.assertTrue(r['source_saved']);self.assertEqual(erp.clicks,0);self.assertFalse(erp.writes)
                self.assertEqual(r['source_missing_sections'],[k for k in KEYS if k not in keys])
                record=json.loads((self.root/r['source_json']).read_text())
                self.assertEqual({k:record['source'][k] for k in KEYS},src)
    def test_zero_fields_never_archives_or_sends(self):
        erp=FakeERP();b=FakeBrowser()
        r=run(self.root,run_id='f'*32,erp_factory=lambda _:erp,browser_factory=lambda *_:b,
              bridge_fetch=lambda *a,**k:EMPTY,test_only=True)
        self.assertEqual(r['status'],'stopped_before_send');self.assertFalse(r['source_saved'])
        self.assertFalse(b.sent);self.assertFalse(erp.writes)
    def test_legacy_strict_check_unchanged(self):
        with self.assertRaises(ValueError):check_content(**subset(('description',)))
    def test_challenge_title_rejected_even_with_other_fields(self):
        with self.assertRaises(ValueError):check_content('Robot Check',['a'],'some description',allow_partial=True)

if __name__=='__main__':unittest.main()
