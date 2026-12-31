"""Minimal, local-only workbench diagnostics. Never include raw user reports."""
from pathlib import Path
import re,json,hashlib,zipfile
from datetime import datetime

SOURCES=('batch_workflow.py','workflow_console.py','auto_draft.py','zy_diagnostics.py',
         'deferred_images.py','batch_paste.py','attachment_check.py','image_stage.py','next_product.py','clipboard_transfer.py','auto_send.py')
FLAGS=set("""busy_seen pending_send_review arrival_pending same_grid target_hash_match paste_dispatched prompt_copied prompt_verified prompt_paste_intent prompt_paste_dispatched
    send_intent send_dispatched program_clicked_send generation_submitted generation_submitted_by_program
    remote_submitted erp_modified return_authorized attachment_preview_verified upload_ui_clear empty_layout
    manual_submission_confirmed current_turn_verified retry_parked navigation_intent navigation_verified
    submit_intent save_clicked ui_completion_observed unsent_confirmed marketplace_publish_clicked""".split())
NUMBERS=set("""slot layers ready_layers index current_index limit count target_count list_total skipped_count completed_count image_count
    clipboard_count expected_attachment_count visible_thumbnail_count preview_count downloaded_count
    observed_saved_image_count loading_thumbnail_count unknown_thumbnail_count verified_file_count""".split())
CODES=set("""load_reason reader layout_reader boundary background_status image_extension state candidate_product_id gate recovered_by run_id version navigation_mode next_product_id job_id image_job_id blocking_job_id stage status phase image copy skip_phase
    attachment_source editor_attachment_state isolated_previous_id isolated_previous_reason clipboard_source clipboard_format reason action product_id current_product_id blocking_product_id""".split())

def compact(r):
    if not isinstance(r,dict):return {}
    out={}
    for k,v in r.items():
        if k in FLAGS and type(v) is bool or k in NUMBERS and type(v) is int:out[k]=v
        if k in CODES and isinstance(v,str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,75}',v):out[k]=v
    check=r.get('arrival_check')
    if isinstance(check,dict):
        safe={k:check[k] for k in ('same_grid','target_hash_match','slot_verified','reference_available','partial_marker','prior_match','target_match','refit') if type(check.get(k)) is bool}
        for name,pattern in [('candidate_product_id',r'[0-9]{9}'),('gate',r'[a-z_]{1,32}'),('slot_mode',r'[a-z_]{1,24}'),('reason',r'[a-z_]{1,32}')]:
            if isinstance(check.get(name),str) and re.fullmatch(pattern,check[name]):safe[name]=check[name]
        for key in ('observed','effective'):
            rect=check.get(key)
            if isinstance(rect,dict):safe[key]={k:rect[k] for k in ('x','y','w','h') if type(rect.get(k)) is int}
        for key in ('offset_y','edge_top','edge_bottom','edge_left','edge_right'):
            if type(check.get(key)) is int:safe[key]=check[key]
        out['arrival_check']=safe
    for k in ('products','attachment_observations','observations','checks'):
        if isinstance(r.get(k),list):out[k]=[compact(x) for x in r[k][-20:] if isinstance(x,dict)]
    if r.get('error') or r.get('send_error'):
        error=str(r.get('error') or r.get('send_error'))
        out['error_categories']=[s for s in ('草稿','上传','剪贴板','缩略图','粘贴','输入框','下载','旧商品','旧图片任务','回传','提交','操作锁','超时','商品编号','对话','未核实','价格','下一排','换行','红框','两次识别','重叠','滚动','商品列表','页码','已改变','窗口','遮挡','重复点击','点击后') if s in error] or ['其他']
    if isinstance(r.get('click_plan'),dict) or isinstance(r.get('plan'),dict):
        layout=r.get('click_plan') or r.get('plan') or {}
        if isinstance(layout,dict):
            for key in ('selected','target'):
                rect=layout.get(key)
                if isinstance(rect,dict):out[key]={k:rect[k] for k in ('x','y','w','h') if type(rect.get(k)) is int}
    return out

def export(root,target,source=False):
    from batch_workflow import blocked_pair,product_id,read
    root=Path(root);data=root/'data'
    reports={};missing=[]
    def add(name,path):
        if not path.is_file():return {}
        try:
            if path.is_symlink() or path.stat().st_size>16*1024*1024:raise ValueError()
            r=read(path)
            if not isinstance(r,dict):raise ValueError()
            reports[name]=compact(r);return r
        except (OSError,ValueError,TypeError):
            missing.append(name);return {}
    for name in ('release_check_result','batch_workflow_result','workflow_integrated_result','task03e6_run','task04a_result',
                 'task04b86_result','batch_paste_result','auto_draft_result','generation_result','visual_download_result'):
        r=add(name,data/(name+'.json'))
        if name=='batch_workflow_result':batch=r
        if name=='task04a_result':active=r
    pair=blocked_pair(batch)
    if pair:reports['batch_workflow_result']['blocking_product_id']=pair[0]
    for pid in set(pair or ())|{batch.get('current_product_id') if product_id(batch.get('current_product_id')) else None}:
        if product_id(pid):
            add('parked_'+pid,data/'skipped_products'/pid/'reason.json')
            add('manual_'+pid,data/'manual_holds'/(pid+'.json'))
    if product_id(active.get('product_id')):
        try:
            job=Path(active['job_folder'])
            parent=Path(read(data/'config.json')['output']).resolve()/active['product_id']/'image_jobs'
            if (job.resolve().parent==parent and not job.is_symlink()
                    and re.fullmatch(r'[0-9]{8}-[0-9]{6}-[0-9a-f]{8}-[0-9a-f]{12}',job.name)):
                for name in ('batch_paste_attempt','auto_draft','generation','visual_download','erp_submit'):
                    add('job_'+name,job/(name+'.json'))
                reports['operation_lock']=(job/'review_results'/'.operation.lock').exists()
        except (KeyError,ValueError,TypeError,OSError):missing.append('job')
    payload={}
    if source:
        manifest=read(root/'release_manifest.json')['files']
        for name in SOURCES:
            f=root/name
            if not f.is_file() or f.is_symlink() or hashlib.sha256(f.read_bytes()).hexdigest()!=manifest.get(name):
                missing.append(name);continue
            payload['source/'+name]=f.read_bytes()
    summary=dict(version='V1.12.39',created=datetime.now().isoformat(timespec='seconds'),reports=reports,
                 omitted=missing,source_files=list(payload))
    payload['diagnosis.json']=json.dumps(summary,ensure_ascii=False,indent=2).encode('utf-8')
    with zipfile.ZipFile(target,'x',compression=zipfile.ZIP_DEFLATED) as z:
        for name,raw in payload.items():z.writestr(name,raw)
    with zipfile.ZipFile(target) as z:
        if z.testzip() or json.loads(z.read('diagnosis.json'))!=summary:raise ValueError('压缩包校验失败')
    return summary
