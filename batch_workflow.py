"""Sequential, guarded image + copy workflow for the current filtered product list.

Reuses existing production scripts, never clicks marketplace publish, never
retries uncertain actions. A new batch requires an explicit user start.
"""
import argparse
from dataclasses import asdict,dataclass
from pathlib import Path
import os,re,sys,time,uuid
from core import read_config,write_json
from workflow_integrated import read,now
from product_steps import image_ref,image_request,image_step_ok,copy_request,run_request

ROOT=Path(__file__).resolve().parent
REPORT='batch_workflow_result.json'
VERSION='V1.12.60'
PHASES={'preflight':'检查固定对话和配置','start':'自动定位第一件商品','locate':'核对当前红框商品','image_history':'检查图片历史','image_archive':'原图归档及网页准备','image_send':'上传原图并发送修图要求','image_generate':'等待豆包图片生成','image_download':'逐张下载原图','image_return':'导入精修图片','image_submit':'核对图片保存结果','copy':'采集原文、生成文案和回填提交','verify':'复核本商品完成状态','next':'定位并点击下一商品','complete':'结束'}

PHASES.update(image_recheck='复核旧批次结果',image_confirm='核对本次发送结果',
              image_send='处理修图草稿',image_download='下载本批精修图')

def input_progress(r,n):
    phase=r.get('phase')
    if phase=='wait_composer_after_images':
        return '2/4 豆包缩略图 %s/%s，%s'%(r.get('preview_count','待核对'),n,
                '核对上传状态是否稳定' if r.get('preview_clear') else '核对附件数量及上传进度')
    return {
        'image_clipboard':'1/4 准备复制全部 %s 张原图'%n,
        'image_paste':'2/4 已复制 %s/%s 张，正在粘贴'%(r.get('clipboard_count','?'),n),
        'verify_prompt_snapshot':'3/4 缩略图 %s/%s，准备本批修图提示词'%(n,n),
        'prompt_paste':'3/4 缩略图 %s/%s，正在写入修图提示词'%(n,n),
        'wait_send_ready':'3/4 再次数图并读回修图提示词全文',
        'send':'4/4 %s/%s 张及提示词全文核对通过，正在发送'%(n,n),
        'await_generation':'4/4 已执行发送，核对本次回执',
        'send_not_ready':'发送前核对未通过，已保留草稿',
    }.get(phase,'核对固定修图对话及输入框')

class BatchStopped(RuntimeError):pass
class PreparationStopped(BatchStopped):pass

def require(ok,msg):
    if not ok:raise BatchStopped(msg)

def product_id(value):
    return isinstance(value,str) and re.fullmatch(r'[0-9]{9}',value) is not None

@dataclass(frozen=True)
class DetailOnly:
    product_id:str

def manual_release(root,expected,skip='',target='',*,retake=None):
    """Called with the batch lock. Archive the navigation pointer, never job files."""
    data=Path(root)/'data';latest=data/REPORT
    require(not skip or product_id(skip),'请核对要跳过的九位商品编号。')
    require(not target or product_id(target),'请核对打开的九位商品编号。')
    require(not target or skip!=target,'不能处理刚刚跳过的商品。')
    if retake is not None:
        require(not skip and product_id(target) and retake==manual_candidate(root,target),
                '要重取的商品或批号已改变，未授权重发。')
    require((read(latest) if latest.exists() else None)==expected,'批次已变化，请重新打开跳过窗口。')
    archive=data/'navigation_backups'/uuid.uuid4().hex
    archive.mkdir(parents=True)
    if latest.exists():
        (archive/REPORT).write_bytes(latest.read_bytes())
        require(read(archive/REPORT)==expected,'备份核对失败，未解除保护。')
    event=dict(stage='manual_release',status='released',product_id=skip,selected=target,
               at=now(),backup=archive.name,reason=(expected or {}).get('error') or '人工跳过')
    if retake is not None:event.update(retake=retake,reason='已人工确认旧批无有效结果，单件重新取图')
    write_json(archive/'action.json',event)
    if skip:write_json(data/'manual_holds'/(skip+'.json'),event)
    write_json(latest,event)
    return archive

def confirmed_image(r,pid,job=None,count=None):
    n=r.get('count')
    if r.get('status')=='operator_refined_only':
        return (r.get('stage')=='erp_submit' and product_id(pid) and r.get('product_id')==pid
                and bool(r.get('job_id')) and job in (None,r['job_id']) and type(n) is int and 1<=n<=20
                and count in (None,n) and r.get('observed_image_count')==n and r.get('observed_added_count')==n
                and r.get('operator_confirmed') is True and r.get('operator_removed_originals') is True
                and r.get('submit_intent') is True and r.get('save_clicked') is True
                and r.get('marketplace_publish_clicked') is False and r.get('backend_receipt_verified') is False
                and r.get('image_content_verified') is False and r.get('count_only_policy')=='refined_only')
    if r.get('stage')=='manual_image_check':
        return (r.get('status')=='manual_count_checked' and r.get('product_id')==pid
                and product_id(pid) and bool(r.get('job_id')) and (job is None or job==r['job_id'])
                and type(n) is int and 1<=n<=20 and (count is None or n==count)
                and r.get('operator_confirmed') is True and r.get('observed_image_count')==2*n
                and r.get('samples')==2 and r.get('save_clicked') is False
                and r.get('backend_receipt_verified') is False and r.get('image_content_verified') is False)
    return (r.get('stage')=='erp_submit' and r.get('product_id')==pid and bool(r.get('job_id'))
            and (job is None or r.get('job_id')==job) and type(n) is int and 1<=n<=20
            and (count is None or n==count) and r.get('submit_intent') is True and r.get('save_clicked') is True
            and ((r.get('status')=='submission_ui_completed' and r.get('ui_completion_observed') is True
                  and r.get('observed_saved_image_count')==2*n)
                 or (r.get('status')=='submission_count_accepted' and r.get('count_only_policy')=='twice_original_count'
                     and r.get('count_only_accepted') is True and r.get('original_image_count')==n
                     and r.get('observed_image_count')==2*n and r.get('image_content_verified') is False
                     and r.get('backend_receipt_verified') is False))
            and r.get('originals_deleted') is False and r.get('marketplace_publish_clicked') is False)

def confirmed_copy(r,pid):
    if r.get('status')=='preserved_existing_fields':
        fields=r.get('existing_fields')
        return (r.get('product_id')==pid and r.get('stage')=='amazon_copy'
                and not r.get('source_only') and not r.get('test_only')
                and r.get('user_policy_preserve_filled') is True and r.get('live_readbacks')==2
                and r.get('write_started') is False and r.get('submit_intent') is False
                and r.get('marketplace_publish') is False and isinstance(fields,dict)
                and set(fields)=={'txtTitle','txtBrief','txtKeys','txtBullet','txtIntro'}
                and all(isinstance(v,str) and v.strip() for v in fields.values()))
    return (r.get('product_id')==pid and r.get('stage')=='amazon_copy' and not r.get('source_only') and not r.get('test_only')
            and r.get('status')=='submission_ui_completed' and r.get('fields_verified') is True
            and r.get('ui_completion_observed') is True and r.get('submit_intent') is True
            and r.get('submit_clicked') is True and r.get('marketplace_publish') is False
            and set(r.get('expected_fields') or {})=={'txtTitle','txtBrief','txtKeys','txtBullet','txtIntro'}
            and all(isinstance(v,str) and v.strip() for v in r['expected_fields'].values()))

# Old attempts remain protected. Only an operator-confirmed replacement of an
# unconfirmed, never-downloaded job can supersede its exact frozen records.
IMAGE_ATTEMPTS=('auto_draft.json','batch_paste_attempt.json','generation.json','visual_download.json',
                'erp_return','erp_submit.json','review_results/.operation.lock')

def _missing_download_marker(report):
    checks = report.get('rebind_checks') or []
    return (report.get('stage') == 'visual_download'
            and report.get('status') == 'stopped_before_click'
            and report.get('click_intent') is False
            and report.get('downloaded_count') == 0
            and report.get('erp_modified') is False
            and not report.get('gallery_items')
            and bool(checks) and checks[-1].get('status') == 'marker_not_loaded')


def missing_reply_images(g):
    checks=g.get('checks') or []
    return (g.get('status')=='generation_unconfirmed' and g.get('previous_result_only') is True
            and g.get('phase')=='previous_unconfirmed' and g.get('current_turn_verified') is False
            and not g.get('observations') and not g.get('busy_seen')
            and g.get('downloaded_count')==0 and g.get('erp_modified') is False
            and bool(checks) and all(empty_reply_check(x) for x in checks))

def empty_reply_check(x):
    return x.get('status')=='no_images' or (
        x.get('status')=='reply_boundary' and x.get('boundary')=='reply_boundary_no_images')

def already_retried_empty(root,pid,jid):
    return any(r.get('new_job')==jid and r.get('empty_retry') is True
               for r in (read(p) for p in (root/'data'/'replaced_image_jobs'/pid).glob('*.json')))

def manual_unconfirmed(g):
    checks=g.get('checks') or []
    return (g.get('previous_result_only') is True and g.get('pending_send_review') is True
            and g.get('phase') in ('await_fixed_result','previous_unconfirmed') and g.get('status')=='generation_unconfirmed'
            and g.get('current_turn_verified') is False and not g.get('observations')
            and not g.get('busy_seen') and len(checks)>=2
            and ((g['phase']=='await_fixed_result' and all(c.get('status') in ('timeout','marker_not_loaded') for c in checks))
                 or (g['phase']=='previous_unconfirmed' and all(c.get('status')=='images_loading' for c in checks))))

def _review_timeout(g):
    return (g.get('previous_result_only') is True and g.get('phase')=='previous_timeout'
            and g.get('status')=='generation_unconfirmed' and not g.get('observations')
            and [x.get('status') for x in g.get('checks',[])]==['timeout','timeout'])

def _retake_record(j,pid):
    """A prior job remains protected if any of its records subsequently change."""
    import hashlib
    require(j.is_dir() and not j.is_symlink() and not any((j/k).exists() for k in IMAGE_ATTEMPTS[4:])
            and not any(j.glob('scheme_b_result*')) and not any((j/'review_results').glob('*')),
            '旧批已有下载、回传、占用或其他结果，不允许重取。')
    g=read(j/'generation.json')
    keys=('product_id','job_id','count','run_id','fixed_chat_id','image_turn_token')
    identity={k:g[k] for k in keys}
    require(g.get('stage')=='generation_watch' and g.get('finished_at')
            and g.get('product_id')==pid and g.get('job_id')==j.name
            and g.get('downloaded_count')==0 and g.get('erp_modified') is False
            and g.get('conversation_id')==g.get('fixed_chat_id') and g.get('platform')=='豆包',
            '旧生成记录不匹配。')
    download = j/'visual_download.json'
    names = IMAGE_ATTEMPTS[:3]
    if download.exists():
        d = read(download)
        require(g.get('status')=='completion_observed' and g.get('current_turn_verified') is True
                and _missing_download_marker(d)
                and all(d.get(k)==identity[k] for k in ('product_id','job_id','count','run_id'))
                and all(d.get(k)==identity[k] for k in ('fixed_chat_id','image_turn_token')),
                '下载已有结果、记录不匹配或原批号未核实，未重取。')
        names = IMAGE_ATTEMPTS[:4]
    else:
        require(g.get('status')=='generation_unconfirmed' and not g.get('current_turn_verified')
                and (g.get('previous_result_only') or g.get('resume_generation'))
                and (manual_unconfirmed(g) or missing_reply_images(g) or _review_timeout(g) or any(x.get('status')=='marker_not_loaded' for x in (g.get('checks') or g.get('rebind_checks') or []))),
                '仅支持已复核但找不到原批号的旧任务。')
    for name in IMAGE_ATTEMPTS[:2]:
        r=read(j/name)
        require(all(r.get(k)==v for k,v in identity.items()) and r.get('send_intent') is True
                and r.get('send_dispatched') is True and r.get('status')=='send_dispatched_unverified'
                and not any(r.get(k) for k in ('return_authorized','erp_modified','manual_submission_confirmed')),
                '旧发送记录有冲突，禁止重取。')
    if manual_unconfirmed(g) and not download.exists():identity['manual_restart']=True
    return dict(**identity,hashes={k:hashlib.sha256((j/k).read_bytes()).hexdigest() for k in names})

def retake_candidate(root,pid):
    from image_stage import load_job
    require(product_id(pid) and pid not in completed_product_index(root),'已完成或商品编号错误，不重取。')
    data=Path(root)/'data'
    require(not (data/'pending_image_switch.json').exists() and not (data/'deferred_images'/(pid+'.json')).exists(),
            '存在待处理的回传任务，未重取。')
    if _held(root,pid):
        _,a,*_=_retry_candidate(root,pid)
        j=Path(a['job_folder'])
    else:
        ctx=load_job(root)
        require(ctx['product_id']==pid,'当前任务与所选商品不一致。')
        j=ctx['job']
    return _retake_record(j,pid)

def submitted_key(job,pid):
    import hashlib
    report=job/'erp_submit.json'
    r=read(report)
    require(confirmed_image(r,pid,job.name) and not (job/'review_results'/'.operation.lock').exists(),'历史提交记录或操作锁异常。')
    return dict(repair_completed=True,product_id=pid,job_id=job.name,count=r['count'],image_turn_token='历史提交',digest=hashlib.sha256(report.read_bytes()).hexdigest())

def manual_candidate(root,pid):
    require(product_id(pid),'编号错误')
    if not _held(root,pid):
        r=image_history(root,pid,allow_current_unsent=True,allow_current_sent=True)
        if r and confirmed_image(r,pid):
            j=Path(read_config(Path(root)/'data'/'config.json')['output']).expanduser()/pid/'image_jobs'/r['job_id']
            return submitted_key(j,pid)
    return retake_candidate(root,pid)

def _replaced_path(root,pid,j):
    return Path(root)/'data'/'replaced_image_jobs'/pid/(j.name+'.json')

def _same_originals_resume(root,jobs,pid,uncertain,done):
    """Only narrow competing attempts. Never return a new-job decision."""
    data=Path(root)/'data'
    ids=sorted(uncertain+[r['job_id'] for r in done])
    newest=ids[-1]
    require(all(re.fullmatch(r'\d{8}-\d{6}-[a-f0-9]{8}-[a-f0-9]{12}',s) for s in ids)
            and ids[-2][:15]<newest[:15],'无法确认图片任务先后顺序')
    require(not done or done[0]['job_id']==newest,'较早批次已经提交，需核对')
    tokens=set()
    def fingerprint(a,s):
        require(a.get('product_id')==pid and a.get('stage')=='04A.2' and a.get('status')=='ready_for_ai'
                and Path(a['job_folder']).resolve()==(jobs/s).resolve() and a['platform']=='豆包'
                and re.fullmatch('[0-9]+',a['fixed_chat_id']) and re.fullmatch('[0-9a-f]{20}',a['image_turn_token']),
                '任务目录、商品或图号异常 '+s)
        hashes=[f['sha256'] for f in a['files']]
        require(type(a['count']) is int and 1<=len(hashes)==a['count']<=20 and len(set(hashes))==len(hashes)
                and all(re.fullmatch('[0-9a-f]{64}',v) for v in hashes),'原图记录不完整 '+s)
        return a['fixed_chat_id'],tuple(sorted(hashes))
    for s in reversed(ids):
        j=jobs/s
        a=read(data/'image_baselines'/s/'task04a_result.json')
        key=fingerprint(a,s)
        token=a['image_turn_token']
        require(token not in tokens and not (j/'review_results'/'.operation.lock').exists(),'图号重复或任务仍在运行')
        tokens.add(token)
        if s==newest:
            expected=key
            if done:
                require(done[0]['count']==a['count'],'提交数量不符')
                continue
            active=read(data/'task04a_result.json')
            require(fingerprint(active,s)==key and active['image_turn_token']==token and active['files']==a['files'],'当前任务不是最新批次')
        else:
            require(key==expected,'两批原图或固定对话不同')
            require(not any((j/k).exists() for k in IMAGE_ATTEMPTS[3:]),'早期任务已有下载或回传记录 '+s)
        g=read(j/'generation.json')
        require(g.get('stage')=='generation_watch' and g.get('product_id')==pid and g.get('job_id')==s
                and g.get('platform')==a['platform'] and g.get('count')==a['count']
                and g.get('image_turn_token')==token and g.get('fixed_chat_id')==g.get('conversation_id')==key[0]
                and g.get('finished_at') and g.get('downloaded_count')==0 and g.get('erp_modified') is False
                and re.fullmatch('[a-f0-9]{32}',g['run_id']),'生成记录不符 '+s)
        if s!=newest:
            require(g.get('status')=='generation_unconfirmed' and not g.get('current_turn_verified'),'早期图片可能已完成 '+s)
        else:
            for k in IMAGE_ATTEMPTS[:2]:
                r=read(j/k)
                require(all(r.get(f)==g[f] for f in ('job_id','product_id','run_id','fixed_chat_id','image_turn_token','count','platform'))
                        and r.get('send_dispatched') is True and r.get('status')=='send_dispatched_unverified','最新发送记录不一致')
    return [] if done else [newest]


