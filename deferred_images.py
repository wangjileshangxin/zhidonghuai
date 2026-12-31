"""Finish a previous download without operating ERP for the wrong product."""
from pathlib import Path
from core import write_json
from workflow_integrated import read
from image_stage import StageError, load_job, _validated_job, require
from product_steps import image_ref,image_request,image_step_ok
from return_handoff import automatic_paths

class PreviousDownloadBlocked(RuntimeError):
    def __init__(self,product,job,reason):
        self.product=product
        self.job=job
        super().__init__('旧商品 '+product+' 下载未通过回传检查：'+str(reason))

def same_preparation(a,b):
    # reused is a display flag. All other task fields must agree.
    if not isinstance(a,dict) or not isinstance(b,dict):return False
    return (a.get('stage')=='04A.2' and bool(a.get('job_folder'))
            and {k:v for k,v in a.items() if k!='reused'}=={k:v for k,v in b.items() if k!='reused'})

def validate(c):
    j=c['job']
    require(c.get('fixed_chat_id') and c.get('image_turn_token'), '缺少原固定对话或批号')
    g=read(j/'generation.json')
    require(g.get('fixed_chat_id')==g.get('conversation_id')==c['fixed_chat_id']
            and g.get('image_turn_token')==c['image_turn_token'] and g.get('current_turn_verified') is True,'暂存批号不一致')
    automatic_paths(c)
    return read(j/'visual_download.json')['run_id']

def restore(root):
    data=root/'data';p=data/'pending_image_switch.json'
    if not p.exists():return
    t=read(p)
    # Replay only an interrupted local pointer swap. Never replace a newer job.
    for k in ('task03e6_run','task04a_result'):
        f=data/(k+'.json')
        value=read(f) if f.exists() else None
        require(value in (t['before'][k],t['after'][k]),'任务切换期间记录变化，保留现场。')
    c=_validated_job(root,t['after']['task04a_result'],t['after']['task03e6_run'],read(data/'config.json'),active=True)
    validate(c)
    for k,v in t['after'].items():
        if k in ('task03e6_run','task04a_result'):write_json(data/(k+'.json'),v)
    require(load_job(root)['job']==c['job'],'待回传任务切换未完成')
    p.unlink()

def reports(data):
    active=data/'task04a_result.json'
    return {'task03e6_run':read(data/'task03e6_run.json'),
            'task04a_result':read(active) if active.exists() else None}

def prepare(ops,pid,progress,history,protect):
    root=Path(ops.root);data=root/'data'
    restore(root)
    slot=data/'deferred_images'
    dest=slot/(pid+'.json')
    active=data/'task04a_result.json'
    a=read(active) if active.exists() else None
    old=(a or {}).get('product_id')
    if old==pid:return
    if old and a.get('status')=='ready_for_ai':
        try:protect(root,pid)
        except RuntimeError as exc:
            if '未核实图片任务' not in str(exc):raise
            c=load_job(root);j=c['job']
            require(c['product_id']==old and not any((j/k).exists() for k in ('erp_return','erp_submit.json','review_results/.operation.lock')),'旧任务已进入回传，需先核实')
            path=slot/(old+'.json')
            snapshot=reports(data)
            if path.exists():
                prior=read(path)
                require(prior.get('task03e6_run')==snapshot['task03e6_run'] and
                        same_preparation(prior.get('task04a_result'),snapshot['task04a_result']),'存在另一份待回传记录')
            if not (j/'visual_download.json').exists():
                h=history(root,old,allow_current_sent=True)
                require(h and h.get('resume_sent_generation') and h['job_id']==j.name,'旧任务未确认发送，保留草稿')
                ref=image_ref(c,h['run_id'])
                for name in ('image_generate','image_download'):
                    require(load_job(root)['job']==j,'当前任务切换，停止下载')
                    progress(phase='image_recheck' if name=='image_generate' else name,
                             detail='先归档旧商品 '+old+'，不重发、不操作智赢')
                    r=ops.step(image_request(name,ref,resume=name=='image_generate'),progress)
                    require(image_step_ok(name,r),'旧批次未完成：'+str(r.get('error') or r.get('status')))
                    if name=='image_generate':
                        require(r.get('conversation_id')==r.get('fixed_chat_id')==c['fixed_chat_id'] and r.get('image_turn_token')==c['image_turn_token'] and r.get('current_turn_verified') is True,'旧批次图号未核实')
            try:
                validate(c)
            except StageError as exc:
                if str(exc)!='本批下载未全部完成或尚未绑定正式对话。':raise
                require(snapshot==reports(data) and not path.exists(),'旧图片任务变化或另有暂存记录，未切换')
                raise PreviousDownloadBlocked(old,j,exc) from exc
            require(snapshot==reports(data),'旧任务在下载期间变化')
            if not path.exists():write_json(path,snapshot)
            progress(phase='image_history',detail='旧商品 '+old+' 已归档，待该编号出现后回传')
            ops.verify_product(pid)
    if dest.exists():
        t=read(dest)
        require(t['task04a_result']['product_id']==pid,'待回传商品不一致')
        c=_validated_job(root,t['task04a_result'],t['task03e6_run'],read(data/'config.json'),active=True)
        if (c['job']/'erp_submit.json').exists():return
        validate(c)
        require(reports(data)['task04a_result']==a,'切换前任务发生变化')
        write_json(data/'pending_image_switch.json',dict(before=reports(data),after=t))
        restore(root)
        ops.verify_product(pid)

