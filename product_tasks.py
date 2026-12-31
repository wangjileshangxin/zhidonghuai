"""Local indexes are hints. Only validated job files authorize recovery."""
from pathlib import Path
import re
from core import write_json
from workflow_integrated import read
from image_stage import require, _validated_job, load_job
from deferred_images import validate, restore, same_preparation

def index(root,pid):
    require(re.fullmatch('[0-9]{9}',str(pid)),'商品编号无效')
    parent=root/'data'/'product_tasks'
    p=parent/pid
    require(not parent.is_symlink() and not p.is_symlink(),'任务索引目录异常')
    return p

def remember(root,out):
    row=(out.get('products') or [{}])[-1]
    pid=row.get('product_id')
    if not pid or pid!=out.get('current_product_id') or not re.fullmatch('[0-9]{9}',str(pid)):return
    f=index(root,pid)/'state.json'
    entry={k:row.get(k) for k in ('product_id','image','copy','status','image_job_id','image_count','copy_run_id')}
    entry.update({k:out.get(k) for k in ('phase','updated_at','run_id')})
    try:old=read(f) if f.is_file() and not f.is_symlink() else {}
    except (ValueError,OSError):old={}
    for key in ('image','copy'):
        field='last_confirmed_'+key
        if entry[key] in ('completed','reused','preserved','saved'):
            entry[field]={k:entry[k] for k in (key,'updated_at','run_id')+ (('image_job_id','image_count') if key=='image' else ('copy_run_id',))}
        elif isinstance(old,dict) and old.get(field):entry[field]=old[field]
    if entry!=old:write_json(f,entry)

def remember_pair(root,a,o):
    pid=a['product_id'];jid=Path(a['job_folder']).name
    require(re.fullmatch(r'[0-9]{8}-[0-9]{6}-[a-f0-9]{8}-[a-f0-9]{12}',jid) and
            o['product_id']==pid and o['count']==a['count'] and Path(o['folder'])==Path(a['source_folder']),'图片归档与任务不匹配')
    write_json(index(root,pid)/(jid+'.json'),dict(task04a_result=a,task03e6_run=o))

def pointers(data):
    return {k:read(data/(k+'.json')) if (data/(k+'.json')).exists() else None for k in ('task04a_result','task03e6_run')}

def reconnect(ops,pid):
    from batch_workflow import protect_other_active_draft,_replaced_path,IMAGE_ATTEMPTS
    root=Path(ops.root);data=root/'data';idx=index(root,pid)
    ops.verify_product(pid)
    restore(root)
    before=pointers(data)
    a=before['task04a_result'] or {}
    if a.get('product_id')==pid and (before['task03e6_run'] or {}).get('product_id')==pid and before['task03e6_run'].get('folder')==a.get('source_folder'):
        return load_job(root)
    slots=list((data/'skipped_products'/pid).glob('task04a_*.json'))
    require(len(slots)<=1,'暂存任务不唯一')
    cfg=read(data/'config.json')
    base=Path(cfg['output']).expanduser();jobs=base/pid/'image_jobs'
    require(base.is_absolute() and not jobs.is_symlink() and not jobs.parent.is_symlink(),'商品目录异常')
    pending=[]
    for j in jobs.iterdir() if jobs.exists() else []:
        require(not j.is_symlink(),'图片目录异常')
        from batch_workflow import released_paste
        if j.is_dir() and released_paste(root,pid,j):continue
        if not j.is_dir() or _replaced_path(root,pid,j).exists():continue
        if (j/'manual_image_check.json').exists() or (j/'erp_submit.json').exists():continue
        if any((j/k).exists() for k in IMAGE_ATTEMPTS) or (j/'visual_download.json').exists():pending.append(j)
    require(len(pending)<=1,'本商品有多个未结束任务，未自动选择。')
    if not pending:return None
    j=pending[0]
    require(not (j/'review_results/.operation.lock').exists(),'图片任务仍有操作锁。')
    pairs=[]
    for p in (idx/(j.name+'.json'),data/'deferred_images'/(pid+'.json')):
        if p.is_file() and not p.is_symlink():pairs.append(read(p))
    if slots:
        slot=slots[0];why=read(slot.parent/'reason.json')
        require(not slot.is_symlink() and not slot.parent.is_symlink() and why.get('product_id')==pid and why.get('job_id')==j.name,'暂存记录不一致')
        if (slot.parent/'original_run.json').is_file():
            pairs.append(dict(task04a_result=read(slot),task03e6_run=read(slot.parent/'original_run.json')))
    if not pairs:
        for p in (data/'integrated_runs').glob('*/task04a_result.json'):
            if p.is_symlink() or p.parent.is_symlink():continue
            try:
                t=read(p)
                if t.get('product_id')!=pid or Path(t['job_folder'])!=j:continue
                f=p.with_name('task03e6_run.json')
                o=read(f) if f.is_file() else before['task03e6_run']
                if o and o.get('product_id')==pid and o.get('folder')==t.get('source_folder'):
                    pairs.append(dict(task04a_result=t,task03e6_run=o))
            except (OSError,ValueError,KeyError,AttributeError,TypeError):continue
    require(pairs,'未找到匹配的原图及任务备份，未重发。')
    pair=pairs[0];t=pair['task04a_result']
    require(Path(t['job_folder'])==j and t['product_id']==pid and all(same_preparation(t,x['task04a_result']) and x['task03e6_run']==pair['task03e6_run'] for x in pairs),'备份冲突，未切换。')
    if slots:require(same_preparation(read(slot),t),'暂存图片批次不同')
    c=_validated_job(root,t,pair['task03e6_run'],cfg,active=True)
    validate(c)
    if a:
        if a.get('product_id')==pid:require(same_preparation(a,t),'活动批次不一致')
        else:
            try:protect_other_active_draft(root,pid)
            except RuntimeError as exc:
                if '未核实图片任务' not in str(exc):raise
                old=load_job(root);validate(old)
                require(not (old['job']/'review_results/.operation.lock').exists(),'旧商品仍有操作锁')
                remember_pair(root,a,before['task03e6_run'])
    ops.verify_product(pid)
    require(before==pointers(data),'活动任务已变化')
    write_json(data/'pending_image_switch.json',dict(before=before,after=pair))
    restore(root)
    ops.verify_product(pid)
    return load_job(root)