def _gallery_retry(g,d):
    from generation_watch import automatic_completion
    return (automatic_completion(g) and g.get('current_turn_verified') is True
        and d.get('stage')=='visual_download' and d.get('status')=='stopped_before_click'
        and ((d.get('phase')=='gallery_scan' and d.get('mode')=='horizontal_gallery')
             or (d.get('conversation_binding')=='generation_record' and not d.get('download_file')
                 and d.get('phase') in ('background_read','foreground_fallback','locate_image',
                                         'hover_image','hover_download','reveal_latest_result','extension_hover_download')))
        and d.get('manual_test') is False and d.get('current_turn_verified') is True
        and d.get('click_intent') is False and d.get('erp_modified') is False
        and ((d.get('downloaded_count')==0 and d.get('gallery_items')==[])
             or (d.get('mode')=='extension_images' and type(d.get('downloaded_count')) is int
                 and 0<d['downloaded_count']<g['count'] and isinstance(d.get('gallery_items'),list)
                 and len(d['gallery_items'])==d['downloaded_count']
                 and all(x.get('source_file')=='extension' and x.get('click_intent') is False for x in d['gallery_items'])))
        and d.get('gallery_navigation',[])==[] and bool(d.get('finished_at'))
        and all(g.get(k) and g[k]==d.get(k) for k in ('job_id','product_id','platform','count','run_id','fixed_chat_id','conversation_id','image_turn_token')))


def paste_key(j,pid):
    import hashlib,json
    if not re.fullmatch(r'\d{8}-\d{6}-[0-9a-f]{8}-[0-9a-f]{12}',j.name) or j.is_symlink():return
    if any((j/k).exists() or (j/k).is_symlink() for k in IMAGE_ATTEMPTS[2:]+('manual_image_check.json','empty_paste_backup.json','.operation.lock')):return
    paths=[j/k for k in ('job.json',*IMAGE_ATTEMPTS[:2])]
    if not all(p.is_file() and not p.is_symlink() for p in paths):return
    blobs=[p.read_bytes() for p in paths]
    meta,a,b=[json.loads(x.decode('utf-8-sig')) for x in blobs]
    n=a.get('count')
    if type(n)!=int or not 1<=n<=20:return
    if meta.get('status')!='ready_for_ai' or meta.get('remote_submitted') is not False:return
    for r in (meta,a,b):
        if (r.get('product_id'),r.get('job_id'),r.get('count'))!=(pid,j.name,n):return
    for r in (a,b):
        if r.get('status')!='auto_draft_outcome_unverified' or r.get('phase')!='wait_composer_after_images':return
        if r.get('clipboard_source')!='zhiying_original_ole' or r.get('paste_dispatched') is not True or r.get('preview_count')!=0:return
        if not all(r.get(k) and r[k]==a[k] for k in ('run_id','finished_at','fixed_chat_id','image_turn_token')):return
        if any(r.get(k) is not False for k in ('attachment_count_verified','prompt_copied','prompt_verified','erp_modified','remote_submitted','generation_submitted','generation_submitted_by_program','return_authorized')):return
        if any(r.get(k) for k in ('send_intent','send_dispatched','prompt_paste_intent','prompt_paste_dispatched','manual_submission_confirmed')):return
        obs=r.get('attachment_observations') or []
        if len(obs)<3 or any(o.get('expected_attachment_count')!=n or o.get('visible_thumbnail_count')!=0 or o.get('attachment_count_verified') or o.get('loading_thumbnail_count') or o.get('unknown_thumbnail_count') for o in obs):return
    return dict(product_id=pid,job_id=j.name,count=n,digests=[hashlib.sha256(x).hexdigest() for x in blobs])

def paste_receipt(root,pid,j):
    return Path(root)/'data'/'abandoned_pastes'/pid/(j.name+'.json')

def released_paste(root,pid,j):
    p=paste_receipt(root,pid,j)
    if not p.exists() and not p.is_symlink():return False
    key=paste_key(j,pid)
    require(key and not p.is_symlink() and read(p)==dict(operator_confirmed=True,key=key),'旧粘贴任务记录已变化，禁止重新发送。')
    return True

def stale_paste(root,pid):
    data=Path(root)/'data'
    if not product_id(pid) or _held(root,pid) or not (data/REPORT).is_file():return
    prev=read(data/REPORT)
    if prev.get('status')!='stopped' or prev.get('current_product_id')!=pid or prev.get('phase')!='image_history':return
    if (data/'deferred_images'/(pid+'.json')).exists():return
    base=Path(read_config(data/'config.json')['output']).expanduser()
    jobs=base/pid/'image_jobs'
    if not base.is_absolute() or not jobs.is_dir() or jobs.is_symlink() or jobs.parent.is_symlink():return
    candidates=[j for j in jobs.iterdir() if j.is_dir() and any((j/k).exists() for k in IMAGE_ATTEMPTS+('manual_image_check.json',)) and not released_paste(root,pid,j)]
    if len(candidates)!=1:return
    j=candidates[0]
    if _replaced_path(root,pid,j).exists():return
    key=paste_key(j,pid)
    if key:return j,key

def release_paste(ops,pid,candidate):
    j,key=candidate
    ops.verify_product(pid)
    ops.verify_photo_total(pid,key['count'],original_only=True)
    ops.verify_product(pid)
    require(stale_paste(ops.root,pid)==candidate,'旧任务已改变，未重新取图。')
    write_json(paste_receipt(ops.root,pid,j),dict(operator_confirmed=True,key=key))

def image_history(root,pid,*,allow_current_unsent=False,allow_current_sent=False):
    require(product_id(pid),'商品编号格式异常。')
    base=Path(read_config(Path(root)/'data'/'config.json')['output']).expanduser()
    require(base.is_absolute(),'原图归档目录不是绝对路径。')
    require(not base.exists() or base.is_dir(),'原图归档路径无效。')
    jobs=base/pid/'image_jobs'
    if not jobs.exists():return None
    require(jobs.is_dir() and not jobs.is_symlink(),'图片任务目录异常。')
    done=[];uncertain=[]
    for job in sorted(jobs.iterdir()):
        if not job.is_dir():continue
        require(not job.is_symlink(),'检测到图片任务目录链接，停止。')
        if released_paste(root,pid,job):continue
        replacement=_replaced_path(root,pid,job)
        if replacement.is_file():
            action=read(replacement)
            other=action.get('new_job','')
            require((action.get('operator_confirmed') is True or action.get('empty_retry') is True) and action.get('old')==(submitted_key(job,pid) if action.get('repair_completed') else _retake_record(job,pid))
                    and re.fullmatch(r'\d{8}-\d{6}-[0-9a-f]{8}-[0-9a-f]{12}',other) and other!=job.name
                    and not (jobs/other).is_symlink() and (jobs/other/'job.json').is_file()
                    and read(jobs/other/'job.json').get('product_id')==pid,
                    '已重取的旧记录发生变化，未重新发送。')
            continue
        receipt=job/'manual_image_check.json'
        if receipt.exists():
            require(not receipt.is_symlink() and not (job/'erp_submit.json').exists(),'人工核对和提交记录冲突。')
            r=read(receipt)
            require(confirmed_image(r,pid,job.name),'人工核对记录与商品不符。')
            done.append(r);continue
        p=job/'erp_submit.json'
        if p.exists():
            r=read(p)
            if confirmed_image(r,pid,job.name):done.append(r);continue
        if any((job/name).exists() for name in IMAGE_ATTEMPTS):uncertain.append(job.name)
    if uncertain and len(done)<=1 and len(uncertain)+len(done)>1:
        try:
            uncertain=_same_originals_resume(root,jobs,pid,uncertain,done)
        except Exception as exc:
            raise BatchStopped('商品 '+pid+' 的历史图片任务无法合并核对，未重发。'+str(exc)) from exc
        allow_current_unsent=False
    if allow_current_unsent and len(uncertain)==1 and not done:
        # Resume ONLY the exact active archived job which positively recorded
        # no send intent and no actual click. Never create a replacement job.
        from image_stage import load_job
        from auto_draft import load_state,can_resume_send,identity
        from batch_paste import marker
        try:
            c=load_job(root)
            job=jobs/uncertain[0]
            require(c['product_id']==pid and c['job']==job.resolve() and c.get('fixed_chat_id') and c.get('image_turn_token'),'不是当前固定修图草稿')
            require(not any((job/name).exists() for name in IMAGE_ATTEMPTS[2:]),'已进入后续图片操作')
            a=load_state(c);m=read(marker(c));identity(c,m)
            from auto_draft import retry_empty,existing_ticket
            if existing_ticket(c,a) or retry_empty(c,a):
                return {'resume_empty_paste':True,'job_id':job.name,'product_id':pid,'count':c['count']}
            require(can_resume_send(a) and can_resume_send(m) and a.get('run_id')==m.get('run_id'),'未确认原草稿从未点击发送')
            require(all(r.get('fixed_chat_id')==c['fixed_chat_id'] and r.get('image_turn_token')==c['image_turn_token'] for r in (a,m)),'本批图号不符')
            return {'resume_unsent_draft':True,'job_id':job.name,'product_id':pid,'count':c['count']}
        except Exception:
            # Preserve existing conservative stop on any uncertain history.
            pass
    if allow_current_sent and len(uncertain)==1 and not done:
        # Only the exact, active, positively dispatched fixed-dialog job may
        # resume read-only generation. No new send or post-download replay.
        from image_stage import load_job
        from auto_draft import load_state,identity
        from batch_paste import marker
        try:
            c=load_job(root);job=jobs/uncertain[0]
            require(c['product_id']==pid and c['job']==job.resolve() and c.get('fixed_chat_id') and c.get('image_turn_token'),'不是当前固定修图批次')
            require(not any((job/name).exists() for name in IMAGE_ATTEMPTS[4:]),'已经进入下载或回传阶段')
            a=load_state(c);m=read(marker(c));identity(c,m)
            uid=a.get('run_id')
            require(isinstance(uid,str) and re.fullmatch(r'[0-9a-f]{32}',uid),'原发送运行号异常')
            for r in (a,m):
                require(r.get('run_id')==uid and r.get('status')=='send_dispatched_unverified' and r.get('phase')=='await_generation' and all(r.get(k) is True for k in ('send_dispatched','prompt_paste_dispatched')) and (r.get('send_intent') is True or (r.get('send_origin')=='external_result_verified' and r.get('program_clicked_send') is False and len(r.get('external_turn_checks',[]))==2)) and not any(r.get(k) for k in ('return_authorized','manual_submission_confirmed','erp_modified')),'没有明确且一致的旧发送记录')
                require(r.get('fixed_chat_id')==c['fixed_chat_id'] and r.get('image_turn_token')==c['image_turn_token'],'旧发送批号不符')
            if not (job/'generation.json').exists() and a==m and not (job/'visual_download.json').exists():
                # Interrupted after the durable send record. --resume checks the
                # exact existing result in the background and never sends.
                require(not any(job.glob('scheme_b_result*')),'旧批次有未核实的下载文件')
                return {'resume_sent_generation':True,'job_id':job.name,'product_id':pid,'count':c['count'],'run_id':uid}
            g=read(job/'generation.json')
            require((g.get('job_id'),g.get('product_id'),g.get('count'),g.get('platform'),g.get('run_id'))==(job.name,pid,c['count'],c['platform'],uid),'旧生成报告身份不符')
            # If interrupted between verified completion and the first
            # download, re-observe the original chat only. No download file,
            # return directory, lock or submit record is allowed above.
            from generation_watch import can_reobserve_completed
            retry=(job/'visual_download.json').exists()
            if retry:
                from image_dom import checked_prefix
                prior=read(job/'visual_download.json')
                require(_gallery_retry(g,prior),'旧下载不可重试')
                checked_prefix(c,prior)
            require(g.get('stage')=='generation_watch' and (retry or g.get('status')=='generation_unconfirmed' or can_reobserve_completed(c,g)) and g.get('finished_at') and g.get('downloaded_count')==0 and g.get('erp_modified') is False,'旧生成状态无法安全恢复')
            require(g.get('fixed_chat_id')==g.get('conversation_id')==c['fixed_chat_id'] and g.get('image_turn_token')==c['image_turn_token'],'旧生成对话或批号不符')
            if retry:return {'resume_gallery':True,'job_id':job.name,'product_id':pid,'count':c['count'],'run_id':uid}
            return {'resume_sent_generation':True,'job_id':job.name,'product_id':pid,'count':c['count'],'run_id':uid}
        except Exception:
            pass
    if allow_current_sent and len(uncertain)==1 and not done:
        # Continue ONLY a fully verified download and a handoff that stopped
        # before *any* file-dialog or upload click. Never redo send/download.
        from image_stage import load_job
        from return_handoff import automatic_paths
        from erp_return import current,checked_paths
        try:
            c=load_job(root);job=jobs/uncertain[0]
            require(c['product_id']==pid and c['job']==job.resolve(),'不是当前商品的原任务')
            require(not (job/'erp_submit.json').exists() and not (job/'review_results'/'.operation.lock').exists(),'已有提交记录或任务正在运行')
            d=read(job/'visual_download.json');paths=automatic_paths(c,d)
            from erp_return import record
            if not record(c).exists() and not (job/'erp_return').exists():
                from deferred_images import validate
                uid=validate(c)
                return {'resume_downloaded_return':True,'job_id':job.name,'product_id':pid,'count':c['count'],'run_id':uid}
            r=current(c);checked_paths(c,r)
            require(r.get('status')=='stopped_before_dispatch' and r.get('upload_dispatched') is False
                    and r.get('erp_modified') is False and not any(r.get(k) for k in ('add_slot_click_intent','add_slot_clicked','dialog_hwnd','filename_verified','save_clicked')),
                    '原导入状态含点击意图，不能自动重试')
            require(len(paths)==c['count'] and r.get('job_id')==job.name,'已下载图片或回传任务不符')
            return {'resume_downloaded_return':True,'job_id':job.name,'product_id':pid,'count':c['count'],'run_id':d['run_id']}
        except Exception:
            pass
    if allow_current_sent and len(uncertain)==1 and not done:
        from image_stage import load_job
        from erp_submit import latest
        try:
            c=load_job(root);job=jobs/uncertain[0]
            require(c['product_id']==pid and c['job']==job.resolve(),'不是当前商品的原任务')
            require(not (job/'review_results'/'.operation.lock').exists(),'旧任务可能仍在运行')
            r=latest(c)
            require(r and r.get('status') in ('submit_dispatched_unverified','submit_outcome_unverified')
                    and r.get('submit_intent') is True and r.get('save_clicked') is True
                    and r.get('ui_completion_observed') is False,
                    '没有可只读核验的提交记录')
            return {'resume_saved_verification':True,'job_id':job.name,'product_id':pid,'count':c['count']}
        except Exception:
            pass
    require(not uncertain,'本商品已有未完成或未核实的旧图片任务。请点主界面的“恢复图片任务”，勿重复修图。任务：'+', '.join(uncertain[:3]))
    require(len(done)<=1,'本商品有多个已提交图片批次，无法确认应使用哪一批，请人工核对。')
    return done[0] if done else None


def protect_other_active_draft(root,pid):
    """Before replacing the active task pointer, protect other-product
    drafts that may still occupy the one fixed image conversation.
    Never clear the browser or any historical record here.
    """
    root=Path(root);data=root/'data';p=data/'task04a_result.json'
    if not p.exists():return
    r=read(p);old=r.get('product_id')
    if r.get('stage')!='04A.2' or r.get('status')!='ready_for_ai' or old==pid:return
    require(product_id(old),'旧图片任务的商品编号异常，未新建任务。')
    base=Path(read_config(data/'config.json')['output']).expanduser().resolve()
    job=Path(r.get('job_folder') or '').resolve()
    require(job.parent==base/old/'image_jobs','旧图片任务路径异常，未覆盖任务。')
    receipt=job/'manual_image_check.json'
    if receipt.is_file() and not receipt.is_symlink() and not (job/'erp_submit.json').exists() and confirmed_image(read(receipt),old,job.name,r.get('count')):return
    if (job/'erp_submit.json').exists() and confirmed_image(read(job/'erp_submit.json'),old,job.name):return
    # If archive setup was aborted before any attempted draft, no browser
    # action is owed. A persisted attempt or a matching global send report
    # is enough to require resolving the old task before a new upload.
    attempted=any((job/name).exists() for name in IMAGE_ATTEMPTS)
    latest=data/'auto_draft_result.json'
    if latest.exists():
        a=read(latest)
        attempted=attempted or (a.get('job_id')==job.name and a.get('product_id')==old)
    require(not attempted,'固定修图页有其他商品 '+old+' 的未核实图片任务。请在智赢按产品编号筛选 '+old+'，数量1，使用全流程继续原任务；不清空草稿、不覆盖记录。当前商品 '+pid+' 尚未上传。')

