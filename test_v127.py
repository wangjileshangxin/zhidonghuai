import unittest,tempfile
from pathlib import Path
from unittest.mock import Mock,patch
from PIL import ImageDraw
import test_grid_arrival_v124 as g
import test_batch_v56 as b
import next_product as nav
class Regression(unittest.TestCase):
 def test_short(self):
    f=g.GridArrival();self.addCleanup(f.doCleanups);f.setUp()
    f.before=g.gallery(10);f.after=g.gallery(11)
    box=(860,229,1022,375)
    d=ImageDraw.Draw(f.before)
    d.rectangle((862,231,1019,372),'white')
    d.ellipse((901,262,981,342),'black')
    d.polygon([(909,275),(916,268),(975,326),(968,333)],'orange')
    f.plan=f.nav._snapshot(f.source)[0]
    self.assertEqual(f.plan.target,nav.Card(860,229,162,146))
    im=f.before.crop(box).resize((162,129))
    ImageDraw.Draw(im).rectangle((0,0,161,128),outline='red',width=2)
    ImageDraw.Draw(f.after).rectangle((860,229,1021,374),'#eef4f9')
    f.after.paste(im,(860,229))
    f.nav._detail_photo=Mock(return_value=None)
    f.nav._click_next(f.source,f.plan,f.before,{f.pid},Mock(),lambda:False)
    self.assertTrue(f.nav.arrival_check.get('refit'),f.nav.arrival_check)
    self.assertEqual(f.nav.plan(f.nxt).target,nav.Card(0,458,162,146))
    f.source.mouse.click.assert_called_once()
    plan=f.nav.plan(f.nxt)
    f.dest.g=f.source.g
    third=Mock(h=55,pid=66,product_id='100000013',sale_hwnd=73)
    after=g.gallery(12)
    after.paste(f.before.crop(box),(860,229))
    f.nav._read=Mock(side_effect=lambda e:(f.grid,after if e is third else f.after))
    with patch('copy_native_v39.ERP',return_value=third):
        self.assertEqual(f.nav._click_next(f.dest,plan,f.after,{f.pid,f.nxt},Mock(),lambda:False),third.product_id)
    f.dest.mouse.click.assert_called_once_with(coords=(226,803))
    ImageDraw.Draw(f.after).rectangle((864,232,1018,353),'green')
    self.assertIsNone(nav._registered_pair(f.plan,f.before,f.after,nav.Card(860,229,162,129),{},lambda:None))
 def test_pause(self):
    with tempfile.TemporaryDirectory() as t:
        root=Path(t);ops=b.FakeOps(root)
        import batch_workflow as w
        ops.image=Mock(side_effect=w.ParkedNotReady('pending'))
        r=w.run_batch(root,b.UID,0,ops=ops,pause_images=True)
        self.assertEqual(r['status'],'stopped')
        ops.image.assert_called_once()
        self.assertEqual(r['skipped_count'],0)
        self.assertEqual(ops.idx,0)
 def test_contact(self):
    import generation_watch as watch
    from contextlib import nullcontext
    with tempfile.TemporaryDirectory() as t:
        root=Path(t);job=root/'job';job.mkdir()
        ctx=dict(job=job,root=root,fixed_chat_id='1234567890123456',image_turn_token='a'*20,count=1,platform='doubao',product_id=b.PIDS[0])
        state=dict(job_id='job',run_id=b.UID,phase='await_generation',status='send_dispatched_unverified',send_dispatched=True,prompt_paste_dispatched=True,**{k:ctx[k] for k in ('fixed_chat_id','image_turn_token','platform','product_id','count')})
        b.write_json(job/'marker.json',state)
        ok=dict(status='ok',count=1,index=-1,cid=ctx['fixed_chat_id'],token='a'*20)
        with patch.object(watch,'load_job',return_value=ctx), patch.object(watch,'JobLock',return_value=nullcontext()),patch.object(watch,'load_state',return_value=state),patch('batch_paste.marker',return_value=job/'marker.json'),patch('image_dom.read_turn',side_effect=[dict(status='no_extension_contact'),ok,ok]) as read:
            self.assertEqual(watch.review_fixed(ctx,b.UID)['status'],'completion_observed')
            self.assertEqual([c.kwargs['max_wait'] for c in read.call_args_list],[12,38,12])
 def test_review(self):
    with tempfile.TemporaryDirectory() as t:
        root=Path(t);ops=b.FakeOps(root)
        b.write_json(root/'data'/'copy_review_queue'/(b.PIDS[0]+'.json'),dict(product_id=b.PIDS[0],reason='submit_dispatched_unverified',copy_run_id=b.UID))
        r=b.run_batch(root,b.UID,0,ops=ops,pause_images=True)
        self.assertEqual(r['status'],'completed',r.get('error'))
        self.assertEqual(r['products'][0]['copy'],'pending_review')
        self.assertIn(('image',b.PIDS[0]),ops.log)
        self.assertNotIn(('copy',b.PIDS[0]),ops.log)
        self.assertEqual(ops.idx,2)

 def test_queue_live(self):
    for change in ('same','changed','image_fail'):
        with self.subTest(change=change),tempfile.TemporaryDirectory() as t:
            root=Path(t);ops=b.FakeOps(root);pid=b.PIDS[0]
            url='https://www.amazon.com/dp/B012345678'
            data=root/'data'
            b.write_json(data/'copy_review_queue'/(pid+'.json'),dict(product_id=pid,reason='submit_dispatched_unverified',copy_run_id=b.UID))
            report=b.co(pid,run_id=b.UID,amazon_url=url,write_started=True)
            fields=report['expected_fields']
            report.update(status='submit_dispatched_unverified',ui_completion_observed=False,written_fields=list(fields))
            b.write_json(data/'copy_history'/b.UID/'report.json',report)
            erp=Mock();erp.source.return_value=url;erp.inspect_all.return_value=dict(fields)
            ops.erp=Mock(return_value=erp)
            if change=='changed':erp.inspect_all.return_value['txtTitle']='different'
            if change=='image_fail':ops.image_change['status']='failed'
            r=b.run_batch(root,b.UID,1,ops=ops,pause_images=True)
            self.assertNotIn(('copy',pid),ops.log)
            if change=='image_fail':
                self.assertEqual(r['status'],'stopped')
                erp.inspect_all.assert_not_called()
            else:
                self.assertEqual(r['status'],'completed',r.get('error'))
                self.assertEqual(r['products'][0]['copy'],'preserved' if change=='same' else 'pending_review')
                self.assertEqual(erp.inspect_all.call_count,2)
