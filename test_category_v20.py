import unittest
from unittest.mock import Mock
from task02b import category_names, label_points, seek_label, filter_verified
from task02f2 import current_detail_state
from task03_start import verified

def row(text,y=10,score=.99):
    return {'text':text,'score':score,'box':[[5,y],[85,y],[85,y+12],[5,y+12]]}

class CategoryTests(unittest.TestCase):
    rect=(100,200,310,610)
    def test_parent_plus(self):
        self.assertEqual(label_points([row('尹行 +')],'尹行',self.rect,parent=True),[(145,216)])
    def test_parent_count(self):
        self.assertEqual(len(label_points([row('跟铺 + (533)')],'跟铺',self.rect,parent=True)),1)
    def test_exact_name_not_partial(self):
        self.assertFalse(label_points([row('高征11 +')],'高征',self.rect,parent=True))
    def test_exact_child(self):
        self.assertEqual(len(label_points([row('限位开关/微动开关')],'限位开关/微动开关',self.rect)),1)
    def test_low_confidence(self):
        self.assertFalse(label_points([row('尹行 +',score=.82)],'尹行',self.rect,parent=True))
    def test_selected_path(self):
        self.assertTrue(filter_verified([row('尹行／灯带 (7)')],'尹行','灯带'))
        self.assertFalse(filter_verified([row('尹行／灯带')],'跟铺','开发'))
        self.assertFalse(filter_verified([row('尹行／灯带配件')],'尹行','灯带'))
    def test_search_scroll_from_middle(self):
        pages=[[row('公司（跟铺）+')],[row('跟铺 + (533)')],[row('尹行 +')],[row('刘瓒 +')]]
        i=[1]; directions=[]
        def read():return self.rect,None,pages[i[0]]
        def scroll(d):directions.append(d);i[0]=min(len(pages)-1,max(0,i[0]-d))
        self.assertEqual(seek_label(read,scroll,'尹行',parent=True)[2],(145,216))
        self.assertIn(1,directions);self.assertIn(-1,directions)
    def test_right_column_search(self):
        pages=[[row('灯带')],[row('类目8')]]
        i=[0]
        def scroll(d):i[0]=min(1,max(0,i[0]-d))
        self.assertEqual(seek_label(lambda:(self.rect,None,pages[i[0]]),scroll,'类目8')[2],(145,216))
    def test_missing_terminates(self):
        scroll=Mock()
        with self.assertRaisesRegex(RuntimeError,'未找到'):
            seek_label(lambda:(self.rect,None,[row('高征 +')]),scroll,'其他人',parent=True)
        self.assertEqual(scroll.call_count,4)
    def test_duplicate_stops(self):
        scroll=Mock()
        with self.assertRaisesRegex(RuntimeError,'多个同名'):
            seek_label(lambda:(self.rect,None,[row('尹行 +'),row('尹行 +',30)]),scroll,'尹行',parent=True)
        scroll.assert_not_called()
    def test_visible_immediate(self):
        scroll=Mock()
        seek_label(lambda:(self.rect,None,[row('尹行 +')]),scroll,'尹行',parent=True)
        scroll.assert_not_called()
    def test_input(self):
        self.assertEqual(category_names(' 尹行 ',' 灯带 '),('尹行','灯带'))
        with self.assertRaises(ValueError):category_names('','开发')

class CurrentProductTests(unittest.TestCase):
    first='984469599';new='123456789'
    def probe(self,tabs,body,sale,expected=None):
        return current_detail_state([row(t) for t in tabs],[row(t) for t in body],sale,expected)
    def test_new_category(self):
        for cat in ('跟铺/开发','尹行/灯带','全部分类','高征/类目8',''):
            with self.subTest(cat=cat):
                self.assertEqual(self.probe([self.new+' x'],['产品编号：'+self.new,cat],[self.new]),('verified',self.new))
    def test_multi_tab(self):
        self.assertEqual(self.probe([self.first+' x',self.new+' x'],['商品编号：'+self.new],[self.new]),('verified',self.new))
    def test_old_product_rejected(self):
        self.assertEqual(self.probe([self.first+' x',self.new+' x'],['产品编号：'+self.first],[self.first],self.new),('id_mismatch',None))
    def test_body_sale_mismatch(self):
        self.assertEqual(self.probe([self.first+' x',self.new+' x'],['产品编号：'+self.first],[self.new]),('id_mismatch',None))
    def test_other_tab_not_sufficient(self):
        self.assertNotEqual(self.probe([self.first+' x'],['产品编号：'+self.new],[self.new])[0],'verified')
    def test_loading_and_missing_sale(self):
        self.assertEqual(self.probe([self.new+' x'],['正在加载'],[self.new]),('loading',None))
        self.assertNotEqual(self.probe([self.new+' x'],['产品编号：'+self.new],[])[0],'verified')
    def test_multiple_sales(self):
        self.assertEqual(self.probe([self.first+' x',self.new+' x'],['产品编号：'+self.new],[self.first,self.new]),('id_mismatch',None))
    def test_duplicate_tab(self):
        self.assertEqual(self.probe([self.new+' x',self.new+' x'],['产品编号：'+self.new],[self.new]),('tab_ambiguous',None))
    def test_reporting_two_checks(self):
        h={'state':'verified','tab_ids':[self.new],'all_tab_ids':[self.first,self.new],'body_ids':[self.new],'sale_ids':[self.new]}
        self.assertTrue(verified({'status':'detail_id_verified','product_id':self.new,'history':[h,h]}))
if __name__=='__main__':unittest.main()