def _fixed_image(data):
    p=data/'fixed_doubao_dialogs.json'
    if not p.is_file():return None
    cfg=read(p)
    m=re.fullmatch(r'https://www\.doubao\.com/chat/(\d+)/?',cfg.get('image',''))
    if cfg.get('enabled') is True and m and cfg.get('copy','').rstrip('/')!=cfg['image'].rstrip('/'):
        return m[1]

def _isolate(root,failed=None):
    """Detach a generation-only task. No modification of job or ERP records."""
    data=Path(root)/'data';cid=_fixed_image(data)
    if not cid:return None
    cache=data/'fixed_doubao_tabs.json'
    if cache.is_file():
        tabs=read(cache)
        if isinstance(tabs.get('image'),dict) and tabs['image'].get('cid')!=cid:
            tabs.pop('image')
            write_json(cache,tabs)
    p=data/'task04a_result.json'
    if not p.exists() or (data/'pending_image_switch.json').exists():return None
    a=read(p);pid=a.get('product_id')
    if not product_id(pid) or a.get('status')!='ready_for_ai' or a.get('stage')!='04A.2':return None
    if failed and failed!=pid:return None
    if not failed and a.get('fixed_chat_id')==cid:return None
    if (data/'deferred_images'/(pid+'.json')).exists():return None
    j=Path(a['job_folder']);base=Path(read_config(data/'config.json')['output']).expanduser()
    if not j.is_absolute() or not j.is_dir() or j.is_symlink() or j.resolve().parent!=base.resolve()/pid/'image_jobs':return None
    if any((j/k).exists() for k in IMAGE_ATTEMPTS[3:]):return None
    def matches(r):
        return (r.get('job_id')==j.name and r.get('product_id')==pid and r.get('count')==a['count']
                and r.get('fixed_chat_id')==a.get('fixed_chat_id') and r.get('image_turn_token')==a.get('image_turn_token')
                and r.get('erp_modified') is False)
    gp=j/'generation.json'
    if not gp.is_file():return None
    g=read(gp)
    if not (matches(g) and g.get('status')=='generation_unconfirmed' and g.get('stage')=='generation_watch'
            and g.get('finished_at') and g.get('downloaded_count')==0 and not g.get('current_turn_verified')):return None
    if failed and any(k in str(g.get('error')) for k in ('失焦','插件','扩展','遮挡','浏览器','地址','对话编号改变','标签','窗口')):return None
    dest=data/'skipped_products'/pid
    dest.mkdir(parents=True,exist_ok=True)
    duplicate=_held(root,pid)
    if duplicate:
        from deferred_images import same_preparation
        entries=list(dest.glob('task04a_*.json'))
        if dest.is_symlink() or len(entries)!=1 or entries[0].is_symlink() or not (dest/'reason.json').is_file():return
        prior=read(entries[0]);why=read(dest/'reason.json')
        if (not same_preparation(a,prior) or why.get('job_id')!=j.name or why.get('product_id')!=pid
            or why.get('reason')!=('generation_failed' if failed else 'dialog_changed')
            or why.get('error')!=g.get('error')):return
        require(read(entries[0])==prior and read(dest/'reason.json')==why,'原隔离记录已变化。')
    else:write_json(dest/'reason.json',dict(product_id=pid,job_id=j.name,old_chat=a.get('fixed_chat_id'),image_chat=cid,
               reason='generation_failed' if failed else 'dialog_changed',error=g.get('error'),at=now()))
    require(read(p)==a and read(gp)==g and not any((j/k).exists() for k in IMAGE_ATTEMPTS[3:]),'任务状态已变化，未移出')
    prefix='duplicate_active_' if duplicate else 'task04a_'
    if not duplicate and (data/'task03e6_run.json').is_file():
        original=read(data/'task03e6_run.json')
        if original.get('product_id')==pid and original.get('folder')==a.get('source_folder'):
            write_json(dest/'original_run.json',original)
    p.rename(dest/(prefix+uuid.uuid4().hex+'.json'))
    return pid

class ParkedNotReady(BatchStopped):
    """The old job stays parked. No browser or ERP action was taken."""

def blocked_pair(report):
    """Read the two different roles, including V1.12.18's textual checkpoint."""
    if not isinstance(report,dict) or report.get('stage')!='batch_workflow' or report.get('status')!='stopped':return
    rows=report.get('products') or []
    if not rows or not isinstance(rows[-1],dict) or rows[-1].get('status')!='stopped':return
    cur=report.get('current_product_id')
    if not product_id(cur) or cur!=rows[-1].get('product_id') or rows[-1].get('navigation_intent'):return
    old=report.get('blocking_product_id')
    if not old:
        m=re.match(r'旧商品 ([0-9]{9}) 的图片任务未解决，当前商品 ([0-9]{9}) 未处理',str(report.get('error','')))
        if not m or m[2]!=cur:return
        old=m[1]
    if product_id(old) and old!=cur:return old,cur

def blocking_context(root,report):
    """Text in a report can describe a problem, never authorize a file change."""
    from image_stage import load_job
    data=Path(root)/'data';pair=blocked_pair(report)
    require(pair and read(data/REPORT)==report,'断点已更新，请刷新状态后再试。')
    old,cur=pair
    require((data/'task04a_result.json').is_file(),'旧任务已移出当前队列。请点“开始 / 继续全流程”核对断点。')
    a=read(data/'task04a_result.json')
    require(a.get('product_id')==old,'活动商品已改变，未移动任何任务。请刷新后继续。')
    ctx=load_job(root);j=ctx['job']
    require(ctx['product_id']==old and ctx.get('fixed_chat_id') and ctx.get('image_turn_token')
            and ctx['platform']=='豆包' and 1<=ctx['count']<=20 and Path(a['job_folder'])==j,
            '旧商品、图片目录或对话记录不一致。')
    ids=re.findall(r'\d{8}-\d{6}-[0-9a-f]{8}-[0-9a-f]{12}',str(report.get('error','')))
    expected=report.get('blocking_job_id')
    require(j.name==expected if expected else ids==[j.name],'旧任务编号已变化或不唯一，未移动记录，请重新核对。')
    require(not (data/'pending_image_switch.json').exists() and not (data/'deferred_images'/(old+'.json')).exists()
            and not _held(root,old),'旧商品另有待切换或待回传记录，未覆盖。')
    require(not (j/'review_results'/'.operation.lock').exists(),'旧任务仍有操作锁。请等任务结束后再试，不要删除锁文件。')
    return ctx

def blocker_note(ctx):
    """Only inspect local reports. Do not assume which condition caused the stop."""
    from auto_draft import unsent_attachment
    j=ctx['job']
    if unsent_attachment(ctx):
        return '已执行图片粘贴，未确认上传成功。程序未写入提示词，未记录发送。请核对豆包中是否有手动发送或生成结果。'
    for file,label in [('erp_submit.json','智赢提交'),('erp_return/return.json','图片回填'),
                        ('visual_download.json','下载'),('generation.json','生成'),
                        ('auto_draft.json','修图草稿'),('batch_paste_attempt.json','图片粘贴')]:
        if not (j/file).is_file():continue
        r=read(j/file)
        require(r.get('product_id')==ctx['product_id'] and r.get('job_id')==j.name,'旧任务的步骤记录与商品编号不符。')
        state=r.get('error') or r.get('send_error') or r.get('status') or '待核对'
        return label+' · '+str(state)[:250]
    return '仅找到原图准备记录，未核实发送状态。'

def _manual_draft(root,report,old,cur):
    """A navigation skip only permits detaching its own pre-prompt attempt."""
    from datetime import datetime
    from image_stage import load_job
    from auto_draft import unsent_attachment
    data=Path(root)/'data'
    if not product_id(old) or not product_id(cur) or old==cur:return
    p=data/'manual_holds'/(old+'.json')
    if not p.is_file() or p.is_symlink() or p.parent.is_symlink():return
    if (report.get('stage')!='batch_workflow' or report.get('status')!='running'
            or report.get('current_product_id')!=cur or report.get('phase')!='image_history'
            or not report.get('products') or report['products'][-1].get('product_id')!=cur
            or report['products'][-1].get('status')!='running' or read(data/REPORT)!=report):return
    marker=read(p);key=marker.get('backup','')
    if (marker.get('stage')!='manual_release' or marker.get('status')!='released'
            or marker.get('product_id')!=old or not re.fullmatch('[a-f0-9]{32}',key)):return
    action=data/'navigation_backups'/key/'action.json'
    if not action.is_file() or action.is_symlink() or action.parent.is_symlink() or read(action)!=marker:return
    if ((data/'pending_image_switch.json').exists() or (data/'deferred_images'/(old+'.json')).exists()
            or _held(root,old) or (data/'task04a_result.json').is_symlink()):return
    ctx=load_job(root);job=ctx['job']
    if (ctx['product_id']!=old or ctx['platform']!='豆包' or not 1<=ctx['count']<=20
            or (job/'review_results'/'.operation.lock').exists()):return
    draft=unsent_attachment(ctx)
    if not draft or datetime.fromisoformat(marker['at'])<datetime.fromisoformat(draft['finished_at']):return
    return ctx,marker,draft

def park_blocker(root,report,ctx,*,unsent=False,manual=None):
    """Archive the active pointer last. The original job and batch remain intact."""
    from deferred_images import reports
    root=Path(root);data=root/'data'
    if manual:
        require(not unsent,'跳过不能授权发送。')
        old,cur=ctx['product_id'],report['current_product_id']
        def unchanged():return _manual_draft(root,report,old,cur)==manual
    else:
        old,cur=blocked_pair(report)
        def unchanged():return blocking_context(root,report)==ctx
    require(unchanged(),'旧商品任务已变化，未暂存。')
    from auto_draft import unsent_attachment
    blocker_note(ctx)
    draft=unsent_attachment(ctx) if unsent else None
    require(not unsent or draft,'没有可核实的未发草稿。请查看旧任务详情。')
    prior=reports(data);j=ctx['job']
    require(not (data/'skipped_products').is_symlink(),'暂存目录异常。')
    slot=data/'skipped_products'/old
    require(not slot.is_symlink(),'该商品暂存目录异常。')
    slot.mkdir(exist_ok=True,parents=True)
    key=uuid.uuid4().hex
    backup=slot/('hold_'+key)
    backup.mkdir()
    if manual:
        for name,record in [('manual',manual[1]),('draft',manual[2])]:
            write_json(backup/(name+'.json'),record)
            require(read(backup/(name+'.json'))==record,'手动跳过备份核实失败。')
    if draft:
        write_json(backup/'draft.json',draft)
        require(read(backup/'draft.json')==draft,'未能备份未发草稿。')
    for name,obj in [('checkpoint',report),('active',prior)]:
        write_json(backup/(name+'.json'),obj)
        require(read(backup/(name+'.json'))==obj,'旧记录备份失败，未切换任务。')
    for filename in ('original_run.json','reason.json'):
        p=slot/filename
        require(not p.is_symlink(),'旧暂存记录路径异常。')
        if p.exists():(backup/filename).write_bytes(p.read_bytes())
    why=dict(product_id=old,job_id=j.name,reason='operator_parked',at=now(),count=ctx['count'],
             previous_batch=report['run_id'],continue_product=cur,backup=backup.name,unsent_confirmed=bool(draft))
    if manual:why['manual_skip_backup']=manual[1]['backup']
    write_json(slot/'original_run.json',prior['task03e6_run'])
    write_json(slot/'reason.json',why)
    require(read(slot/'reason.json')==why and read(slot/'original_run.json')==prior['task03e6_run']
            and unchanged() and reports(data)==prior,'记录已变化，未移动旧任务。')
    require(not draft or draft==unsent_attachment(ctx),'草稿记录已变化，未移动旧任务。')
    (data/'task04a_result.json').rename(slot/('task04a_'+key+'.json'))
    if draft:write_json(backup/'parked.json',why)
    return backup


def _retry_candidate(root,pid):
    """Check a parked task without changing any active pointers."""
    from deferred_images import same_preparation
    from image_stage import _validated_job
    data=root/'data';slot=data/'skipped_products'/pid
    saved=list(slot.glob('task04a_*.json'))
    require(not slot.is_symlink() and len(saved)==1 and not saved[0].is_symlink(),'待恢复任务不唯一')
    a=read(saved[0]);why=read(slot/'reason.json')
    j=Path(a['job_folder']);cid=_fixed_image(data)
    require(cid and cid==a.get('fixed_chat_id') and pid==a['product_id']==why['product_id'] and
            j.name==why['job_id'] and a.get('image_turn_token') and not j.is_symlink(),'原对话或商品归档不一致')
    manual=why.get('reason')=='operator_parked'
    require(manual or why.get('reason') in ('generation_failed','partial_download','dialog_changed'),'旧回传凭据未通过，不重复导入')
    require(not (data/'pending_image_switch.json').exists() and not (data/'deferred_images'/(pid+'.json')).exists(),'存在待核实的任务切换或回传')
    require(not (j/'review_results'/'.operation.lock').exists(),'任务仍有操作锁')
    require(manual or not any((j/k).exists() for k in IMAGE_ATTEMPTS[4:]),'已进入智赢回传或提交，禁止重复操作')
    # The active originals may already belong to another product. Only use
    # the exact archived preparation and original report for this same job.
    def originals():
        for path in [data/'task03e6_run.json',slot/'original_run.json']:
            if path.is_file() and not path.is_symlink():yield read(path)
        for folder in sorted((data/'integrated_runs').glob('*'),reverse=True):
            if folder.is_symlink() or not (folder/'task04a_result.json').is_file():continue
            try:
                if same_preparation(a,read(folder/'task04a_result.json')):
                    yield read(folder/'task03e6_run.json')
            except (ValueError,OSError):continue
    original=next((v for v in originals() if v.get('product_id')==pid and v.get('folder')==a['source_folder']
                   and v.get('count')==a['count'] and v.get('status')=='complete' and v.get('phase')=='done'),None)
    require(original,'找不到本批原图归档报告，不重新发送')
    c=_validated_job(root,a,original,read(data/'config.json'),active=True)
    require(j==c['job'] and 1<=c['count']<=20 and c['platform']=='豆包','原任务路径或平台不一致')
    g=read(j/'generation.json') if not manual or (j/'generation.json').exists() else None
    d=read(j/'visual_download.json') if (j/'visual_download.json').exists() else None
    if manual:
        key=why.get('backup','')
        require(re.fullmatch('hold_[a-f0-9]{32}',key) and read(slot/key/'active.json')==
                dict(task04a_result=a,task03e6_run=original),'旧商品暂存记录不符，保留原任务。')
        return saved[0],a,original,why,g,d
    if why['reason']=='partial_download':
        from image_dom import checked_prefix
        require(d and why.get('downloaded_count')==d.get('downloaded_count') and why.get('count')==c['count'] and _gallery_retry(g,d),
                '下载数量、点击状态或本批绑定不允许自动重试')
        checked_prefix(c,d)
    else:
        require(not any(j.glob('scheme_b_result*')),'存在未核实结果，未重发')
        require(d is None and g.get('status')=='generation_unconfirmed','生成记录已变化，未重发')
    return saved[0],a,original,why,g,d


def _restore_parked(ops,pid,progress):
    root=Path(ops.root);data=root/'data'
    from deferred_images import reports,same_preparation
    from image_stage import StageError,load_job
    errors=(StageError,BatchStopped,KeyError,ValueError,OSError,TypeError,AttributeError)
    try:
        saved,a,original,why,g,d=_retry_candidate(root,pid)
    except errors as exc:
        raise ParkedNotReady('本轮复核未通过，保留原任务：'+str(exc)) from exc
    ops.verify_product(pid)
    # _prepare_queue has already protected or deferred any active previous job.
    before=reports(data);active=before['task04a_result']
    if active and active.get('product_id')==pid and not same_preparation(active,a):
        raise ParkedNotReady('当前编号另有活动任务，未覆盖')
    snapshot=dict(before=before,preparation=a,original=original,reason=why,generation=g,download=d)
    backup=saved.parent/('retry_'+uuid.uuid4().hex)
    backup.mkdir()
    write_json(backup/'before.json',snapshot)
    require(read(backup/'before.json')==snapshot and reports(data)==before and read(saved)==a,
            '恢复前记录变化，未切换任务')
    dest=data/'task04a_result.json';src=data/'task03e6_run.json'
    try:
        write_json(src,original);write_json(dest,a)
        c=load_job(root)
        manual_retry=why.get('reason')=='operator_parked' and why.get('unsent_confirmed') is True
        old=image_history(root,pid,allow_current_sent=True,allow_current_unsent=manual_retry)
        require(old and old['job_id']==c['job'].name==why['job_id'],'不能核实旧任务，不新建任务')
        if why.get('reason')=='operator_parked':
            require((manual_retry and old.get('resume_empty_paste')) or any(old.get(k) for k in ('resume_gallery','resume_sent_generation','resume_downloaded_return','resume_saved_verification'))
                    or confirmed_image(old,pid,c['job'].name,c['count']),'暂存任务尚未核实，保留记录，不重发。')
        else:
            require((old.get('resume_gallery') if d else old.get('resume_sent_generation'))
                    and old['run_id']==g['run_id'],'不能核实原发送记录，不新建任务')
        def current_record(name):
            p=c['job']/name
            return read(p) if p.exists() else None
        require(read(saved)==a and read(dest)==a and read(src)==original and current_record('generation.json')==g
                and current_record('visual_download.json')==d,'恢复期间任务发生变化')
        saved.rename(backup/saved.name)
    except errors as exc:
        require(reports(data) in (before,dict(task04a_result=active,task03e6_run=original),
                                   dict(task04a_result=a,task03e6_run=original)),'活动任务已变化，停止恢复')
        write_json(src,before['task03e6_run'])
        if active is None:dest.unlink(missing_ok=True)
        else:write_json(dest,active)
        raise ParkedNotReady('本轮无法续接原批次，保留原任务：'+str(exc)) from exc
    progress(phase='image_history',job_id=old['job_id'],detail='已核实未发草稿，重新准备原图 '+pid if old.get('resume_empty_paste') else '重新排队 '+pid+'，仅续接原批次，不重发')
    return old


