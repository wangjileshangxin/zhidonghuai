import unittest
from pathlib import Path
from unittest.mock import patch
from test_image_stage import pic
import test_image_stage as fixture
from image_stage import StageError
from erp_return import prepare, current, checked_paths, confirm_added, publish, unique_target, select_dialog, filename_text

class ReturnTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.ImageStageTests();self.f.setUp();self.c=self.f.ctx
        self.status=patch('erp_return.status',return_value={'manual_submission_confirmed':True});self.status.start()
        self.paths=[]
        for i,color in enumerate(['white','yellow','black'],1):
            p=self.f.root/f'{i}.png';p.write_bytes(pic(color));self.paths.append(p)
    def tearDown(self):self.status.stop();self.f.tearDown()
    def test_batch(self):
        r=prepare(self.c,self.paths);self.assertEqual(r['status'],'prepared');self.assertEqual(len(checked_paths(self.c,r)),3);self.assertFalse(r['erp_modified']);self.assertFalse(r['originals_deleted']);self.assertFalse(r['save_clicked'])
    def test_count(self):
        with self.assertRaises(StageError):prepare(self.c,self.paths[:2])
        self.assertIsNone(current(self.c))
    def test_original(self):
        with self.assertRaises(StageError):prepare(self.c,[self.c['job']/'input'/'01.png',*self.paths[1:]])
    def test_duplicate(self):
        with self.assertRaises(StageError):prepare(self.c,[self.paths[0]]*3)
    def test_corrupt(self):
        self.paths[2].write_text('bad')
        with self.assertRaises(StageError):prepare(self.c,self.paths)
        self.assertIsNone(current(self.c))
    def test_already_prepared(self):
        prepare(self.c,self.paths)
        with self.assertRaises(StageError):prepare(self.c,self.paths)
    def test_tampered(self):
        r=prepare(self.c,self.paths);p=checked_paths(self.c,r)[0];p.write_bytes(pic('purple'))
        with self.assertRaises(StageError):checked_paths(self.c,r)
    def test_not_sent(self):
        with patch('erp_return.status',return_value={'manual_submission_confirmed':False}):
            with self.assertRaises(StageError):prepare(self.c,self.paths)
    def test_wrong_id(self):
        r=prepare(self.c,self.paths);r['product_id']='111111111';publish(self.c,r)
        with self.assertRaises(StageError):current(self.c)
    def test_confirm_before_dispatch(self):
        prepare(self.c,self.paths)
        with self.assertRaises(StageError):confirm_added(self.c,3)
    def test_confirm_count(self):
        r=prepare(self.c,self.paths);publish(self.c,{**r,'status':'dispatched_unverified'})
        with self.assertRaises(StageError):confirm_added(self.c,2)
    def test_confirm_after_dispatch(self):
        r=prepare(self.c,self.paths);publish(self.c,{**r,'status':'dispatched_unverified'})
        a=confirm_added(self.c,3);self.assertTrue(a['erp_modified']);self.assertFalse(a['save_clicked']);self.assertFalse(a['quality_verified'])
        with self.assertRaises(StageError):confirm_added(self.c,3)

class TargetTests(unittest.TestCase):
    def setUp(self):
        self.nodes=[{'type':'ZYing.Detail.Sale','aid':'984469599','visible':True},{'type':'ZYing.UI.EPic','aid':'epic','visible':True,'sale_child':True}]
        self.dialog=[{'class':'Edit','visible':True,'enabled':True,'id':1001,'filename_parent':True},{'class':'Button','visible':True,'enabled':True,'id':1,'text':'打开(&O)'}]
    def test_target(self):self.assertEqual(unique_target(self.nodes,'984469599')[1]['aid'],'epic')
    def test_wrong_product(self):
        with self.assertRaises(StageError):unique_target(self.nodes,'111111111')
    def test_wrong_panel(self):
        self.nodes[1]['aid']='imgs'
        with self.assertRaises(StageError):unique_target(self.nodes,'984469599')
    def test_dialog(self):self.assertEqual(select_dialog(self.dialog)[1]['id'],1)
    def test_wrong_dialog(self):
        self.dialog[1]['text']='删除'
        with self.assertRaises(StageError):select_dialog(self.dialog)
    def test_ambiguous_edit(self):
        with self.assertRaises(StageError):select_dialog(self.dialog+[self.dialog[0].copy()])
    def test_path_quotes(self):self.assertEqual(filename_text([Path('one file.jpg'),Path('two.png')]),'"one file.jpg" "two.png"')
