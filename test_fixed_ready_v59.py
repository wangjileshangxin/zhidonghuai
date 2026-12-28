import json,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from fixed_dialogs import select_existing,save,CACHE
from test_fixed_dialogs_v47 import Tabs,A,B,C,url
from auto_draft import AutoAdapter
from image_stage import StageError

class RestoringTabs(Tabs):
    def __init__(self,root):
        super().__init__(root);self.creates=0;self.navigations=[];self.fail_nav=False
    def new_tab(self):
        self.creates+=1;rid=(10+self.creates,);self.addresses[rid]='about:blank';self.selected=rid;return rid
    def navigate_tab(self,rid,desired):
        self.navigations.append((rid,desired))
        if self.fail_nav:raise RuntimeError('navigation failed')
        self.addresses[rid]=desired

class RestoreTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);(self.root/'data').mkdir();save(self.root,url(A),url(B))
        self.tabs=RestoringTabs(self.root)
        self.addCleanup(patch.stopall);patch('fixed_dialogs.time.sleep').start()
    def test_missing_image_opens_exact_old_chat_once(self):
        t=self.tabs;del t.addresses[(1,)]
        before=dict(t.addresses)
        rid=select_existing(t,'image',A,restore=True)
        self.assertEqual(t.navigations,[(rid,url(A))]);self.assertEqual(t.creates,1)
        self.assertEqual({k:t.addresses[k] for k in before},before)
        self.assertEqual(select_existing(t,'image',A,restore=True),rid);self.assertEqual(t.creates,1)
        self.assertEqual(select_existing(t,'copy',B,restore=True),(2,));self.assertEqual(t.creates,1)
    def test_missing_copy_opens_exact_old_chat(self):
        t=self.tabs;del t.addresses[(2,)]
        rid=select_existing(t,'copy',B,restore=True)
        self.assertEqual(t.navigations,[(rid,url(B))]);self.assertEqual(t.addresses[(1,)],url(A))
    def test_unknown_address_prevents_opening(self):
        t=self.tabs;del t.addresses[(1,)]
        original=t.address
        def address():
            if t.selected==(2,):raise ValueError('unreadable')
            return original()
        t.address=address
        with self.assertRaises(ValueError):select_existing(t,'image',A,restore=True)
        self.assertEqual(t.creates,0)
    def test_restore_failure_no_duplicate(self):
        t=self.tabs;del t.addresses[(1,)];t.fail_nav=True
        with self.assertRaises(RuntimeError):select_existing(t,'image',A,restore=True)
        self.assertEqual(t.creates,1)
        self.assertEqual(json.loads((self.root/'data'/CACHE).read_text())['image']['state'],'restoring')
        with self.assertRaises(ValueError):select_existing(t,'image',A,restore=True)
        self.assertEqual(t.creates,1)
    def test_changed_config_blocks_restore(self):
        t=self.tabs;del t.addresses[(1,)]
        with self.assertRaises(ValueError):select_existing(t,'image',C+'9',restore=True)
        self.assertEqual(t.creates,0)

class IdleTests(unittest.TestCase):
    def go(self,empties,states,cards=(),fail=False,address=True):
        a=Mock();a.root=Path('.');a.empty_address.return_value=address
        g={'placeholder_rect':(500,800,190,20),'toolbar_rect':(500,850,328,30)}
        a.last_composer_geometry=g;a.last_composer_frame=object()
        a.preflight.return_value=((600,810),{'placeholder_score':.99})
        a.cards.return_value=list(cards)
        clock=[0.]
        def snap():
            s=states[min(snap.i,len(states)-1)];snap.i+=1
            return {'state':s,'mic_score':.96 if s!='generating' else .1,'stop_score':.05 if s!='generating' else .98}
        snap.i=0
        def empty(*args):
            x=empties[min(empty.i,len(empties)-1)];empty.i+=1;return x
        empty.i=0
        with patch('generation_watch.inspect_frame',side_effect=lambda *args:snap()),patch('attachment_check.empty_composer',side_effect=empty),patch('auto_draft.time.monotonic',side_effect=lambda:clock[0]),patch('auto_draft.time.sleep',side_effect=lambda x:clock.__setitem__(0,clock[0]+x)):
            if fail:
                with self.assertRaises((RuntimeError,StageError)):AutoAdapter.require_fixed_idle(a)
            else:
                self.assertEqual(AutoAdapter.require_fixed_idle(a)[0],(600,810))
        return a
    def test_gray_border_then_focus_and_two_empty_frames(self):
        a=self.go([False,True,True],['idle_unconfirmed'])
        a.click.assert_called_once_with((600,810));self.assertEqual(a.preflight.call_count,3);a.require_empty.assert_called_once()
    def test_busy_then_idle(self):
        a=self.go([True],['generating','generating','idle_unconfirmed'])
        a.click.assert_not_called();self.assertEqual(a.preflight.call_count,4)
    def test_existing_cards_no_focus(self):
        a=self.go([False],['idle_unconfirmed'],cards=[(1,2,3,4)],fail=True)
        a.click.assert_not_called();a.require_empty.assert_not_called()
    def test_never_confirmed_no_paste_or_retry_click(self):
        a=self.go([False],['idle_unconfirmed'],fail=True)
        a.click.assert_called_once();a.require_empty.assert_not_called();a.paste.assert_not_called()
    def test_wrong_conversation_no_action(self):
        a=self.go([True],['idle_unconfirmed'],fail=True,address=False)
        a.click.assert_not_called();a.preflight.assert_not_called()
if __name__=='__main__':unittest.main()