def _held(root,pid):
    return any((Path(root)/'data'/'skipped_products'/pid).glob('task04a_*.json'))

def _copy_review(ops,pid,uid,*,live=None):
    """Read only. A lost receipt never authorizes another submit."""
    from amazon_content import canonical
    from copy_task_router import route
    from copy_native_v39 import plain
    e=ops.erp(pid)
    source=canonical(e.source())
    state,prior=route(ops.root,pid,source)
    if state!='submit_uncertain' or not isinstance(prior,dict):return None
    rid=prior.get('run_id')
    if not isinstance(rid,str) or not re.fullmatch('[0-9a-f]{32}',rid) or (uid and uid!=rid):return None
    p=Path(ops.root)/'data'/'copy_history'/rid/'report.json'
    if not p.is_file():return None
    r=read(p)
    if (r.get('run_id')!=rid or r.get('product_id')!=pid or r.get('stage')!='amazon_copy'
        or r.get('status')!='submit_dispatched_unverified' or r.get('marketplace_publish') is not False
        or r.get('source_only') or r.get('test_only') or r.get('failed_fields')
        or not all(r.get(k) is True for k in ('submit_clicked','submit_intent','fields_verified','write_started'))
        or canonical(r['amazon_url'])!=source):return None
    keys={'txtTitle','txtBrief','txtKeys','txtBullet','txtIntro'}
    expected=r.get('expected_fields') or {}
    if set(expected)!=keys or set(r.get('written_fields',()))!=keys:return None
    def sample():
        erp=ops.erp(pid)
        require(canonical(erp.source())==source,'复核时采集链接变化，未切换商品。')
        values=erp.inspect_all()
        require(isinstance(values,dict) and set(values)==keys and all(isinstance(v,str) for v in values.values()),'复核时五项控件不完整。')
        return {k:plain(v) for k,v in values.items()}
    a=sample();time.sleep(.35);b=sample()
    if a!=b or read(p)!=r:return None
    ops.verify_product(pid)
    if live is not None:live.update(b)
    return dict(product_id=pid,copy_run_id=rid,fields_present=sum(bool(v) for v in b.values()),
                matched_fields=sum(b[k]==plain(expected[k]) for k in keys),
                copy_server_save_verified=False,reason='submit_dispatched_unverified',checked_at=now())

def paste_problem(root,pid,uid):
    if not isinstance(uid,str) or not re.fullmatch('[0-9a-f]{32}',uid):return None
    try:
        r=read(Path(root)/'data'/'copy_history'/uid/'report.json')
        d=r['doubao_draft_diagnostics']
        if (r['stage']=='amazon_copy' and r['status']=='stopped_before_send' and r['phase'] in ('paste_ai','recover_existing_draft')
            and r['run_id']==uid and r['product_id']==pid and r['platform']=='豆包'
            and all(r[k] is False for k in ('send_intent','submit_intent','write_started','marketplace_publish'))
            and not any(r.get(k) for k in ('send_dispatched','submit_clicked'))
            and (not r.get('previous_run_id') or r.get('task_route')=='retry_unsent') and not d.get('send_action_started') and d['mismatch_cleared'] is True and d['repair_attempts']==2
            and d['repair_empty']['verified'] is True and d['repair_empty']['actual_normalized_chars']==0):
            return '文案粘贴不一致，已清空核实，未发送，保留图片待补文案'
    except (OSError,KeyError,ValueError,TypeError,AttributeError):pass

def source_problem(root,pid,uid):
    """Only a same-product pre-send source failure may leave the copy stage."""
    if not isinstance(uid,str) or not re.fullmatch('[0-9a-f]{32}',uid):return None
    try:
        r=read(Path(root)/'data'/'copy_history'/uid/'report.json')
        if (r['stage']!='amazon_copy' or r['run_id']!=uid or r['product_id']!=pid
            or r['status']!='stopped_before_send' or r['phase'] not in
            ('locate_product','fetch_amazon','load_amazon_dom','load_amazon_in_browser')
            or any(r[k] is not False for k in ('send_intent','write_started','submit_intent','marketplace_publish'))
            or r.get('submit_clicked') or r.get('send_dispatched') or r.get('previous_run_id')):return None
        msg=r['error']
        if msg in ('采集网址为空或过长','采集网址含空白或多个链接，请核对原网址',
                   '采集网址不是支持的 Amazon HTTPS 商品页','采集网址没有可核实的商品 ASIN',
                   '三个目标区域均未取得有效原文，不能生成文案'):
            return '采集资料待补充，未发送或写入：'+msg
    except (OSError,ValueError,KeyError,TypeError):pass

def _copy_format_skip(root,pid,uid):
    if not isinstance(uid,str) or not re.fullmatch('[0-9a-f]{32}',uid):return None
    try:
        r=read(Path(root)/'data'/'copy_history'/uid/'report.json')
        d=r.get('doubao_reply_diagnostics') or {}
        if (r.get('product_id')==pid and uid in (r.get('run_id'),r.get('resume_run_id'))
            and r.get('status')=='ai_outcome_unverified' and r.get('send_dispatched') is True
            and r.get('write_started') is False and r.get('submit_intent') is False and not r.get('submit_clicked')
            and (d.get('state')=='copy_format_rejected' and d.get('bound_invalid') is True or
                 d.get('state')=='invalid_reply' and d.get('samples',0)>=3 and r.get('last_reply_check')=='invalid_reply')):
            return '本批文案格式待复核，未写入：'+str(d.get('validation_error'))[:150]
    except (OSError,ValueError,TypeError,AttributeError):pass
    return None

def _park_download(root,pid,*,blocked_job=None):
    data=Path(root)/'data';p=data/'task04a_result.json'
    if not product_id(pid) or not p.is_file() or (data/'pending_image_switch.json').exists() or (data/'deferred_images'/(pid+'.json')).exists():return
    a=read(p)
    if a.get('product_id')!=pid or a.get('status')!='ready_for_ai' or a.get('stage')!='04A.2':return
    j=Path(a['job_folder']);base=Path(read_config(data/'config.json')['output']).expanduser()
    if not j.is_absolute() or not j.is_dir() or j.is_symlink() or j.resolve().parent!=base.resolve()/pid/'image_jobs':return
    if blocked_job is not None and j.resolve()!=blocked_job.resolve():return
    gp=j/'generation.json';dp=j/'visual_download.json'
    def busy():return any((j/n).exists() for n in IMAGE_ATTEMPTS[4:])
    if busy() or not gp.is_file() or not dp.is_file():return
    g,d=read(gp),read(dp)
    if d.get('manual_test') is not False:return
    unbound=blocked_job is not None and d.get('status')=='download_file_observed'
    if not unbound and d.get('status') not in ('download_outcome_unverified','stopped_before_click'):return
    if g.get('status')!='completion_observed' or not g.get('run_id') or g['run_id']!=d.get('run_id'):return
    cid=_fixed_image(data)
    if not cid or not a.get('image_turn_token') or a.get('fixed_chat_id')!=cid:return
    for r in (g,d):
        # A pre-click failure may precede address capture. Only isolate it;
        # never authorize import without a conversation binding.
        pre_click=(r is d and blocked_job is not None and d.get('status')=='stopped_before_click'
                   and d.get('click_intent') is False and d.get('downloaded_count')==0 and not d.get('conversation_id'))
        if not (r.get('product_id')==pid and r.get('job_id')==j.name and r.get('count')==a['count']
                and r.get('image_turn_token')==a['image_turn_token'] and r.get('fixed_chat_id')==cid and (pre_click or cid==r.get('conversation_id'))
                and r.get('erp_modified') is False and r.get('finished_at') and r.get('current_turn_verified') is True):return
    n=d.get('downloaded_count')
    if type(n)!=int or not (0<=n<a['count'] or (unbound and n==a['count'])):return
    dest=data/'skipped_products'/pid
    dest.mkdir(parents=True,exist_ok=True)
    reason='图片下载中断 %d/%d，保留文件，跳过本商品。%s'%(n,a['count'],str(d.get('error',''))[:160])
    if unbound:reason='下载回传凭据不完整，已隔离，不导入、不提交。'
    duplicate=_held(root,pid)
    if duplicate:
        # Reopening an archived job can restore its active pointer with reused=True.
        # Preserve the original evidence and never create a second task04a_* entry.
        if dest.is_symlink() or not (dest/'reason.json').is_file():return
        entries=list(dest.glob('task04a_*.json'))
        if len(entries)!=1 or entries[0].is_symlink():return
        prior=read(entries[0]);why=read(dest/'reason.json')
        from deferred_images import same_preparation
        if (not same_preparation(a,prior)
            or why.get('reason')!=('handoff_unverified' if unbound else 'partial_download')
            or (why.get('product_id'),why.get('job_id'),why.get('downloaded_count'),why.get('count'))
            !=(pid,j.name,n,a['count'])):return
        reason=why.get('error') or reason
    if blocked_job is not None or duplicate:
        backup=dest/('before_switch_'+uuid.uuid4().hex+'.json')
        write_json(backup,dict(active=a,generation=g,download=d))
        require(read(backup)==dict(active=a,generation=g,download=d),'旧任务备份核对失败')
    if not duplicate:write_json(dest/'reason.json',dict(reason='handoff_unverified' if unbound else 'partial_download',product_id=pid,job_id=j.name,downloaded_count=n,count=a['count'],error=reason,at=now()))
    require(not busy() and read(p)==a and read(dp)==d and read(gp)==g
            and not (data/'pending_image_switch.json').exists() and not (data/'deferred_images'/(pid+'.json')).exists(),
            '下载任务有变化，稍后再试')
    if duplicate:
        require(list(dest.glob('task04a_*.json'))==entries and read(entries[0])==prior
                and read(dest/'reason.json')==why,'旧隔离记录已变化，未切换任务。')
    prefix='duplicate_active_' if duplicate else 'task04a_'
    if not duplicate and (data/'task03e6_run.json').is_file():
        original=read(data/'task03e6_run.json')
        if original.get('product_id')==pid and original.get('folder')==a.get('source_folder'):
            write_json(dest/'original_run.json',original)
    p.rename(dest/(prefix+uuid.uuid4().hex+'.json'))
    return reason

def _skip_reason(root,pid,phase,exc):
    msg=str(exc)
    if isinstance(exc,ParkedNotReady):return msg
    if phase in ('image_download','image_history'):
        parked=_park_download(root,pid)
        if parked:return parked
    if any(k in msg for k in ('插件','失焦','扩展','浏览器','窗口','遮挡')):return None
    if phase in ('image_generate','image_confirm','image_recheck') and _isolate(root,pid)==pid:
        return read(Path(root)/'data'/'skipped_products'/pid/'reason.json').get('error') or msg
    if phase=='image_history' and msg.startswith(('本商品已有未完成','本商品有多个已提交','商品 '+pid+' 的历史图片任务无法合并')):
        p=Path(root)/'data'/'task04a_result.json'
        if not p.exists():return msg
        active=read(p)
        if active.get('product_id')!=pid:
            from pathlib import PureWindowsPath
            other=PureWindowsPath(active.get('job_folder') or '').name
            if other and other in msg:return None
            return msg
        if _isolate(root,pid)==pid:return msg
    if phase=='copy' and msg.startswith(('文案仅部分有内容','旧文案与当前五框内容不一致','现有文案读取不稳定')):return msg
    return None

def _prepare_queue(ops,pid,progress):
    from deferred_images import prepare,PreviousDownloadBlocked
    from image_stage import StageError
    data=Path(ops.root)/'data';pointer=data/'task04a_result.json'
    if pointer.is_file() and (data/REPORT).is_file():
        previous=read(pointer).get('product_id')
        if product_id(previous) and previous!=pid and (data/'manual_holds'/(previous+'.json')).is_file():
            snapshot=read(data/REPORT)
            try:manual=_manual_draft(ops.root,snapshot,previous,pid)
            except (ValueError,TypeError,AttributeError,KeyError,OSError,StageError):manual=None
            if manual:
                ops.verify_product(pid)
                park_blocker(ops.root,snapshot,manual[0],manual=manual)
                progress(phase='image_history',isolated_previous_id=previous,isolated_previous_reason='manual_unsent',
                         detail='已单独暂存手动跳过商品 '+previous+' 的未发草稿，继续 '+pid)
                ops.verify_product(pid)
    try:
        prepare(ops,pid,progress,image_history,protect_other_active_draft)
    except PreviousDownloadBlocked as exc:
        old=exc.product
        require(product_id(old) and old!=pid,'旧任务归属不明，保留断点。')
        ops.verify_product(pid)
        reason=_park_download(ops.root,old,blocked_job=exc.job)
        if not reason:
            progress(phase='image_history',blocking_product_id=old,blocking_job_id=Path(exc.job).name,
                     blocking_reason='旧商品图片下载状态未核实',detail='等待核对旧商品 '+old)
        require(reason,'旧商品 '+old+' 未能安全隔离。请核对该任务的 generation.json 和 visual_download.json，当前商品 '+pid+' 未导入旧图。')
        progress(phase='image_history',isolated_previous_id=old,isolated_previous_reason=reason,
                 detail='已隔离旧商品 '+old+'，重新核对当前商品 '+pid)
        ops.verify_product(pid)
        prepare(ops,pid,progress,image_history,protect_other_active_draft)
        ops.verify_product(pid)
    except (RuntimeError,StageError) as exc:
        msg=str(exc)
        if not msg.startswith(('本商品已有未完成','商品 ','旧批次未完成','generation_watch.py 停止','固定对话或本批图号与归档不一致',
                '旧任务已进入回传','旧任务未确认发送','旧批次图号未核实')):raise
        if any(k in msg for k in ('请求停止','用户停止','操作员停止','窗口不存在','浏览器未启动')):raise
        path=Path(ops.root)/'data'/'task04a_result.json'
        if not path.exists():raise
        old=read(path).get('product_id')
        if not product_id(old) or old==pid:raise
        if not (_park_download(ops.root,old) or _isolate(ops.root,old)==old):
            job=Path(read(path)['job_folder']).name
            progress(phase='image_history',blocking_product_id=old,blocking_job_id=job,
                     blocking_reason=msg[:600],detail='等待处理旧商品 '+old)
            raise BatchStopped('旧商品 '+old+' 的图片任务未解决，当前商品 '+pid+' 未处理。请点“暂存旧任务并继续”或“恢复旧任务”。') from exc
        ops.verify_product(pid)
        progress(phase='image_history',detail='旧商品 '+old+' 生成未确认，已移出本轮，继续 '+pid)
        prepare(ops,pid,progress,image_history,protect_other_active_draft)