def result_observer(factory,ctx,original,allow,out,*, cross_browser=False):
    """Rebind only a dispatched result, never a draft or a send operation."""
    from image_stage import StageError,require
    try:return factory(ctx['root'],expected=original)
    except StageError as exc:
        if not allow or str(exc)!='原任务浏览器窗口或进程已变化，未激活其他环境。':raise
    from fixed_dialogs import role_id
    from task04_ads import role_selector
    from task04_browser import load_browser
    from image_dom import read_turn
    from generation_watch import address_state
    import ntpath
    root=ctx['root'];cid=ctx['fixed_chat_id'];token=ctx['image_turn_token'];n=ctx['count']
    require(cid==role_id(root,'image') and token,'固定修图对话不匹配，未切换。')
    cfg=load_browser(root);current=role_selector(root,cfg,'image')(cfg)
    if not cross_browser:
        require(ntpath.normcase(current['browser_exe'])==ntpath.normcase(original['browser_exe']),'浏览器路径变化，请打开原来的浏览器环境。')
    ob=factory(root,expected=current)
    msg='请在当前选定的浏览器中打开固定修图页 '+cid+'，显示本批完成 '+token+' 的 '+str(n)+' 张图片后继续，无需重发。'
    if address_state(ob.address())!=('chat',cid):
        from copy_native_v39 import Browser
        from fixed_dialogs import select_existing
        b=Browser(root,'豆包',role='image')
        require(b.target==current,msg)
        select_existing(b,'image',cid,restore=False)
    require(address_state(ob.address())==('chat',cid),msg)
    import time
    deadline=time.monotonic()+65
    attempts=out['rebind_checks']=[]
    for number in range(8):
        require(address_state(ob.address())==('chat',cid) and role_id(root,'image')==cid,msg)
        q=read_turn(root,cid,token,n)
        require(address_state(ob.address())==('chat',cid) and role_id(root,'image')==cid,msg)
        state=q.get('status')
        d=q.get('diagnostic') or {}
        attempts.append(dict(status=state,reader=q.get('reader','legacy'),position=d.get('position'),width=d.get('width'),height=d.get('height'),scheme=d.get('scheme'),complete=d.get('complete')))
        if state not in ('images_loading','unstable_images','marker_not_loaded','no_images') or number==7 or time.monotonic()+9>=deadline:break
        time.sleep(1)
    if state=='images_loading':
        raise StageError('插件返回 images_loading，图序 '+str(d.get('position') or '?')+'/'+str(n)+'，已复查 '+str(len(attempts))+' 次。保持原修图页，检查该图能否打开。未重发。')
    require(q.get('status')=='ok' and (q.get('cid'),q.get('token'),q.get('count'),q.get('index'))==(cid,token,n,-1),msg+' 插件返回 '+str(q.get('status')))
    require(address_state(ob.address())==('chat',cid),msg)
    out['result_browser_reverified']=True
    out['result_browser_changed'] = ntpath.normcase(current['browser_exe']) != ntpath.normcase(original['browser_exe'])
    return ob
