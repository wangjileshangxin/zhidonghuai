import copy, unittest
from erp_return import select_dialog, open_label
from image_stage import StageError
# Real control ID/class/visibility snapshot from V0.13 report. Button label
# was not logged; simulated from user's earlier screenshot of Open dialog.
NODES = [{'class': 'ComboBoxEx32', 'id': 1148, 'visible': True, 'enabled': True, 'filename_parent': False}, {'class': 'ComboBox', 'id': 1148, 'visible': True, 'enabled': True, 'filename_parent': True}, {'class': 'Edit', 'id': 1148, 'visible': True, 'enabled': True, 'filename_parent': True}, {'class': 'ComboBox', 'id': 1136, 'visible': True, 'enabled': True, 'filename_parent': False}, {'class': 'Button', 'id': 1, 'visible': True, 'enabled': True, 'filename_parent': False, 'text': '打开(&O)'}, {'class': 'Button', 'id': 2, 'visible': True, 'enabled': True, 'filename_parent': False, 'text': '取消'}, {'class': 'Button', 'id': 1038, 'visible': False, 'enabled': False, 'filename_parent': False, 'text': ''}, {'class': 'ToolbarWindow32', 'id': 0, 'visible': True, 'enabled': True, 'filename_parent': False}, {'class': 'ToolbarWindow32', 'id': 0, 'visible': True, 'enabled': True, 'filename_parent': False}, {'class': 'ToolbarWindow32', 'id': 1001, 'visible': True, 'enabled': True, 'filename_parent': False}, {'class': 'ToolbarWindow32', 'id': 0, 'visible': True, 'enabled': True, 'filename_parent': False}, {'class': 'ComboBoxEx32', 'id': 41477, 'visible': False, 'enabled': True, 'filename_parent': False}, {'class': 'ComboBox', 'id': 41477, 'visible': False, 'enabled': True, 'filename_parent': False}, {'class': 'Edit', 'id': 41477, 'visible': False, 'enabled': True, 'filename_parent': False}]
class Dialog1148Tests(unittest.TestCase):
    def test_real_layout(self):
        e,b=select_dialog(copy.deepcopy(NODES));self.assertEqual(e['id'],1148);self.assertEqual(b['id'],1)
    def test_unassociated(self):
        ns=copy.deepcopy(NODES)
        for n in ns:
            if n['class']=='Edit':n['filename_parent']=False
        with self.assertRaises(StageError):select_dialog(ns)
    def test_duplicate_edit(self):
        ns=copy.deepcopy(NODES);ns.append(next(n.copy() for n in ns if n['class']=='Edit' and n['id']==1148))
        with self.assertRaises(StageError):select_dialog(ns)
    def test_hidden_edit(self):
        ns=copy.deepcopy(NODES)
        for n in ns:
            if n['class']=='Edit':n['visible']=False
        with self.assertRaises(StageError):select_dialog(ns)
    def test_disabled_button(self):
        ns=copy.deepcopy(NODES)
        for n in ns:
            if n['class']=='Button' and n['id']==1:n['enabled']=False
        with self.assertRaises(StageError):select_dialog(ns)
    def test_wrong_button(self):
        ns=copy.deepcopy(NODES)
        for n in ns:
            if n['class']=='Button' and n['id']==1:n['text']='保存(&S)'
        with self.assertRaises(StageError):select_dialog(ns)
    def test_label_variants(self):
        for label in ('打开','打开(&O)','打开（&O）','打开 (O)','&Open','Open...'):
            self.assertTrue(open_label(label),label)
        for label in ('打开其他文件','保存','删除','Open folder','取消'):
            self.assertFalse(open_label(label),label)