class NativeOps:
    def __init__(self,root,folder):
        from next_product import GridNavigator
        self.root=Path(root);self.folder=Path(folder);self.navigator=GridNavigator(root,diagnostic_dir=folder)
    def preflight(self):
        from fixed_dialogs import load
        from task04a import load_ai_settings
        from task04_browser import load_browser
        cfg=read_config(self.root/'data'/'config.json')
        require(cfg['exe'].strip(),'请先保存智赢 EXE 路径。')
        require(cfg['copy_ai']=='豆包' and load_ai_settings(self.root)['primary']=='豆包' and load_browser(self.root)['browser'] in ('adspower','edge'),'连续处理请选择豆包图片和文案，并使用 Edge 或 SunBrowser。')
        require(load(self.root),'请先设置两个独立固定豆包对话。')
        from task04_browser import check_edge_pair
        check_edge_pair(self.root)
        from task04b86 import verify
        verify(self.root)
        require((self.root/'.venv'/'Scripts'/'python.exe').is_file(),'Python 环境缺失。')
    def erp(self,pid=None):
        from copy_native_v39 import ERP
        e=ERP(self.root);require(pid is None or e.product_id==pid,'商品编号已变化，停止，不操作其他商品。')
        e.nodes();return e
    def start(self,stop,intent,progress):return self.navigator.start(stop,intent,progress)
    def resume_current(self,pid,total,target,completed,plan,stop):return self.navigator.resume_current(pid,total,target,completed,plan,stop)
    def resume_checkpoint(self,pid,total,target,completed,plan,stop,checkpoint,intent):
        return self.navigator.resume_checkpoint(pid,total,target,completed,plan,stop,checkpoint,intent)
    def resume_boundary(self,checkpoint,stop):
        return self.navigator.resume_boundary(checkpoint,stop)
    def plan(self,expected,*,need_next=True):return self.navigator.plan(expected,need_next=need_next)
    def advance(self,pid,plan,visited,intent,stop):
        self.navigator.arrival_hash=None
        if plan.target is None:return self.navigator.scroll_or_page(pid,plan,visited,intent,stop)
        return self.navigator.advance(pid,plan,visited,intent,stop)
    def verify_product(self,pid):
        a=self.erp(pid);time.sleep(.25);a.nodes()
    def step(self,request,progress):
        # Same worker launcher and binding as the original standalone buttons.
        def report(r,elapsed):
            if request.name=='image_send':
                progress(detail=input_progress(r,dict(request.expected)['count']),elapsed=elapsed)
                return
            if request.name=='image_generate':
                pid=dict(request.expected)['product_id'];n=dict(request.expected)['count']
                if '--resume' in request.args or r.get('previous_result_only'):
                    progress(phase='image_recheck',detail='商品 %s · 只查旧批次 %s 张结果，本轮未重新上传或发送'%(pid,n),elapsed=elapsed)
                elif r.get('phase')=='await_fixed_result':
                    progress(phase='image_generate',detail='已发送，正在核对本批图号与图片数量，不重复发送',elapsed=elapsed)
                elif r.get('busy_seen') is True:
                    progress(phase='image_generate',detail='豆包已开始生成 · 已核对 %s/%s 张和提示词全文'%(n,n),elapsed=elapsed)
                else:
                    progress(phase='image_confirm',detail='已执行发送，正在核对生成标记或本批结果',elapsed=elapsed)
                return
            detail=' / '.join(str(r[k]) for k in ('phase','status','downloaded_count','draft_step','current_erp_field') if r.get(k) is not None)
            progress(detail=detail or '等待本步骤报告',elapsed=elapsed)
        return run_request(self.root,request,log_dir=self.folder,progress=report,require_zero=True)

    def verify_old_images(self,pid,old,*,original_only=False):
        # User policy: current photos must equal twice this product's original
        # count. This is not a content comparison or server-save proof.
        require(confirmed_image(old,pid),'原图片任务与当前商品不一致。')
        if old.get('status')=='operator_refined_only':
            require(not original_only,'已确认仅保留精修图，禁止当成原图重取。')
            require(self.photo_total(pid,old['count'])==old['count'],'仅保留精修图的商品数量发生变化，未重新上传。')
            return
        self.verify_photo_total(pid,old['count'],original_only=original_only)

    def photo_total(self,pid,n):
        from erp_submit import NativeAdapter
        e=self.erp(pid);e.ensure_visible('epic','ZYing.UI.EPic')
        adapter=NativeAdapter(dict(root=self.root,product_id=pid,count=n),dict(target_hwnd=e.h,target_pid=e.pid))
        a=adapter.sample_count(allow_partial=True);time.sleep(.45);b=adapter.sample_count(allow_partial=True)
        require(a==b and b.get('state')=='count_candidate' and b.get('product_id')==pid and n<=b['image_count']<=2*n,'图片数量不稳定或与原图记录冲突，请关闭弹窗并等待图片加载后再恢复。')
        return b['image_count']

    def verify_photo_total(self,pid,n,*,original_only=False):
        from erp_submit import NativeAdapter
        e=self.erp(pid);e.ensure_visible('epic','ZYing.UI.EPic')
        old={'count':n}
        ctx={'root':self.root,'product_id':pid,'count':old['count']}
        adapter=NativeAdapter(ctx,{'target_hwnd':e.h,'target_pid':e.pid})
        if not original_only:
            from image_saved_recovery import stable_total
            stable_total(ctx,adapter)
            return
        sample=lambda:adapter.sample_count(original_only=True) if original_only else adapter.sample_count()
        a=sample();time.sleep(.45);b=sample()
        require(a==b and b.get('state')=='count_candidate' and b.get('product_id')==pid
                and b.get('image_count')==(1 if original_only else 2)*old['count'],'当前数量不符合原图数，未重发。' if original_only else '图片数量与旧完成记录不符。如仅剩原图，请使用“跳过 / 解除保护 / 重扫”中的“单件重新取图”。')

    def reuse_checkpoint_image(self,pid,row,progress):
        """An already submitted image step must never fall through to fresh."""
        progress(phase='image_history',detail='只读核对已提交的原图片批次和当前图片数量')
        self.verify_product(pid)
        job=row.get('image_job_id');count=row.get('image_count')
        require(row.get('product_id')==pid and isinstance(job,str) and job and type(count) is int
                and 1<=count<=20,'中断记录缺少原图片批次或数量，禁止重新修图。')
        old=image_history(self.root,pid)
        if old is None:
            # The external archive may be unavailable. A global snapshot
            # alone cannot authorize reuse: it must match the durable row.
            path=self.root/'data'/'erp_submit_result.json'
            old=read(path) if path.is_file() else {}
        require(isinstance(old,dict) and confirmed_image(old,pid,job,count),
                '未找到与中断记录一致的图片提交报告，请检查归档路径。未重新修图或提交。')
        self.verify_old_images(pid,old)
        return {**old,'reused_saved_image':True,'current_image_count_only_verified':True}

    def image(self,pid,progress,*,retake=None,recover_job=None):
        from image_stage import load_job
        from product_steps import fingerprint
        current_report=self.root/'data'/'generation_result.json'
        from image_stage import StageError
        before=fingerprint(current_report)
        # A previous review already reported an empty reply. Preserve this
        # evidence before another review can replace it with marker_not_loaded.
        if retake is None and recover_job is None:
            try:
                c=load_job(self.root)
                path=c['job']/'generation.json'
                if c['product_id']==pid and path.is_file() and missing_reply_images(read(path)) and not already_retried_empty(self.root,pid,c['job'].name):
                    retake=retake_candidate(self.root,pid)
            except (StageError,OSError,KeyError,ValueError,RuntimeError,TypeError):
                pass
        try:
            return self._image(pid,progress,retake=retake,recover_job=recover_job)
        except PreparationStopped:
            # Archive may already have changed while the job still belongs to the previous product.
            raise
        except RuntimeError:
            from image_dom import check_batch_abort
            check_batch_abort()
            if retake is not None or recover_job is not None:
                raise
            candidate = None
            try:
                ctx = load_job(self.root)
                download = ctx['job']/'visual_download.json'
                if download.exists():
                    eligible = _missing_download_marker(read(download))
                else:
                    g = read(ctx['job']/'generation.json')
                    eligible = (not g.get('pending_send_review') and fingerprint(current_report)!=before and g == read(current_report)
                                and g.get('previous_result_only') is True
                                and (_review_timeout(g) or (g.get('checks') or [{}])[-1].get('status')=='marker_not_loaded'))
                    if missing_reply_images(g) and g==read(current_report) and fingerprint(current_report)!=before:
                        eligible=not already_retried_empty(self.root,pid,ctx['job'].name)
                if ctx['product_id'] == pid and eligible:
                    candidate = retake_candidate(self.root,pid)
                    if candidate.get('manual_restart'):candidate=None
            except (StageError, OSError, ValueError, RuntimeError, KeyError, TypeError):
                pass
            if candidate is None:
                raise
            return self._image(pid,progress,retake=candidate)

    def _image(self,pid,progress,*,retake=None,recover_job=None):
        from workflow_integrated import run
        from image_stage import load_job
        from return_handoff import prepare_automatic
        from erp_return import current
        from erp_submit import latest
        progress(phase='image_history');self.verify_product(pid)
        from deferred_images import prepare
        _prepare_queue(self,pid,progress)
        progress(phase='image_history',detail='核对商品 '+pid+' 的图片记录',elapsed=0)
        old=(_restore_parked(self,pid,progress) if _held(self.root,pid)
             else image_history(self.root,pid,allow_current_unsent=True,allow_current_sent=True))
        if recover_job:
            require(retake is None and old and old.get('job_id')==recover_job,
                    '没有可安全续接的旧批次。保留原记录，未新建任务。')
        repair=retake if retake and retake.get('repair_completed') else None
        if repair:
            require(old and confirmed_image(old,pid,repair['job_id'],repair['count']) and manual_candidate(self.root,pid)==repair,'原提交任务改变，未重做。')
            self.verify_old_images(pid,old,original_only=True)
            old=None;retake=None
        if retake is not None:
            from image_dom import read_turn
            prior=load_job(self.root)
            require(old and (old.get('resume_sent_generation') or old.get('resume_gallery')) and old['job_id']==retake['job_id']
                    and retake_candidate(self.root,pid)==retake,'重取前旧任务已变化。')
            if retake.get('manual_restart'):
                from image_dom import check_batch_abort
                check_batch_abort()
                self.verify_product(pid)
                progress(phase='image_archive',detail='已确认旧批无图，重新复制当前商品原图')
                old=None
                empty_retry=True
            else:
                progress(phase='image_recheck',detail='重取前最后一次复核原图号，有结果则不重发')
                q=read_turn(self.root,prior['fixed_chat_id'],prior['image_turn_token'],prior['count'],background=True,max_wait=56)
                timed_out=(q.get('status')=='timeout' and _review_timeout(read(prior['job']/'generation.json')))
                empty_retry=missing_reply_images(read(prior['job']/'generation.json'))
                if timed_out or q.get('status')=='marker_not_loaded' or (empty_retry and empty_reply_check(q)):
                    require(timed_out or (q.get('cid'),q.get('token'),q.get('index'))==(prior['fixed_chat_id'],prior['image_turn_token'],-1),
                            '原固定页或批号未核实。')
                    self.verify_product(pid)
                    from image_dom import check_batch_abort
                    check_batch_abort()
                    progress(phase='image_archive',detail='旧回复没有可用图片，重新复制当前商品全部原图' if empty_retry else '旧批次三次超时，重新复制原图，可能重复生成' if timed_out else '旧图片结果仍未找到，重新复制当前商品原图')
                    old=None
                else:
                    require(q.get('status')=='ok','无法排除旧结果，未重新发图。'+str(q.get('status')))
                    retake=None
        resume_unsent=bool(old and old.get('resume_unsent_draft'))
        resume_sent=bool(old and old.get('resume_sent_generation'))
        resume_return=bool(old and old.get('resume_downloaded_return'))
        resume_saved=bool(old and old.get('resume_saved_verification'))
        gallery=bool(old and old.get("resume_gallery"))
        resume_empty=bool(old and old.get('resume_empty_paste'))
        resume=resume_empty or gallery or resume_unsent or resume_sent or resume_return or resume_saved
        if old and not resume:
            self.verify_old_images(pid,old)
            return {**old,'reused_saved_image':True,'current_image_count_only_verified':True}
        if not resume:
            self.verify_product(pid)
            # product detail may be at the bottom; bring category or image panel
            # back into view using exact native controls, never click another card.
            e=self.erp(pid)
            _,rows,_=e.nodes()
            cat=[n for n in rows if n['aid']=='mLocal' and n['enabled']]
            if len(cat)==1:e.ensure_visible(cat[0]['aid'],cat[0]['type'])
            progress(phase='image_archive')
            def archive_progress(s):
                n=s.get('count')
                text={'archive':'在智赢复制全部原图并核对文件','prepare':'核对原图文件和本批修图提示词',
                      'browser':'检查固定修图对话及空白输入框','done':'本地准备完成'}.get(s.get('phase'),'正在准备商品原图')
                progress(detail=(('本地已备齐 %s 张 · '%n) if n else '')+text)
            r=run(root=self.root,mode='fresh',emit=archive_progress,expected_pid=pid)
            if r.get('status')!='local_workflow_complete' or r.get('product_id')!=pid:
                raise PreparationStopped('商品 '+pid+' 准备停止，未进入发送。'+str(r.get('error') or '归档商品不匹配'))
        c=load_job(self.root);jid=c['job'].name;n=c['count'];uid=uuid.uuid4().hex
        require(c['product_id']==pid and c['platform']=='豆包' and c.get('fixed_chat_id') and 1<=n<=20,'本批图片数量超出1–20、固定图片对话未绑定或商品不符。')
        if repair:
            self.verify_product(pid)
            prior_job=c['job'].parent/repair['job_id']
            dest=_replaced_path(self.root,pid,prior_job)
            require(n==repair['count'] and jid!=prior_job.name and submitted_key(prior_job,pid)==repair and not dest.exists() and not any((c['job']/k).exists() for k in IMAGE_ATTEMPTS),'归档数量或旧记录变化，未重发。')
            write_json(dest,dict(operator_confirmed=True,repair_completed=True,old=repair,new_job=jid,at=now()))
            require(image_history(self.root,pid) is None,'其他图片任务待复核。')
        if retake is not None:
            self.verify_product(pid)
            require(jid!=prior['job'].name and c['image_turn_token']!=prior['image_turn_token']
                    and c['fixed_chat_id']==prior['fixed_chat_id'] and (n==prior['count'] if empty_retry else n>=prior['count'])
                    and not any((c['job']/k).exists() for k in IMAGE_ATTEMPTS)
                    and retake==_retake_record(prior['job'],pid),'重取原图数量减少、批号重复或旧记录改变，未发送。')
            dest=_replaced_path(self.root,pid,prior['job'])
            require(not dest.exists(),'该批已重取，禁止再次重发。')
            write_json(dest,dict(operator_confirmed=bool(retake.get("manual_restart")) or not empty_retry,old=retake,new_job=jid,empty_retry=empty_retry,at=now()))
            require(image_history(self.root,pid) is None,'发现其他图片任务，未重复发送。')
            progress(detail='已重新取得 %s 张原图，按新图号核对'%n,replaced_job=prior['job'].name)
        if resume:
            require(jid==old['job_id'] and n==old['count'],'原任务已变化，停止。')
            if gallery or resume_sent or resume_return:uid=old['run_id']
        else:
            require(not any((c['job']/name).exists() for name in IMAGE_ATTEMPTS),'当前图片任务已有操作记录，禁止重复发送。')
        ref=image_ref(c,uid)
        def step(name,**options):
            phase=name;detail=''
            if name=='image_generate':
                if options.get('resume'):
                    phase='image_recheck';detail='仅查原批次 %s 张结果，本轮未重新上传或发送'%n
                else:
                    phase='image_confirm';detail='已执行发送，核对生成标记'
            elif name=='image_send':
                detail='复核原草稿，不重复粘贴' if options.get('resume') else '1/4 准备全部 %s 张原图'%n
            progress(phase=phase,job_id=jid,image_count=n,detail=detail,elapsed=0)
            r=self.step(image_request(name,ref,**options),progress)
            require(image_step_ok(name,r),name+' 未完成：'+str(r.get('error') or r.get('send_error') or r.get('status') or ''))
            return r
        if resume_saved:
            progress(phase='image_submit',detail='只读核对本批提交结果，不再次点击')
            require(image_history(self.root,pid,allow_current_sent=True)==old,'旧任务状态变化，停止恢复。')
            result=step('image_verify_saved')
            require(confirmed_image(result,pid,jid,n) and latest(c)==result,'图片保存仍未完整核实，不进入文案。')
            return result
        if gallery:
            progress(phase='image_download',detail='恢复本批图片下载，不重发')
            require(image_history(self.root,pid,allow_current_sent=True)==old,'旧任务已变化')
            d=step('image_download',manual=False)
        elif resume_return:
            progress(phase='image_return',detail='复用已下载原批次，核对商品和图片槽位')
            require(image_history(self.root,pid,allow_current_sent=True)==old,'旧任务状态变化，停止恢复。')
            d=read(c['job']/'visual_download.json')
        else:
            review=resume_sent
            if resume_sent:
                progress(phase='image_recheck',detail='复核历史记录，不重新上传或发送')
                require(image_history(self.root,pid,allow_current_sent=True)==old,'旧任务状态变化，停止恢复。')
            else:
                sent=step('image_send',resume=resume_unsent)
                review=sent.get('send_origin')=='external_result_verified'
                if not review:
                    from auto_draft import verified_dispatch
                    proof=verified_dispatch(c,uid,sent)
                    progress(input_proof=proof,detail='4/4 已核对全部 %s 张和修图提示词全文，已执行发送'%n)
            g=step('image_generate',resume=review)
            require(g.get('conversation_id')==g.get('fixed_chat_id')==c['fixed_chat_id']
                    and g.get('image_turn_token')==c['image_turn_token'] and g.get('current_turn_verified') is True,'没有核实固定对话本批生成完成。')
            d=step('image_download',manual=g.get('completion_basis')=='operator_selected_current_chat')
        progress(phase='image_return',detail='核对全部本批原图文件')
        require(load_job(self.root)['job']==c['job'],'当前图片任务变化。')
        prepare_automatic(c,d)
        added=step('image_return')
        require(current(c)==added,'回传报告与本批记录不一致，不提交。')
        result=step('image_submit')
        require(confirmed_image(result,pid,jid,n) and latest(c)==result,'图片提交未完整核实，不进入文案。')
        return result

    def copy(self,pid,progress):
        from amazon_content import canonical
        from copy_task_router import route
        from copy_native_v39 import plain
        self.verify_product(pid)
        progress(phase='copy',copy_run_id=None,detail='正在核对当前商品的五项文案',elapsed=0)
        # User-selected policy: preserve already-filled copy as it appears in
        # the current product. Two live reads are not a server save receipt.
        erp=self.erp(pid);fields=erp.inspect_all()
        required={'txtTitle','txtBrief','txtKeys','txtBullet','txtIntro'}
        require(isinstance(fields,dict) and set(fields)==required and all(isinstance(v,str) for v in fields.values()),'无法完整读取五个文案框，未修改。')
        filled=[bool(plain(v)) for v in fields.values()]
        resume_write=False;proof=None;prior=None
        if any(filled):
            # Nonempty controls are not a save receipt. If this same product
            # has an interrupted program write, let the established copy flow
            # recheck the original/expected snapshot and finish it first.
            from copy_task_router import load_tasks,classify
            pending=[task for task in load_tasks(self.root) if task.get('product_id')==pid
                     and classify(task) in ('partial_write','write_uncertain','submit_uncertain')]
            if pending:
                source=canonical(erp.source())
                state,prior=route(self.root,pid,source)
                if state=='submit_uncertain' and prior is not None:
                    from copy_saved_recovery import reopen_evidence
                    proof=reopen_evidence(self.root,pid,prior,erp)
                    require(proof and all(filled),
                            '上次文案已进入提交阶段，未核实重新打开后五项完整。请重新打开同一商品再继续，未重复提交。')
                else:
                    require(state=='partial_write' and prior is not None,
                            '历史文案或采集网址不一致，请核对。未覆盖或提交。')
            if pending and not proof:
                original=prior.get('before_fields');expected=prior.get('expected_fields')
                require(isinstance(original,dict) and isinstance(expected,dict) and set(original)==set(expected)==required,
                        '旧文案任务缺少完整快照，未覆盖或提交。')
                require(all(plain(fields[k]) in (plain(original[k]),plain(expected[k])) for k in required),
                        '已有文案与未完成任务不一致，可能被修改；未覆盖或提交。')
                self.verify_product(pid);resume_write=True
                progress(detail='发现本商品未完成的文案回填，继续核对已有内容和保存状态')
        if all(filled) and not resume_write:
            time.sleep(.3);again=erp.inspect_all()
            require(again==fields,'现有文案读取不稳定，未继续。')
            self.verify_product(pid)
            evidence={}
            if proof:
                require(canonical(erp.source())==source,'商品采集网址变化，未继续。')
                state,latest=route(self.root,pid,source)
                require(state=='submit_uncertain' and latest==prior,'复核期间历史文案发生变化，未继续。')
                evidence={'prior_submit_run_id':prior['run_id'],'reopen_evidence':proof}
                progress(copy_run_id=prior['run_id'],detail='原提交记录与重新核对结果相符，保留五项文案，未再次提交。')
            else:
                progress(detail='五个文案框已有内容，按设置保留并继续；当前保存状态未独立核实')
            return {'stage':'amazon_copy','status':'preserved_existing_fields','product_id':pid,
                    'existing_fields':fields,'user_policy_preserve_filled':True,'live_readbacks':2,
                    'write_started':False,'submit_intent':False,'marketplace_publish':False,
                    'backend_receipt_verified':False,'reused_existing_copy':True,**evidence}
        require(resume_write or not any(filled),'文案仅部分有内容；为保留已有修改已暂停，未覆盖。')
        uid=uuid.uuid4().hex
        progress(copy_run_id=uid)
        r=self.step(copy_request(uid,expected_product=pid),progress)
        if r.get('status')=='already_saved':
            e=self.erp(pid);url=canonical(e.source());state,prior=route(self.root,pid,url)
            require(state=='completed' and confirmed_copy(prior,pid),'旧文案未核实五项完整提交，停止，不重复写入。')
            expected={k:plain(v) for k,v in prior['expected_fields'].items()}
            require(e.inspect_all()==expected,'旧文案与当前五框内容不一致，未重复填充。')
            return {**prior,'reused_saved_copy':True}
        require(confirmed_copy(r,pid),'文案没有核实五框提交完成：'+str(r.get('error') or r.get('status')))
        return r

