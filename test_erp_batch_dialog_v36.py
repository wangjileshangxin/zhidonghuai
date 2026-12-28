import tempfile, unittest
from pathlib import Path
from unittest.mock import Mock
from image_stage import StageError
from erp_batch_dialog import plan,address_edit,same_folder,BatchDialog,measurement

class SimDialog:
    """Model the standard native address Edit, directory navigation and filename limit."""
    def __init__(self,initial,limit=260):
        self.folder=initial;self.limit=limit;self.address_open=False;self.focused=2;self.filename='partial old file';self.address_text='';self.entries=0;self.reports=[];self.t=0;self.ignore_navigation=False;self.wrap_wrong=False
    def guard(self):pass
    def nodes(self):
        return [{'hwnd':1,'class':'Edit','id':41477,'address_parent':True,'visible':self.address_open,'enabled':True,'filename_parent':False},
                {'hwnd':2,'class':'Edit','id':1148,'address_parent':False,'visible':True,'enabled':True,'filename_parent':True}]
    def focus(self):return self.focused
    def activate(self):
        self.address_open=True;self.focused=2 if self.wrap_wrong else 1;self.address_text=str(self.folder)
    def write(self,h,text):
        if h==1:self.address_text=text
        else:self.filename=text[:self.limit]
    def read(self,h):return self.address_text if h==1 else self.filename
    def enter(self):
        assert self.focused==1 and self.address_open
        self.entries+=1
        if not self.ignore_navigation:self.folder=Path(self.address_text)
        self.address_open=False;self.focused=2
    def focus_file(self,h):
        assert h==2;self.address_open=False;self.focused=h
    def sleep(self,d):self.t+=d
    def bd(self):
        return BatchDialog(self.guard,self.nodes,self.focus,self.activate,self.write,self.read,self.enter,self.focus_file,self.reports.append,clock=lambda:self.t,sleep=self.sleep)

class BatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name).resolve()
        self.dir=self.root/('a'*92)/'erp_return';self.dir.mkdir(parents=True)
        self.old=self.root/'previous';self.old.mkdir()
        self.paths=[]
        for i in range(1,21):
            p=self.dir/f'{i:03d}.png';p.write_bytes(b'fixture');self.paths.append(p)
    def tearDown(self):self.tmp.cleanup()
    def test_six_original_long_text_replaced_with_59_chars(self):
        paths=self.paths[:6];full=' '.join('"'+str(p)+'"' for p in paths)
        self.assertGreater(len(full),260)
        sim=SimDialog(self.old);b=sim.bd();folder,text,had=b.fill(paths,2)
        self.assertTrue(had);self.assertEqual(folder,self.dir);self.assertEqual(len(text),59);self.assertEqual(sim.filename,text)
        self.assertEqual(sim.entries,1);b.final_check(folder,text,2);self.assertIn({'folder_and_names_rechecked':True},sim.reports)
    def test_twenty_short_names_fit(self):
        sim=SimDialog(self.old);folder,text,_=sim.bd().fill(self.paths,2)
        self.assertEqual(len(text),199);self.assertEqual(sim.filename,text)
    def test_already_correct_folder_no_navigation(self):
        sim=SimDialog(self.dir);b=sim.bd();b.fill(self.paths[:6],2)
        self.assertEqual(sim.entries,0)
    def test_wrong_folder_after_enter_rejected(self):
        sim=SimDialog(self.old);sim.ignore_navigation=True
        with self.assertRaises(StageError):sim.bd().fill(self.paths[:6],2)
        self.assertEqual(sim.filename,'partial old file')
    def test_wrong_address_focus_no_enter(self):
        sim=SimDialog(self.old);sim.wrap_wrong=True
        with self.assertRaises(StageError):sim.bd().fill(self.paths[:6],2)
        self.assertEqual(sim.entries,0)
    def test_short_list_still_truncated_never_verified(self):
        sim=SimDialog(self.old,limit=20)
        with self.assertRaises(StageError):sim.bd().fill(self.paths[:6],2)
        diagnostic=next(x['filename_readback'] for x in sim.reports if 'filename_readback' in x)
        self.assertEqual(diagnostic['expected_length'],59);self.assertEqual(diagnostic['observed_length'],20);self.assertFalse(diagnostic['exact_match'])
    def test_folder_changed_before_open_rejected(self):
        sim=SimDialog(self.old);b=sim.bd();dir,text,_=b.fill(self.paths[:6],2)
        sim.folder=self.old
        with self.assertRaises(StageError):b.final_check(dir,text,2)
    def test_filename_changed_before_open_rejected(self):
        sim=SimDialog(self.old);b=sim.bd();dir,text,_=b.fill(self.paths[:6],2)
        sim.filename='wrong'
        with self.assertRaises(StageError):b.final_check(dir,text,2)
    def test_plan_rejects_wrong_dir_duplicate_missing(self):
        other=self.old/'001.png';other.write_bytes(b'fixture')
        for paths in ([self.paths[0],other],[self.paths[0]]*2,[self.paths[0],self.dir/'missing.png']):
            with self.subTest(paths=paths):
                with self.assertRaises(StageError):plan(paths)
    def test_address_control_never_confuses_file_or_search(self):
        sim=SimDialog(self.old);self.assertIsNone(address_edit(sim.nodes()));sim.activate()
        self.assertEqual(address_edit(sim.nodes())['hwnd'],1)
        with self.assertRaises(StageError):address_edit(sim.nodes()+[sim.nodes()[0]])
        self.assertIsNone(address_edit([{**sim.nodes()[0],'address_parent':False}]))
    def test_same_folder_rejects_untrusted_relative_and_missing(self):
        self.assertTrue(same_folder(str(self.dir),self.dir));self.assertFalse(same_folder('erp_return',self.dir));self.assertFalse(same_folder(str(self.dir/'missing'),self.dir))
    def test_measurements(self):
        self.assertTrue(measurement('a','a')['exact_match']);self.assertFalse(measurement('a','b')['exact_match'])

if __name__=='__main__':unittest.main()