def copy_after(root,uid,pid,jid,ops=None):
    """Single-product continuation. Never replace the navigation checkpoint."""
    from batch_workflow import NativeOps,confirmed_copy,confirmed_image,now
    from image_dom import check_batch_abort
    require(re.fullmatch('[a-f0-9]{32}',uid),'批次编号无效')
    index(root,pid)
    folder=root/'data'/'batch_history'/uid
    folder.mkdir(parents=True,exist_ok=False)
    ops=ops or NativeOps(root,folder)
    row=dict(product_id=pid,index=1,status='running',image='pending',copy='pending')
    out=dict(stage='batch_workflow',marketplace_publish_clicked=False,manual_detail=pid,run_id=uid,current_product_id=pid,products=[row],limit=1,target_count=1,completed_count=0,status='running',phase='image_history',started_at=now())
    def publish(**kw):
        out.update(kw,updated_at=now())
        if out.get('copy_run_id'):row['copy_run_id']=out['copy_run_id']
        write_json(folder/'report.json',out)
        remember(root,out)
    try:
        check_batch_abort()
        c=load_job(root);j=c['job'];n=c['count']
        require(c['product_id']==pid and j.name==jid,'当前图片任务已切换，未处理文案。')
        receipts=[read(j/k) for k in ('manual_image_check.json','erp_submit.json') if (j/k).is_file() and not (j/k).is_symlink()]
        require(len(receipts)==1 and confirmed_image(receipts[0],pid,jid,n),'未核实本商品图片数量。')
        ops.verify_product(pid)
        if receipts[0].get('status')=='operator_refined_only':
            require(ops.photo_total(pid,n)==n,'已确认的精修图数量发生变化。')
        else:ops.verify_photo_total(pid,n)
        check_batch_abort()
        row.update(image='reused',live_count_checked=True,image_job_id=jid,image_count=n,image_verification='count_only',image_server_save_verified=False)
        publish(phase='copy',detail='图片数量已核对，只继续本商品文案')
        result=ops.copy(pid,publish)
        require(confirmed_copy(result,pid),'本商品五项文案未确认。')
        row.update(copy='preserved' if result.get('reused_existing_copy') else 'reused' if result.get('reused_saved_copy') else 'completed',status='completed',copy_run_id=result.get('run_id') or result.get('prior_submit_run_id'))
        publish(status='completed',phase='complete',completed_count=1,finished_at=now(),detail='文案已处理，原批次断点已保留。')
    except Exception as exc:
        row.update(status='stopped')
        publish(status='stopped',error=str(exc),finished_at=now())
    return out


def confirm_refined_only(ctx,old,ops,ask):
    from image_stage import JobLock
    from erp_submit import latest,publish
    from draft_flow import identity
    from workflow_integrated import now
    from batch_workflow import confirmed_image
    j=ctx['job'];pid=ctx['product_id'];n=ctx['count']
    with JobLock(ctx):
        def check():
            require(load_job(ctx['root'])['job']==j and latest(ctx)==old and not (j/'manual_image_check.json').exists(),'任务变化，未确认。')
            identity(ctx,old)
            require(old.get('stage')=='erp_submit' and old.get('status') in ('submit_outcome_unverified','submit_dispatched_unverified','submission_count_accepted','submission_ui_completed')
                    and old.get('save_clicked') is True and old.get('submit_intent') is True and old.get('marketplace_publish_clicked') is False,'未找到同批提交点击记录。')
            for name,status,key in [('visual_download.json','download_file_observed','downloaded_count'),('erp_return/return.json','addition_count_observed','observed_added_count')]:
                r=read(j/name);identity(ctx,r)
                require(r.get('status')==status and r.get(key)==n and (key=='downloaded_count' or r.get('upload_dispatched') is True),'缺少同批完整下载和新增记录。')
            ops.verify_product(pid)
            require(ops.photo_total(pid,n)==n,'当前数量变化，未确认。')
        check()
        if not ask():return None
        check()
        backup=ctx['root']/'data'/'image_action_history'/pid/j.name/'before_refined_only.json'
        if not backup.exists():write_json(backup,old)
        require(read(backup)==old,'原提交记录备份不一致。')
        result=dict(old,status='operator_refined_only',phase='complete',count_only_policy='refined_only',
                    operator_confirmed=True,operator_removed_originals=True,observed_image_count=n,observed_added_count=n,
                    count_only_accepted=False,backend_receipt_verified=False,image_content_verified=False,
                    ui_completion_observed=False,error='',finished_at=now())
        result.pop('observed_saved_image_count',None)
        require(confirmed_image(result,pid,j.name,n),'确认记录校验失败。')
        return publish(ctx,result)