def _completed_boundary(previous,limit):
    """Only restore the complete, contiguous prefix persisted by this batch."""
    rows=previous['products'];total=previous.get('list_total');target=previous.get('target_count')
    require(type(total) is int and type(target) is int and target==(total if limit==0 else min(limit,total))
            and 0<len(rows)<=target and previous.get('completed_count')==sum(r.get('status')=='completed' for r in rows),
            '已完成数量与上次批次不一致，未点击。')
    require(not previous.get('resume_navigation_intent') or previous.get('resume_navigation_verified') is True,
            '上一次恢复点击尚未核实，未重复点击。')
    seen=set()
    for i,row in enumerate(rows,1):
        pid=row.get('product_id')
        require(product_id(pid) and pid not in seen and row.get('index')==i and ((row.get('status')=='skipped' and row.get('skip_reason')) or (row.get('status')=='completed'
                and row.get('image') in ('reused','completed') and row.get('copy') in ('reused','completed','preserved'))),
                '历史图片或文案完成记录不完整，未跳过商品。')
        if i==1:require(pid==previous.get('first_product_id'),'首件商品编号与历史记录不一致。')
        else:
            prev=rows[i-2]
            require(prev.get('navigation_verified') is True and prev.get('next_product_id')==pid,
                    '历史商品先后顺序未核实，未切换。')
        seen.add(pid)
    last=rows[-1];arrived=last.get('navigation_verified') is True
    require(previous.get('current_product_id')==last['product_id'] and
            previous.get('current_index') in ((len(rows),len(rows)+1) if arrived else (len(rows),)),
            '中断位置与完成记录不一致，未点击。')
    if arrived:
        nxt=last.get('next_product_id')
        require(last.get('navigation_intent') is True and product_id(nxt) and nxt not in seen and len(rows)<target,
                '已经切换的商品记录不完整，未重复点击。')
    else:
        require(not last.get('navigation_intent') and not last.get('next_product_id'),
                '上次点击结果未核实，未重复点击。')
    return seen,total,target

def completed_product_index(root):
    """Only latest unambiguously completed rows qualify for ID-based skip."""
    from workflow_integrated import read
    base=Path(root)/'data'/'batch_history';latest={}
    if not base.exists():return {}
    for folder in base.iterdir():
        if not folder.is_dir() or folder.is_symlink() or not re.fullmatch(r'[a-f0-9]{32}',folder.name):continue
        files=[folder/'report.json']+sorted(folder.glob('rescan_*.json'))
        for path in files:
            if not path.is_file() or path.is_symlink():continue
            try:report=read(path)
            except (OSError,ValueError,TypeError):continue
            if (not isinstance(report,dict) or report.get('run_id')!=folder.name or report.get('stage')!='batch_workflow'
                or report.get('marketplace_publish_clicked') is not False):continue
            rows=report.get('products')
            if not isinstance(rows,list):continue
            stamp=str(report.get('updated_at') or report.get('finished_at') or report.get('started_at') or '')
            for row in rows:
                if not isinstance(row,dict):continue
                pid=row.get('product_id');status=row.get('status')
                if not product_id(pid) or status not in ('completed','running','stopped'):continue
                # An unresolved row wins an exact timestamp tie. A more recent
                # interrupted task must never be hidden by an older success.
                rank=(stamp,0 if status=='completed' else 1,str(path))
                if pid not in latest or rank>latest[pid][0]:latest[pid]=(rank,dict(row))
    done={}
    for pid,(_,row) in latest.items():
        count=row.get('image_count')
        if (row.get('status')!='completed' or row.get('image') not in ('completed','reused')
            or row.get('copy') not in ('completed','reused','preserved')
            or not isinstance(row.get('image_job_id'),str) or not row.get('image_job_id')
            or type(count) is not int or not 1<=count<=20):continue
        if row.get('copy')!='preserved' and not row.get('copy_run_id'):continue
        done[pid]=row
    return done

def isolated_skip(root,row):
    """Require independent evidence of an isolated job before leaving its row."""
    from pathlib import PureWindowsPath
    pid=row.get('product_id')
    if not root or not product_id(pid) or row.get('status')!='skipped':return False
    if row.get('skip_phase')=='manual' and row.get('skip_reason')=='人工跳过，待复核 '+pid:
        try:
            marker=read(Path(root)/'data'/'manual_holds'/(pid+'.json'))
            return (marker.get('stage')=='manual_release' and marker.get('product_id')==pid
                    and marker.get('status')=='released' and bool(marker.get('backup')))
        except (OSError,ValueError,AttributeError):return False
    if row.get('skip_phase')=='copy' and row.get('image') in ('completed','reused'):
        check={'paste_pending':paste_problem,'invalid_reply':_copy_format_skip,'source_missing':source_problem}.get(row.get('copy'))
        return bool(check and row.get('skip_reason') and check(root,pid,row.get('copy_run_id'))==row['skip_reason'])
    if row.get('skip_phase') not in ('image_history','image_download','image_recheck','image_generate','image_confirm') or row.get('copy')!='pending' or row.get('image')!='pending':return False
    data=Path(root)/'data'
    slot=data/'skipped_products'/pid
    if (data/'pending_image_switch.json').exists():return False
    try:
        saved,=slot.glob('task04a_*.json')
        a=read(saved);why=read(slot/'reason.json')
        if why.get('reason')=='generation_failed' and row.get('skip_phase') in ('image_recheck','image_generate','image_confirm'):
            return bool(why.get('error') and why['error']==row.get('skip_reason') and why['product_id']==pid==a['product_id']
                        and a['stage']=='04A.2' and a['status']=='ready_for_ai'
                        and why['job_id']==PureWindowsPath(a['job_folder']).name)
        n=why['downloaded_count'];total=why['count']
        return (why['reason']=='partial_download' and why['product_id']==pid==a['product_id']
                and why['error']==row.get('skip_reason') and a['status']=='ready_for_ai'
                and a['stage']=='04A.2' and why['job_id']==PureWindowsPath(a['job_folder']).name
                and type(n) is int and type(total) is int and 0<=n<total==a['count'])
    except (KeyError,ValueError,TypeError,OSError):return False

def can_restart_grid(previous,done,limit,root=None):
    if not isinstance(previous,dict) or previous.get('limit')!=limit:return False
    if previous.get('stage')!='batch_workflow' or previous.get('status')!='stopped':return False
    if previous.get('marketplace_publish_clicked') is not False:return False
    if previous.get('resume_navigation_intent') and not previous.get('resume_navigation_verified'):return False
    rows=previous.get('products')
    if not isinstance(rows,list) or not rows or not all(isinstance(x,dict) for x in rows) or sum(x.get('status')=='completed' for x in rows)!=previous.get('completed_count'):return False
    if not all(isinstance(r,dict) and product_id(r.get('product_id')) and r.get('index')==i and (
               (r.get('status')=='completed' and r['product_id'] in done and r.get('image_job_id')==done[r['product_id']].get('image_job_id'))
               or (r.get('status')=='skipped' and r.get('skip_reason') and (r.get('navigation_verified') is True or (i==len(rows) and isolated_skip(root,r)))))
               for i,r in enumerate(rows,1)):return False
    if len({r['product_id'] for r in rows})!=len(rows):return False
    if any(r.get('navigation_verified') is not True or r.get('next_product_id')!=n['product_id']
           for r,n in zip(rows,rows[1:])):return False
    tail=rows[-1]
    return (tail.get('navigation_intent') is True and not tail.get('navigation_verified')
            and not tail.get('next_product_id') and previous.get('current_product_id')==tail['product_id']
            and (previous.get('arrival_pending') is True
                 or ('商品列表出现多个完整红框' in str(previous.get('error')) and (tail.get('status')=='completed' or isolated_skip(root,tail)))
                 or '点击后智赢失去前台，结果待核实' in str(previous.get('error'))
                 or '下一商品红框与刚点击的位置不一致' in str(previous.get('error'))
                 or previous.get('error')=='上次下一商品点击结果未核实，请先核对，不能重复点击。'))

def _list_reconciliation_needed(result,limit):
    # No completed predecessor exists at index one. Discard only stale
    # navigation coordinates. Preserve all per-product side effect records.
    rows=result.get('products') or []
    if (result.get('status')=='stopped' and result.get('phase')=='preflight'
        and result.get('resumed_from') and result.get('completed_count')==0
        and len(rows)==1 and rows[0].get('index')==1
        and rows[0].get('image')==rows[0].get('copy')=='pending'
        and rows[0].get('product_id')==result.get('current_product_id')==result.get('first_product_id')
        and not rows[0].get('navigation_intent') and not result.get('resume_navigation_intent')
        and any(x in str(result.get('error')) for x in (
            '无法确认中断前已完成商品','筛选列表商品总数已变化','当前商品与中断时的缩略图不一致',
            '第一件商品与中断前的图片不一致','当前列表与中断时的商品图片不一致',
            '筛选列表或下一商品位置已变化','当前商品与中断任务不一致'))):
        return True
    if limit!=0 or result.get('status')!='stopped' or result.get('phase') not in ('preflight','locate','next','start'):return False
    message=str(result.get('error') or '')
    patterns=('筛选列表商品总数已变化','商品列表数量变化','当前筛选列表商品总数变化','商品总数已变化','列表位置/数量改变','列表位置或总数改变','筛选列表或下一商品位置已变化',
              '当前商品与中断时的缩略图不一致','当前列表与中断时的商品图片不一致','当前列表与中断时的两张商品图片不一致',
              '核对价格前列表发生变化','查看价格时列表已改变','下一商品与原记录不一致','智赢窗口或列表已改变，未点击',
              '下一排商品变化，未点击','等待期间下一商品或列表变化')
    if not any(x in message for x in patterns):return False
    if result.get('resume_navigation_intent') and result.get('resume_navigation_verified') is not True:return False
    return all(not row.get('navigation_intent') or row.get('navigation_verified') is True for row in result.get('products') or [])

def _run_batch_once(root,uid,limit,*,ops=None,stop=None,emit=lambda r:None,_rescan=0,manual_pid=None,pause_images=False):
    root=Path(root)
    require(isinstance(uid,str) and re.fullmatch(r'[a-f0-9]{32}',uid),'批次编号无效。')
    require(type(limit) is int and limit>=0,'数量必须为全部（0）或正整数。')
    latest=root/'data'/REPORT
    previous=read(latest) if latest.is_file() and not _rescan else None
    if manual_pid:
        require(product_id(manual_pid) and limit==1 and isinstance(previous,dict)
                and previous.get('stage')=='manual_release' and previous.get('selected')==manual_pid,
                '人工选择已变化，未处理。')
    release=previous if isinstance(previous,dict) and previous.get('stage')=='manual_release' else None
    if release:previous=None
    historical_done=completed_product_index(root)
    navigation_block=bool(isinstance(previous,dict) and previous.get('limit')!=limit and previous.get('resume_navigation_intent') and not previous.get('resume_navigation_verified'))
    # A failed restart with a different quantity must not erase the earlier
    # verified pending item. Recovery remains subject to live identity checks.
    if isinstance(previous,dict):
        rows=previous.get('products') or []
        tail=rows[-1] if isinstance(rows,list) and rows and isinstance(rows[-1],dict) else {}
        if (previous.get('limit')!=limit and tail.get('navigation_intent') and not tail.get('navigation_verified')):
            navigation_block=True
        pending_lost=(previous.get('limit')==limit and isinstance(rows,list) and rows and isinstance(rows[-1],dict) and rows[-1].get('status') in ('completed','skipped') and rows[-1].get('navigation_verified') is True
                      and previous.get('current_index')==len(rows)+1)
        if not previous.get('manual_detail') and not navigation_block and (previous.get('limit')!=limit or pending_lost):
            from batch_checkpoint_recovery import candidate
            recovered=candidate(root,previous,limit)
            if recovered is not None:previous=recovered
    folder=root/'data'/'batch_history'/uid;folder.mkdir(parents=True,exist_ok=bool(_rescan))
    if can_restart_grid(previous,historical_done,limit,root):
        write_json(folder/'before_navigation_recovery.json',previous)
    stop=stop or (lambda:(root/'data'/'batch_stop_requests'/(uid+'.request')).exists())
    out={'version':VERSION,'run_id':uid,'stage':'batch_workflow','status':'running','phase':'preflight','limit':limit,'completed_count':0,'products':[],'marketplace_publish_clicked':False,'started_at':now()}
    if manual_pid:out['manual_detail']=manual_pid
    if isinstance(previous,dict) and previous.get('stage')=='batch_workflow' and previous.get('status') in ('stopped','operator_stopped','running') and (previous.get('limit')==limit or navigation_block):
        # Persist the last checkpoint even if preflight or verification fails.
        for key in ('grid_retry_used','products','completed_count','current_product_id','current_index','list_total','target_count','first_product_id','start_navigation_intent','resume_navigation_intent','resume_navigation_verified','resume_navigation_from','resume_navigation_to'):
            if key in previous:out[key]=previous[key]
        if navigation_block:out['requested_limit']=limit;out['limit']=previous['limit']
    # A list-change rescan belongs to the same start. Never retry a failed ID
    # repeatedly in that start, even if a new product has been inserted.
    skipped_this_run={}
    for cycle in range(_rescan):
        old_scan=read(folder/('rescan_'+str(cycle)+'.json'))
        for item in old_scan.get('products',[]):
            if item.get('status')=='skipped':skipped_this_run[item['product_id']]=item
    def update(**values):
        out.update(values,updated_at=now())
        out['completed_count']=sum(r.get('status')=='completed' for r in out['products'])
        out['skipped_ids']=[r['product_id'] for r in out['products'] if r.get('status')=='skipped']
        out['skipped_count']=len(out['skipped_ids'])
        out['copy_review_ids']=[x['product_id'] for x in out['products'] if x.get('copy')=='pending_review']
        if out['status']=='completed' and out['skipped_count']:
            out['detail']='本轮结束，完成 %d 件，跳过 %d 件，详见批次报告。'%(out['completed_count'],out['skipped_count'])
        write_json(folder/'report.json',out);write_json(root/'data'/REPORT,out)
        from product_tasks import remember
        remember(Path(root),out)
        emit(dict(out))
    def progress(**values):
        if values.get('input_proof') and out['products']:
            out['products'][-1]['input_proof']=values['input_proof']
        if values.get('phase')=='image_recheck' and out['products']:
            out['products'][-1]['previous_result_review_started']=True
        update(**values)
    def checkpoint():
        if stop():raise BatchStopped('已请求停止；不再选择或处理新商品。')
    def navigate(row,plan):
        checkpoint()
        pid=row['product_id']
        update(phase='next',navigation_mode='grid',next_product_id=None,arrival_check=None,detail='识别列表布局，核对下一张商品图。')
        def intent():
            actual=getattr(getattr(ops,'navigator',None),'click_plan',None)
            if actual and actual.product_id==pid and actual.target:
                row['click_plan']=asdict(actual)
                row['navigation_mode']=out.get('navigation_mode','grid')
            row['navigation_intent']=True
            update(detail='已记录单次下一商品点击意图，正在等待新商品编号。')
        try:
            for attempt in range(3):
                try:
                    new=ops.advance(pid,plan,seen,intent,stop)
                    break
                except RuntimeError as err:
                    if (str(err)!='滚动前后没有足够的相同商品画面，不能确定下一排。'
                        or attempt==2 or stop() or row.get('navigation_intent')
                        or row.get('status') not in ('completed','skipped')):raise
                    update(detail=f'换行未定位，回找当前商品 {pid}，第 {attempt+1}/2 次复核，不重做图片文案')
                    time.sleep(.65)
                    checkpoint()
                    plan=ops.resume_boundary(out,stop)
                    require(plan is not None and plan.product_id==pid,'当前商品编号未核实，停止换行。')
                    checkpoint()
        except RuntimeError as exc:
            if not (isinstance(ops,NativeOps) and row.get('navigation_intent') and not stop()
                    and any(k in str(exc) for k in ('下一商品红框与刚点击的位置不一致','点击后智赢失去前台，结果待核实'))):raise
            try:landed=ops.navigator.recover_arrival(out,stop)
            except (RuntimeError,ValueError,KeyError,TypeError,OSError):landed=None
            if not landed:raise
            new,ops.navigator.arrival_hash=landed
            row['recovered_by']='unique_grid_target'
        finally:
            check=getattr(getattr(ops,'navigator',None),'arrival_check',None)
            if row.get('navigation_intent') and isinstance(check,dict) and check:
                row['arrival_check']=out['arrival_check']=dict(check)
        require(product_id(new) and new not in seen and new!=pid,'未核实唯一下一商品编号，禁止重复点击。')
        row.update(next_product_id=new,navigation_verified=True)
        arrival=getattr(getattr(ops,'navigator',None),'arrival_hash',None)
        if isinstance(arrival,str):row['arrival_hash']=arrival
        update(next_product_id=new)
        return new
    try:
        update();require(not navigation_block,'上次恢复点击结果未核实；请保持原数量继续核对，不会再次点击。')
        ops=ops or NativeOps(root,folder);ops.preflight()
        if isinstance(ops,NativeOps):
            ops.navigator.stop=stop;ops.navigator.progress=progress
        seen=set();checkpoint();start_index=0
        if manual_pid:
            ops.verify_product(manual_pid);checkpoint();ops.verify_product(manual_pid)
        detached=None if manual_pid else _isolate(root)
        if detached:update(detached_product=detached,detail='旧修图对话变化，已单独保留 '+detached+'，继续当前列表')
        if can_restart_grid(previous,historical_done,limit,root) and isinstance(ops,NativeOps):
            evidence=previous
            # Preflight retries have no click screenshot. Use only an exact matching report.
            if previous.get('phase')=='preflight' and previous['products'][-1].get('click_plan'):
                for path in folder.parent.glob('*/click_grid.png'):
                    try:old=read(path.parent/'report.json')
                    except (ValueError,OSError):continue
                    if (isinstance(old,dict) and old.get('run_id')==path.parent.name
                        and old.get('phase')=='next' and old.get('products')==previous['products']
                        and old.get('list_total')==previous.get('list_total') and old.get('limit')==limit):
                        evidence=old
                        break
            try:arrival=ops.navigator.recover_arrival(evidence,stop)
            except (RuntimeError,ValueError,OSError,KeyError,TypeError):arrival=None
            if isinstance(getattr(ops.navigator,'arrival_check',None),dict):
                out['arrival_check']=dict(ops.navigator.arrival_check)
            if arrival and product_id(arrival[0]) and not stop():
                previous=dict(previous,products=[dict(x) for x in previous['products']])
                previous['products'][-1].update(navigation_verified=True,next_product_id=arrival[0],arrival_hash=arrival[1],recovered_by='unique_grid_target')
                if out.get('arrival_check'):
                    previous['products'][-1]['arrival_check']=dict(out['arrival_check'])
                out['products']=previous['products']
                update(detail='红框与原目标及相邻商品连续两次匹配，继续当前商品 '+arrival[0])
            elif previous['products'][-1].get('click_plan'):
                # A committed click is not a reason to click back through the
                # entire list. Keep the original rows and proof for a read-only retry.
                out.update(arrival_pending=True,resumed_from=evidence['run_id'])
                raise BatchStopped('未能核实上次点击的目标。请保留当前详情和列表布局，点“开始 / 继续全流程”只复核位置。未重复点击，未从头重扫。')
        if can_restart_grid(previous,historical_done,limit,root) and not previous.get('grid_retry_used'):
            # A previous click has no proven destination. Never repeat the
            # stored click or infer the next ID. Rebuild from a fresh first card.
            out['grid_retry_used']=True
            origin=previous['run_id']
            previous=None
            update(products=[],completed_count=0,current_product_id=None,current_index=0,
                   first_product_id=None,start_navigation_intent=None,rescanned_after=origin,
                   detail='上次切换后红框移位，重新定位首件，按商品编号跳过已完成项。')
        resume=bool(isinstance(previous,dict) and previous.get('stage')=='batch_workflow'
                    and previous.get('status') in ('stopped','operator_stopped','running') and previous.get('limit')==limit
                    and previous.get('products'))
        if resume:
            rows=previous['products']
            require(isinstance(rows,list) and rows and all(isinstance(x,dict) for x in rows),'中断进度记录损坏。')
            last=rows[-1]
            require(not last.get('navigation_intent') or last.get('navigation_verified') is True,
                    '上次下一商品点击结果未核实，请先核对，不能重复点击。')
            if last.get('status') in ('completed','skipped'):
                seen,total,target=_completed_boundary(previous,limit)
                start_index=len(rows)
                out['products']=[dict(x) for x in rows]
                update(resumed_from=previous.get('run_id'),phase='next',completed_count=start_index,
                       detail='保留前 '+str(start_index)+' 件，正在核对中断位置')
                if start_index==target:
                    update(status='completed',phase='complete',detail='上次指定的数量已经处理完成。')
                    return out
                plan=ops.resume_boundary(previous,stop)
                checkpoint()
                row=out['products'][-1]
                if row.get('navigation_verified') is True:
                    expected=row['next_product_id']
                else:
                    require(plan is not None and plan.product_id==row['product_id'],'未核实中断位置，未点击。')
                    if not (row.get('plan') or {}).get('target_hash') and getattr(getattr(plan,'selected',None),'y',0)>=0:
                        row['plan']=asdict(plan)
                    expected=navigate(row,plan)
                # The next item has no pending row yet. Append it only once
                # the normal live plan has been acquired. Never replace a done row.
                resume=False
                update(detail='已保留前 '+str(start_index)+' 件，从第 '+str(start_index+1)+' 件继续。')
        if resume:
            require(last.get('status') in ('stopped','running'),'上次停在切换商品阶段，请核对当前商品后再继续。')
            completed=[x for x in rows[:-1] if x.get('status') in ('completed','skipped')]
            require(len(completed)==len(rows)-1 and len({x.get('product_id') for x in completed})==len(completed),
                    '中断进度商品顺序不完整，不能自动续跑。')
            expected=last.get('product_id');total=previous.get('list_total');target=previous.get('target_count')
            # Retain the checkpoint if a read-only verification fails so the
            # next attempt does not silently start at the first product.
            out.update(products=[dict(x) for x in rows],completed_count=previous.get('completed_count',0),
                       current_product_id=expected,current_index=last.get('index'),list_total=total,
                       target_count=target,first_product_id=previous.get('first_product_id'),resumed_from=previous.get('run_id'))
            require(product_id(expected) and type(total) is int and type(target) is int and target==(total if limit==0 else min(limit,total))
                    and last.get('index')==len(completed)+1 and len(completed)<target,'中断任务信息不完整，不能自动续跑。')
            require(hasattr(ops,'resume_current'),'当前版本不支持中断续跑。')
            def restore_intent():
                out['resume_navigation_intent']=True
                update(resume_navigation_intent=True,resume_navigation_verified=False,resume_navigation_from=completed[-1]['product_id'] if completed else None,resume_navigation_to=expected,detail='已记录恢复到上一未完成商品的单次操作')
            if hasattr(ops,'resume_checkpoint'):
                expected,total=ops.resume_checkpoint(expected,total,target,len(completed),last.get('plan'),stop,previous,restore_intent)
                require(expected==last['product_id'] and total==previous['list_total'],'恢复后的商品编号或列表总数不符，未继续。')
                if out.get('resume_navigation_intent'):update(resume_navigation_verified=True)
            else:
                expected,total=ops.resume_current(expected,total,target,len(completed),last.get('plan'),stop)
                require(expected==last['product_id'] and total==previous['list_total'],'恢复后的商品编号或列表总数不符，未继续。')
            seen={x['product_id'] for x in completed};start_index=len(completed)
            # Preserve the pending row until the new live plan is verified.
            out['products']=[dict(x) for x in completed]+[dict(last)]
            update(resumed_from=previous.get('run_id'),completed_count=start_index,phase='start',detail='已核实中断商品，继续原任务',list_total=total,target_count=target,first_product_id=previous.get('first_product_id'))
        elif start_index==0:
            require(not (isinstance(previous,dict) and previous.get('status') in ('stopped','running') and previous.get('start_navigation_intent') and not previous.get('products')),
                    '上次首件定位操作结果未核实，请先检查商品；未再次点击。')
            update(phase='start',detail='自动定位当前筛选列表的首件商品')
            def start_intent(action):update(start_navigation_intent=action,detail='准备单次操作：'+action)
            if manual_pid:
                expected,total=manual_pid,1
                update(detail='按人工选择核对详情编号，仅处理这一件，不点击列表。')
            else:expected,total=ops.start(stop,start_intent,progress)
            require(type(total) is int and total>=0,'未核实筛选列表商品总数。')
            target=total if limit==0 else min(limit,total)
            update(list_total=total,target_count=target,first_product_id=expected)
        if target==0:
            update(status='completed',phase='complete',detail='当前筛选列表为空。')
            return out
        require(product_id(expected),'首件商品编号未核实。')
        for index in range(start_index,target):
            checkpoint();update(phase='locate',current_index=index+1,detail='',elapsed=0)
            plan=DetailOnly(expected) if manual_pid else ops.plan(expected,need_next=index+1<target);pid=plan.product_id
            require(product_id(pid) and (expected is None or expected==pid) and pid not in seen,'商品编号重复或与上一导航结果不一致。')
            seen.add(pid);row={'product_id':pid,'index':index+1,'image':'pending','copy':'pending','status':'running','plan':asdict(plan)}
            restore_image=bool(resume and index==start_index and last.get('image') in ('completed','reused'))
            if restore_image:
                # Persist this evidence even when verification is interrupted again.
                for key in ('image','image_job_id','image_count','image_verification','image_content_verified','image_server_save_verified'):
                    if key in last:row[key]=last[key]
            if resume and index==start_index:out['products'][-1]=row
            else:out['products'].append(row)
            update(current_product_id=pid,job_id=None,image_count=None,copy_run_id=None,input_proof=None,elapsed=0,detail='')
            prior_done=historical_done.get(pid)
            if prior_done and not (manual_pid and release.get('retake')):
                if isinstance(ops,NativeOps):
                    ops.reuse_checkpoint_image(pid,prior_done,progress)
                    row['live_count_checked']=True
                # The user elected to process new products only. Keep existing
                # edits and avoid image generation or copy writes for this ID.
                row.update(image='reused',copy='preserved',
                           image_job_id=prior_done['image_job_id'],image_count=prior_done['image_count'],
                           copy_run_id=prior_done.get('copy_run_id'),skip_reason='previously_completed_product')
                ops.verify_product(pid);row['status']='completed'
                update(phase='verify',completed_count=index+1,detail='该商品此前已完成，保留现有内容并继续。')
                if index+1==target:
                    update(status='completed',phase='complete',detail='当前筛选列表全部完成。' if target==total else '达到本轮指定数量。');break
                if stop():update(status='operator_stopped',phase='complete',detail='当前商品已处理完，未点击下一商品。');break
                expected=navigate(row,plan)
                if stop():update(status='operator_stopped',phase='complete',detail='已切换到新商品，但尚未处理。');break
                continue
            hold=root/'data'/'manual_holds'/(pid+'.json')
            prior_skip=skipped_this_run.get(pid)
            marker=read(hold) if hold.exists() else None
            if marker is not None:
                require(marker.get('stage')=='manual_release' and marker.get('product_id')==pid
                        and marker.get('status')=='released' and marker.get('backup'),'手动跳过记录异常')
                if marker!=release and not prior_skip:
                    ops.verify_product(pid)
                    backup=root/'data'/'navigation_backups'/('retry_manual_'+uuid.uuid4().hex+'.json')
                    backup.parent.mkdir(exist_ok=True,parents=True)
                    require(read(hold)==marker,'手动跳过记录已变化')
                    hold.rename(backup)
                    row['retry_manual']=True
            if prior_skip or (marker and marker==release):
                ops.verify_product(pid)
                row.update(status='skipped',skip_reason='人工跳过，待复核 '+pid,skip_phase='manual')
                if prior_skip:
                    for key in ('skip_reason','skip_phase','image','copy','image_job_id','image_count','copy_run_id'):
                        if key in prior_skip:row[key]=prior_skip[key]
                    row['already_attempted_this_run']=True
                update(detail=row['skip_reason'])
                if index+1==target:
                    update(status='completed',phase='complete');break
                expected=navigate(row,plan)
                continue
            review_path=root/'data'/'copy_review_queue'/(pid+'.json')
            # A queued copy receipt never decides whether the image is complete.
            queued=read(review_path) if review_path.is_file() else None
            if queued is not None:
                require(queued.get('product_id')==pid and queued.get('reason')=='submit_dispatched_unverified'
                        and re.fullmatch('[0-9a-f]{32}',str(queued.get('copy_run_id'))),'文案复核记录不匹配，未操作。')
            reason=None
            if _held(root,pid):
                row['retry_parked']=True
                update(phase='image_history',detail='本轮重新核对跳过商品 '+pid)
            try:
                if restore_image:
                    im=ops.reuse_checkpoint_image(pid,row,progress)
                    require(confirmed_image(im,pid,row.get('image_job_id'),row.get('image_count')),'原图片批次核实失败。')
                else:
                    if manual_pid and release.get('retake') is not None:
                        require(pid==manual_pid==release['selected'] and not release.get('product_id'),'单件重取编号不符。')
                        im=ops.image(pid,progress,retake=release['retake'])
                    else:im=ops.image(pid,progress)
                require(confirmed_image(im,pid),'图片保存未核实。')
                count_only=im.get('status')=='submission_count_accepted' or im.get('current_image_count_only_verified') is True
                row.update(image='reused' if im.get('reused_saved_image') else 'completed',image_job_id=im['job_id'],image_count=im['count'])
                if count_only:row.update(image_verification='count_only',image_content_verified=False,image_server_save_verified=False)
                update(job_id=im['job_id'],image_count=im['count'])
                if queued is not None:
                    rid=queued['copy_run_id']
                    progress(phase='copy',copy_run_id=rid,detail='只读核对已有文案，不重复提交')
                    ops.verify_product(pid)
                    live={}
                    try:
                        check=_copy_review(ops,pid,rid,live=live) if (root/'data'/'copy_history'/rid/'report.json').is_file() else None
                    except (ValueError,OSError,KeyError,TypeError):
                        check=None
                    checkpoint()
                    ops.verify_product(pid)
                    require(read(review_path)==queued,'复核期间任务发生变化，未切换商品。')
                    if not check or check['fields_present']!=5 or check['matched_fields']!=5:
                        row.update(status='skipped',copy='pending_review',copy_review=check or queued,
                                   copy_run_id=rid,skip_phase='copy',skip_reason='图片已核实，文案未全部匹配，保留原记录，未重复提交')
                        update(detail=row['skip_reason'])
                        if index+1==target:
                            update(status='completed',phase='complete');break
                        expected=navigate(row,plan)
                        continue
                    co=dict(stage='amazon_copy',status='preserved_existing_fields',product_id=pid,
                            existing_fields=live,user_policy_preserve_filled=True,live_readbacks=2,
                            write_started=False,submit_intent=False,marketplace_publish=False,
                            backend_receipt_verified=False,reused_existing_copy=True,prior_submit_run_id=rid,
                            reopen_evidence=dict(method='queued_fields_matched',read_only=True))
                else:
                    co=ops.copy(pid,progress)
                require(confirmed_copy(co,pid),'文案五框保存未核实。')
                row.update(copy='preserved' if co.get('reused_existing_copy') else 'reused' if co.get('reused_saved_copy') else 'completed',copy_run_id=co.get('run_id') or co.get('prior_submit_run_id'))
                if co.get('reopen_evidence'):
                    row['copy_verification']=co['reopen_evidence'].get('method')
                    row['copy_server_save_verified']=False
                detail=('图片按数量通过，内容和服务器保存未核实；'+('保留已有文案' if co.get('reused_existing_copy') else '文案已按原流程处理')
                        if count_only else ('保留已有五项文案；本次未独立核实保存回执' if co.get('reused_existing_copy') else '图片及五项文案保存界面均已核实'))
                update(phase='verify',detail=detail,copy_run_id=row['copy_run_id'])
                ops.verify_product(pid)
                row['status']='completed';update(completed_count=index+1)
            except Exception as exc:
                if stop():raise
                if pause_images and row.get('image')=='pending':
                    raise RuntimeError('商品 '+pid+' 图片未核实，已暂停，未自动跳过。'+str(exc)) from exc
                reason=_skip_reason(root,pid,out['phase'],exc)
                if not reason and out['phase']=='copy':
                    reason=source_problem(root,pid,out.get('copy_run_id'))
                    if reason:row.update(copy='source_missing',copy_run_id=out['copy_run_id'])
                    elif row.get('image') in ('completed','reused'):
                        reason=paste_problem(root,pid,out.get('copy_run_id'))
                        if reason:row.update(copy='paste_pending',copy_run_id=out['copy_run_id'])
                if not reason and out['phase']=='copy' and row.get('image') in ('completed','reused') and hasattr(ops,'erp'):
                    reason=_copy_format_skip(root,pid,out.get('copy_run_id'))
                    if reason:row.update(copy='invalid_reply',copy_run_id=out.get('copy_run_id'))
                    review=None if reason else _copy_review(ops,pid,out.get('copy_run_id'))
                    if review:
                        row.update(copy='pending_review',copy_review=review,copy_run_id=review['copy_run_id'])
                        write_json(root/'data'/'copy_review_queue'/(pid+'.json'),review)
                        reason='文案已点提交，保存回执待复核。五框有值 %d/5，匹配 %d/5，不重发、不重提。'%(review['fields_present'],review['matched_fields'])
                if not reason:raise
            if reason:
                ops.verify_product(pid)
                row.update(status='skipped',skip_reason=reason[:600],skip_phase=out['phase'])
                update(detail='跳过 '+pid+' '+reason[:180])
            if index+1==target: update(status='completed',phase='complete',detail='当前筛选列表全部完成。' if target==total else '达到本轮指定数量。');break
            if stop():update(status='operator_stopped',phase='complete',detail='当前商品已处理完，未点击下一商品。');break
            expected=navigate(row,plan)
            if stop():update(status='operator_stopped',phase='complete',detail='已切换到新商品，但尚未处理。');break
    except Exception as e:
        if out['products'] and out['products'][-1]['status']=='running':out['products'][-1]['status']='stopped'
        if out['products'] and out.get('phase')=='next':
            tail=out['products'][-1]
            if tail.get('click_plan') and tail.get('navigation_intent') and not tail.get('navigation_verified'):
                out['arrival_pending']=True
        update(status='stopped',error=str(e)[:1000])
    finally:update(finished_at=now())
    return out

def run_batch(root,uid,limit,*,pause_images=False,ops=None,stop=None,emit=lambda r:None):
    """Rescan a changed all-products list, preserving per-product history.

    Never repeat an uncertain navigation click. A bounded rescan starts from
    the first card so insertions before the previous position are included.
    """
    from core import write_json
    root=Path(root);stop=stop or (lambda:(root/'data'/'batch_stop_requests'/(uid+'.request')).exists())
    for attempt in range(4):
        result=_run_batch_once(root,uid,limit,ops=ops,stop=stop,emit=emit,_rescan=attempt,pause_images=pause_images)
        if not _list_reconciliation_needed(result,limit) or stop():return result
        if attempt==3:
            result['error']='商品列表持续变化，已停止自动重扫；请等待列表稳定后再启动。'
            folder=root/'data'/'batch_history'/uid
            write_json(folder/'report.json',result);write_json(root/'data'/REPORT,result);emit(dict(result))
            return result
        write_json(root/'data'/'batch_history'/uid/('rescan_'+str(attempt)+'.json'),result)
        # Recreate the real navigator: its page/count cache belongs to the old
        # list. Test doubles are intentionally retained for deterministic tests.
        if isinstance(ops,NativeOps):ops=None
    return result

def detached_return(root):
    # An old download report is a locator only. Recheck its archived inputs and results.
    from image_stage import _validated_job
    from erp_return import checked_paths
    from return_handoff import automatic_paths
    from deferred_images import same_preparation
    import hashlib
    data=root/'data';ptr=data/'task04a_result.json'
    if ptr.is_file():
        from image_stage import load_job
        d=read(load_job(root)['job']/'visual_download.json')
    else:d=read(data/'visual_download_result.json')
    pid=d.get('product_id');jid=d.get('job_id');count=d.get('count')
    require(product_id(pid) and type(count) is int and 1<=count<=20 and
            re.fullmatch(r'[0-9]{8}-[0-9]{6}-[a-f0-9]{8}-[a-f0-9]{12}',str(jid)) and
            d.get('status')=='download_file_observed' and d.get('downloaded_count')==count,'没有完整下载记录，未新建或重发。')
    require(not ptr.is_symlink() and not (data/'pending_image_switch.json').exists() and
            (ptr.is_file() or not (data/'deferred_images'/(pid+'.json')).exists()),'存在待切换任务，未覆盖。')
    orig=read(data/'task03e6_run.json')
    require(orig.get('product_id')==pid,'原图归档属于另一商品，请导出详细诊断包。')
    slots=list((data/'skipped_products'/pid).glob('task04a_*.json'))
    if slots and ptr.exists() and len(slots)==1:
        require(same_preparation(read(slots[0]),read(ptr)) and read(slots[0].parent/'reason.json').get('job_id')==jid,'暂存任务不符。')
    require(len(slots)<=1,'存在多份活动或暂存记录，请先核对。')
    options=[ptr] if ptr.exists() else slots or list((data/'integrated_runs').glob('*/task04a_result.json'))
    found=[]
    for path in options:
        if path.is_symlink() or path.parent.is_symlink():continue
        try:a=read(path)
        except (ValueError,OSError):continue
        if isinstance(a,dict) and a.get('product_id')==pid and Path(str(a.get('job_folder'))).name==jid:found.append(a)
    require(found and all(same_preparation(found[0],x) for x in found),'没有找到一致的商品 '+pid+' 任务备份，请保留归档并导出诊断包。')
    a=found[0];ctx=_validated_job(root,a,orig,read(data/'config.json'),active=True)
    j=ctx['job']
    require(j.name==jid and ctx['count']==count and not (j/'erp_submit.json').exists()
            and not (j/'manual_image_check.json').exists(),'此批已核对或存在提交记录，请勿重复上传。')
    if slots:
        why=read(slots[0].parent/'reason.json')
        require(why.get('job_id')==jid and why.get('product_id')==pid,'暂存任务不符。')
    ret=read(j/'erp_return'/'return.json')
    require(ret.get('status') in ('prepared','stopped_before_dispatch') and ret.get('upload_dispatched') is False
            and ret.get('erp_modified') is False and ret.get('save_clicked') is False,'上传或保存状态不明，不能重复操作。')
    paths=checked_paths(ctx,ret)
    require([hashlib.sha256(p.read_bytes()).digest() for p in paths]==
            [hashlib.sha256(p.read_bytes()).digest() for p in automatic_paths(ctx,d)],'回填目录与下载图片不一致。')
    return ctx,a,ret,slots

def restore_return(root,snapshot,ops,manual):
    from image_stage import JobLock
    from erp_return import publish
    ctx,a,ret,slots=snapshot
    data=root/'data';j=ctx['job'];pid=ctx['product_id'];ptr=data/'task04a_result.json'
    report=read(data/REPORT) if (data/REPORT).exists() else None
    ops.verify_product(pid)
    require(detached_return(root)==snapshot,'图片任务已变化，请重新核对。')
    if manual:
        manual_image_check(root,report,ctx,ops,detached=True)
    else:
        with JobLock(ctx):
            require(not ret.get('filename_verified') and not ret.get('retry_after_check'),'已尝试恢复或已填写文件，请手动核对保存，避免重复上传。')
            ops.verify_photo_total(pid,ctx['count'],original_only=True)
            ops.verify_product(pid)
            require((read(data/REPORT) if (data/REPORT).exists() else None)==report and detached_return(root)==snapshot,'核对期间任务发生变化。')
            backup=data/'image_action_history'/uuid.uuid4().hex
            backup.mkdir(parents=True)
            write_json(backup/'before.json',dict(prepare=a,previous_return=ret,checkpoint=report))
            require(read(backup/'before.json')['previous_return']==ret,'备份核对失败。')
            if slots:slots[0].rename(backup/slots[0].name)
            if not ptr.exists():write_json(ptr,a)
            require(read(ptr)==a,'恢复后任务不一致。')
            clean={k:v for k,v in ret.items() if k not in ('add_slot_click_intent','add_slot_clicked','dialog_hwnd','filename_verified','add_slot_hwnd','add_click_point','add_click_method')}
            publish(ctx,dict(clean,retry_after_check=True,error=''))
    if manual and slots:
        slots[0].rename(slots[0].with_name('checked_'+slots[0].name))

def manual_image_check(root,report,ctx,ops,*,detached=False):
    from image_stage import JobLock,load_job
    from erp_return import checked_paths
    j=ctx['job'];pid=ctx['product_id'];n=ctx['count']
    receipt=j/'manual_image_check.json'
    with JobLock(ctx):
        download=read(j/'visual_download.json')
        ret=read(j/'erp_return'/'return.json')
        require(all(x.get('job_id')==j.name and x.get('product_id')==pid and x.get('count')==n for x in (download,ret))
                and download.get('status')=='download_file_observed' and download.get('downloaded_count')==n
                and ret.get('status') in ('prepared','stopped_before_dispatch','dispatch_intent','dispatched_unverified','addition_count_observed','existing_additions_observed')
                and not (j/'erp_submit.json').exists(),'没有匹配的已下载回填任务，或已有提交记录。未改动。')
        checked_paths(ctx,ret)
        ops.verify_photo_total(pid,n)
        ops.verify_product(pid)
        require((read(root/'data'/REPORT) if (root/'data'/REPORT).exists() else None)==report and (detached_return(root)[0]==ctx if detached else load_job(root)['job']==j) and read(j/'erp_return'/'return.json')==ret
                and not (j/'erp_submit.json').exists() and not receipt.is_symlink(),'核对期间商品或断点发生变化。')
        if not receipt.exists():
            write_json(receipt,dict(stage='manual_image_check',status='manual_count_checked',operator_confirmed=True,
                product_id=pid,job_id=j.name,count=n,observed_image_count=2*n,samples=2,save_clicked=False,
                backend_receipt_verified=False,image_content_verified=False,finished_at=now()))
        require(confirmed_image(read(receipt),pid,j.name,n),'人工核对记录异常，请检查归档。')

def handle_blocker(root,uid,action,parent,limit,ops=None):
    """Called with the batch lock. Keep the parent navigation checkpoint intact."""
    root=Path(root);data=root/'data'
    require(re.fullmatch('[a-f0-9]{32}',uid) and re.fullmatch('[a-f0-9]{32}',parent)
            and action in ('park','recover','unsent','manual_saved'),'操作参数无效。')
    folder=data/'image_action_history'/uid;folder.mkdir(parents=True)
    result=dict(stage='image_blocker',run_id=uid,parent=parent,action=action,status='running',started_at=now())
    def progress(**values):
        result.update(values);write_json(folder/'report.json',result)
    try:
        report=read(data/REPORT)
        require(report.get('run_id')==parent and report.get('limit')==limit and type(limit) is int
                and limit>=0 and blocked_pair(report),'断点或数量已变化，请刷新状态。')
        old,cur=blocked_pair(report)
        progress(product_id=old,current_product_id=cur,detail='核对旧商品和智赢当前编号')
        ctx=blocking_context(root,report)
        ops=ops or NativeOps(root,folder)
        if action!='manual_saved':ops.preflight()
        target=old if action in ('recover','manual_saved') else cur
        try:ops.verify_product(target)
        except Exception as exc:
            raise BatchStopped('请先在智赢打开商品 '+target+'，关闭弹窗后再试。未切换任务。'+str(exc)) from exc
        require(ctx==blocking_context(root,report),'旧批次已变化，未操作。')
        if action=='manual_saved':
            manual_image_check(root,report,ctx,ops)
            progress(detail='旧商品 '+old+' 已按人工保存确认核对 '+str(ctx['count']*2)+' 张，未重复上传。请切回 '+cur+' 后点开始 / 继续全流程。')
        elif action in ('park','unsent'):
            path=park_blocker(root,report,ctx,unsent=action=='unsent')
            progress(backup=str(path),detail='已暂存 '+old+'，即将从 '+cur+' 继续')
        else:
            job=ctx['job'].name
            try:history=image_history(root,old,allow_current_sent=True,allow_current_unsent=True)
            except BatchStopped as exc:
                raise BatchStopped('旧商品 '+old+' 暂无可安全恢复的步骤。'+blocker_note(ctx)+
                        ' 如要继续本批，请在智赢切回 '+cur+'，点“暂存旧任务并继续”。') from exc
            require(history and history.get('job_id')==job,'旧批次不唯一或没有可续接步骤，未重发。')
            im=ops.image(old,progress,recover_job=job)
            require(confirmed_image(im,old,job,ctx['count']),'尚未核实旧商品保存结果。')
            progress(detail='旧商品 '+old+' 图片已核实，请在智赢切回 '+cur+' 后点开始 / 继续全流程。')
        progress(status='completed',finished_at=now())
        if action in ('recover','manual_saved'):write_json(data/'image_action_history'/(parent+'_resolved.json'),result)
    except Exception as exc:
        progress(status='stopped',finished_at=now(),error=str(exc)[:750])
    return result

def main():
    from workbench_visibility import InstanceLock
    if os.name=='nt':
        import ctypes
        try:ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:pass
    p=argparse.ArgumentParser();p.add_argument('--run-id',required=True);p.add_argument('--limit',required=True,type=int);p.add_argument('--detail')
    p.add_argument('--copy-after',nargs=2)
    p.add_argument('--pause-images',action='store_true')
    p.add_argument('--blocker',choices=('park','recover','unsent','manual_saved'));p.add_argument('--parent');a=p.parse_args()
    try:
        with InstanceLock(ROOT/'data'/'workbench_batch.lock'):
            if a.copy_after:
                from product_tasks import copy_after
                require(not a.blocker and not a.detail and a.limit==1,'文案续接仅限当前单件')
                return 0 if copy_after(ROOT,a.run_id,*a.copy_after)['status']=='completed' else 2
            if a.blocker:
                require(not a.detail and a.parent,'不可与单件处理同时运行。')
                action=handle_blocker(ROOT,a.run_id,a.blocker,a.parent,a.limit)
                if action['status']!='completed':return 2
                if a.blocker in ('recover','manual_saved'):return 0
            r=_run_batch_once(ROOT,a.run_id,1,manual_pid=a.detail,pause_images=a.pause_images) if a.detail else run_batch(ROOT,a.run_id,a.limit,pause_images=a.pause_images)
        return 0 if r['status'] in ('completed','visible_boundary','operator_stopped') else 2
    except Exception as e:
        print(str(e),file=sys.stderr);return 2

if __name__=='__main__':sys.exit(main())
