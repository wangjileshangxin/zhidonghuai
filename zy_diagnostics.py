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

FLAGS=set(FLAGS)|{'count_only_accepted','originals_deleted','image_content_verified','backend_receipt_verified'}
NUMBERS=set(NUMBERS)|{'observed_image_count','original_image_count','image_count'}
CODES=set(CODES)|{'count_only_policy','image','copy','image_job_id','copy_run_id'}
CODES.update({'reason','state'})
CODES.update({'expected_kind','actual_kind'})
FLAGS.update({'minor_format_accepted','copy_format_verified'})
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

# Export only structured evidence. Browser credentials, signed URLs, page text,
# prompts, screenshots, client IDs and local paths never enter the package.
from collections import Counter
import time
SOURCES+=('image_saved_recovery.py','generation_watch.py','image_dom.py','visual_download.py','erp_return.py','erp_submit.py',
          'product_steps.py','amazon_dom_extension/images.js','amazon_dom_extension/page-inject.js')
FLAGS.update('add_slot_click_intent add_slot_clicked filename_verified upload_dispatched operator_confirmed source_read_verified copy_tab_ready verified paste_intent paste_verified send_action_started connected background complete lazy visible active discarded fixed_match token_match previous_result_only resume_generation image_upload_possible attachment_count_verified click_intent actual_result_count_verified program_clicked_send'.split())
FLAGS.update({'operator_removed_originals','operator_confirmed','list_format_verified','mismatch_cleared'})
NUMBERS.update('first_difference repair_attempts actual_normalized_chars expected_normalized_chars samples expected_count elapsed_ms connect_ms rejected_clients received_bytes tab_count requested_index width height natural_width natural_height http_status resource_bytes marker_count group_count duration_ms received_count observed_added_count bytes'.split())
CODES.update('copy_idle_evidence draft_step reply_read_method source_method batch_ref extension_version source_kind resource_type fetch_error image_reader method completion_basis completion_evidence copy_run_id clipboard_source source_type visibility error_type'.split())
TIMES='at created_at started_at updated_at finished_at send_intent_at send_dispatched_at'.split()
JID=r'[0-9]{8}-[0-9]{6}-[0-9a-f]{8}-[0-9a-f]{12}'
def stamp(value):
    return hashlib.sha256(str(value).encode()).hexdigest()[:16] if value else None

def detail(r):
    if not isinstance(r,dict):return {}
    out=compact(r)
    for k in TIMES:
        if isinstance(r.get(k),str) and re.fullmatch(r'[0-9T :.Z+\-]{8,40}',r[k]):out[k]=r[k]
    for k in ('checks','observations','attachment_observations','paste_events','focus_events','rebind_checks','gallery_items','fallbacks','viewport_events','slots','elements','products','files'):
        rows=r.get(k)
        if isinstance(rows,list):
            cap=1000 if k=='products' else 500
            out[k]=[detail(x) for x in rows[-cap:] if isinstance(x,dict)]
            if len(rows)>cap:out[k+'_omitted']=len(rows)-cap
    for k in ('doubao_draft_diagnostics','doubao_reply_diagnostics','existing_draft','repair_empty','after_replace','before_paste','after_paste','before_send','empty_recovery','empty_editor','input_proof','metadata','previous_observation','browser_source_diagnostics','turn_proof','diagnostic'):
        if isinstance(r.get(k),dict):out[k]=detail(r[k])
    if isinstance(r.get('steps'),dict):
        out['steps']={k:detail(v) for k,v in r['steps'].items() if k in ('archive','prepare','browser','copy','download')}
    if r.get('image_turn_token'):out['batch_ref']=stamp(r['image_turn_token'])
    if r.get('fixed_chat_id') and r.get('conversation_id'):out['fixed_match']=r['fixed_chat_id']==r['conversation_id']
    for field in ('error','send_error','skip_reason'):
        value=r.get(field)
        if isinstance(value,str) and value:
            out[field+'_ref']=stamp(value)
            out[field+'_signals']=[s for s in ('尚未确认空闲','仍在生成','未粘贴','未发送','OpenClipboard','拒绝访问','未重发','已发送','重新复制','旧批次','旧结果','没有文件','未找到','加载','草稿','扩展','配对','批号','画面','下载','超时','timeout','reply_boundary','images_loading','marker_not_loaded','different_browser_pairing','no_extension_contact','图片数量','手动跳过','人工跳过','保存','已变化','权限','未核实','未通过','失败') if s in value]
    return out

def probe(root,job,result,connected,rejected,start,linked,size):
    # One bounded record per request, independent of mutable generation.json.
    try:
        ref=stamp(job['token'])
        d=Path(root)/'data'/'image_traces'
        if d.is_symlink():return
        d.mkdir(exist_ok=True)
        event=detail(result);event.pop('job_id',None)
        event.update(at=datetime.now().astimezone().isoformat(timespec='milliseconds'),batch_ref=ref,
              connected=connected,rejected_clients=rejected,background=bool(job.get('background')),
              requested_index=job['index'],expected_count=job['count'],received_bytes=size,
              elapsed_ms=round((time.monotonic()-start)*1000),connect_ms=round((linked-start)*1000) if linked is not None else None)
        path=d/(ref+'.jsonl')
        if path.is_symlink():return
        if path.exists() and path.stat().st_size>4*1024*1024:path.replace(d/(ref+'.previous'))
        with path.open('a',encoding='utf8') as f:f.write(json.dumps(event,ensure_ascii=False)+'\n')
    except Exception:pass  # diagnostics cannot stop the business operation

def export(root,target,source=False):
    root=Path(root);data=root/'data';target=Path(target)
    reports={};inventory={};payload={};issues=[];notes=[];timeline=[];jobs={};trace=[]
    def put(name,obj):
        payload[name]=json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False).encode()
    def load(name,p):
        try:
            if p.is_symlink():raise ValueError('link')
            st=p.stat()
            if st.st_size>16*1024*1024:raise ValueError('size')
            r=json.loads(p.read_text(encoding='utf-8-sig'))
            if not isinstance(r,dict):raise TypeError()
            inventory[name]=dict(state='ok',bytes=st.st_size,mtime=datetime.fromtimestamp(st.st_mtime).astimezone().isoformat())
            return r
        except FileNotFoundError:inventory[name]=dict(state='absent')
        except Exception as e:
            inventory[name]=dict(state=type(e).__name__);issues.append(name)
        return {}
    def add(name,p):
        r=load(name,p)
        if r:
            try:reports[name]=detail(r)
            except Exception:issues.append(name);inventory[name]['state']='invalid_fields';return {}
        return r
    for name in ('release_check_result','batch_workflow_result','workflow_integrated_result','task03abc_result','task03e_result','task03e6_run','task04a_result','task04b86_result','batch_paste_result','auto_draft_result','generation_result','visual_download_result','erp_return_result','erp_submit_result','image_saved_recovery_result','image_count_probe','amazon_copy_result','amazon_source_result','auto_return_handoff_result'):
        add(name,data/(name+'.json'))
    if (data/'task02f2_result.json').is_file():
        raw=load('task02f2_result',data/'task02f2_result.json')
        if isinstance(raw,dict):
            def safe_state(x):
                value=x.get('state') if isinstance(x,dict) else None
                return value if isinstance(value,str) and re.fullmatch('[a-z_]{1,48}',value) else 'unknown'
            waits=raw.get('wait_checks')
            if isinstance(waits,list):
                reports['task02f2_result']=dict(check_count=len(waits),last_states=[safe_state(x) for x in waits[-8:]])
    batch=reports.get('batch_workflow_result',{});active=reports.get('task04a_result',{})
    pid=batch.get('current_product_id') or active.get('product_id')
    if not pid and not active:
        ret=reports.get('erp_return_result',{});dl=reports.get('visual_download_result',{})
        if ret.get('job_id') and ret['job_id']==dl.get('job_id') and ret.get('product_id')==dl.get('product_id'):
            pid=dl.get('product_id')
            notes.append('活动任务文件缺失，按下载与回填记录共同指向的商品查找归档，仅供诊断。')
    if not re.fullmatch('[0-9]{9}',str(pid)):pid=None
    uid=batch.get('run_id','')
    if re.fullmatch('[a-f0-9]{32}',uid):
        folder=data/'batch_history'/uid
        add('last_batch',folder/'report.json')
        # Traceback frames and exception classes only. Never include log lines.
        frames=[]
        if folder.is_dir() and not folder.is_symlink():
            for p in sorted(folder.glob('*.log'),reverse=True)[:40]:
                if p.is_symlink() or not re.fullmatch(r'\d+_[a-zA-Z0-9_]+\.py\.log',p.name):continue
                try:
                    with p.open('rb') as f:
                        f.seek(max(0,p.stat().st_size-131072));lines=f.read().decode('utf8','replace')
                    frames.append(dict(worker=p.name,frames=re.findall(r'File "[^"\n]*?([\w]+\.py)", line (\d+), in ([\w<>]+)',lines)[-20:],
                         exceptions=re.findall(r'(?m)^([A-Za-z_][\w.]*(?:Error|Exception|Stopped)):',lines)[-5:]))
                except OSError:issues.append('worker_log')
        put('worker_frames.json',frames)
    jid=batch.get('job_id') or (reports.get('erp_return_result',{}).get('job_id') if not active and not batch.get('current_product_id') and pid else None)
    if not jid and reports.get('auto_draft_result',{}).get('product_id')==pid:jid=reports.get('auto_draft_result',{}).get('job_id')
    cfg=load('config',data/'config.json')
    old=batch.get('blocking_product_id');bid=batch.get('blocking_job_id')
    if re.fullmatch(r'[0-9]{9}',str(old)) and re.fullmatch(JID,str(bid)):
        parent=Path(str(cfg.get('output','')))
        if parent.is_absolute():
            folder=parent.resolve()/old/'image_jobs'/bid
            if folder.resolve()==folder:
                for part in ('erp_return/return','manual_image_check','visual_download','erp_submit'):
                    add('blocked_'+part.split('/')[-1],folder/(part+'.json'))
    if pid:
        add('product_progress',data/'product_tasks'/pid/'state.json')
        for label,p in [('manual',data/'manual_holds'/(pid+'.json')),('parked',data/'skipped_products'/pid/'reason.json'),('copy_review',data/'copy_review_queue'/(pid+'.json')),('deferred',data/'deferred_images'/(pid+'.json'))]:
            add(label+'_'+pid,p)
        try:
            parent=Path(cfg['output']).expanduser()
            if not parent.is_absolute():raise ValueError()
            base=parent.resolve()/pid/'image_jobs'
            if base.resolve()!=base or not base.is_dir():raise ValueError()
            dirs=sorted([p for p in base.iterdir() if re.fullmatch(JID,p.name) and p.is_dir() and not p.is_symlink() and p.resolve().parent==base],reverse=True)
            if not jid:
                pointer=load('active_pointer',data/'task04a_result.json')
                if pointer.get('product_id')==pid:jid=Path(pointer.get('job_folder','')).name
            for j in dirs:
                if j.name!=jid and j not in dirs[:8]:continue
                item={'operation_lock':(j/'review_results'/'.operation.lock').exists()}
                jobs[j.name]=item
                for key in ('job','batch_paste_attempt','auto_draft','generation','visual_download','erp_return','erp_submit'):
                    label=j.name+'/'+key
                    raw=load(label,j/('erp_return/return.json' if key=='erp_return' else key+'.json'))
                    if not raw:continue
                    if raw.get('product_id',pid)!=pid or raw.get('job_id',j.name)!=j.name:
                        issues.append(label+' identity');continue
                    item[key]=detail(raw)
                    if j.name==jid:reports['job_'+key]=item[key]
                if j.name==jid:
                    reports['operation_lock']=item['operation_lock']
                    for p in sorted(j.glob('generation_before_review_*.json'),key=lambda p:p.stat().st_mtime,reverse=True)[:6]:
                        if re.fullmatch(r'generation_before_review_[a-f0-9]{32}\.json',p.name):
                            item[p.stem]=detail(load(p.name,p))
                    item['result_file_sizes']=[p.stat().st_size for p in j.glob('scheme_b_result*') if p.is_file() and not p.is_symlink()][:20]
        except Exception as exc:issues.append('archive/'+type(exc).__name__)
    if jid not in jobs:notes.append('未读到当前任务归档。以下全局记录只作参考。')
    for key,r in reports.items():
        if not isinstance(r,dict):continue
        if (pid and r.get('product_id',pid)!=pid) or (jid and r.get('job_id',jid)!=jid):
            inventory.setdefault(key,{})['scope']='other_job';continue
        for t in TIMES:
            if t in r:timeline.append(dict(time=r[t],report=key,event=t,status=r.get('status')))
    current=jobs.get(jid,{})
    gen=current.get('generation',{})
    draft=current.get('auto_draft',{})
    if not gen and jid and reports.get('generation_result',{}).get('job_id')==jid:gen=reports['generation_result']
    ref=gen.get('batch_ref') or draft.get('batch_ref')
    if ref:
        for suffix in ('.previous','.jsonl'):
            p=data/'image_traces'/(ref+suffix)
            if not p.is_file() or p.is_symlink() or p.parent.is_symlink():continue
            try:
                with p.open('rb') as f:
                    f.seek(max(0,p.stat().st_size-5000000))
                    for line in f:
                        try:
                            x=json.loads(line)
                            if x.get('batch_ref')==ref:trace.append(detail(x))
                        except Exception:issues.append('trace_line')
            except OSError:issues.append('trace_file')
    checks=gen.get('checks') or gen.get('observations') or []
    counts=Counter(x.get('status') or x.get('image_extension') or x.get('state') or 'unknown' for x in checks)
    if draft.get('send_dispatched') and not gen.get('current_turn_verified'):notes.append('已记录发送动作，未确认豆包已生成本批结果。')
    if draft.get('batch_ref') and gen.get('batch_ref') and draft['batch_ref']!=gen['batch_ref']:notes.append('发送与生成记录的批号不一致。')
    if not trace:notes.append('没有本批扩展逐次记录。升级前未采集的现场状态无法补回。')
    last=next((x for x in reversed(trace or checks) if x.get('load_reason')),None)
    if last:notes.append('最近一次加载异常：第 %s 张，%s，图层 %s，已就绪 %s。'%(last.get('slot'),last['load_reason'],last.get('layers'),last.get('ready_layers')))
    elif counts['images_loading']:notes.append('已有加载等待记录，但缺少具体图层证据，不能确定是懒加载还是资源损坏。')
    if any(x.get('scope')=='other_job' for x in inventory.values()):notes.append('存在其他任务的全局报告，已在清单标记 other_job，不纳入当前时间线。')
    manifest=load('manifest',root/'release_manifest.json').get('files',{})
    integrity={}
    for name in SOURCES+('amazon_dom_extension/manifest.json','amazon_dom_extension/worker.js'):
        try:
            f=root/name
            if f.is_symlink() or f.stat().st_size>3000000:raise ValueError()
            raw=f.read_bytes();ok=hashlib.sha256(raw).hexdigest()==manifest.get(name)
            integrity[name]=ok
            if source and ok and name in SOURCES:payload['source/'+name]=raw
            if not ok:issues.append(name)
        except Exception:issues.append(name)
    local=load('extension_manifest',root/'amazon_dom_extension/manifest.json')
    browser=load('browser_selection',data/'task04_browser_settings.json').get('browser','edge')
    env=dict(disk_extension=detail(local).get('version'),browser=browser if browser in ('edge','chrome','firefox','adspower','default') else 'unknown',
             edge_pair_file=(data/'amazon_dom_client_edge.json').is_file(),other_pair_file=(data/'amazon_dom_client.json').is_file(),integrity=integrity)
    summary=dict(version='V1.12.59',schema=2,created=datetime.now().astimezone().isoformat(),product_id=pid,job_id=jid,
                 reports=reports,check_counts=dict(counts),notes=notes,omitted=sorted(set(issues)),source_files=[k for k in payload if k.startswith('source/')],trace_count=len(trace))
    put('diagnosis.json',summary);put('reports_inventory.json',inventory);put('environment.json',env)
    put('image_jobs.json',jobs);put('timeline.json',sorted(timeline,key=lambda x:x['time']));put('browser_trace.json',trace)
    text=['智赢工作台诊断 V1.12.59','商品 '+str(pid)+'   任务 '+str(jid),'批次阶段 '+str(batch.get('phase'))+'   状态 '+str(batch.get('status')),
          '生成核对 '+str(dict(counts)),'扩展采样 %d 次'%len(trace),'磁盘扩展 '+str(env['disk_extension'])+'   最近响应版本 '+str(trace[-1].get('extension_version') if trace else '未知'),
          *notes,'未读取或校验异常 %d 项，详见 diagnosis.json 和 reports_inventory.json。'%len(summary['omitted']),
          'image_jobs.json 为当前商品任务历史。browser_trace.json 中 requested_index 从 0 起，-1 为整批核对，slot 从 1 起。']
    payload['00_诊断摘要.txt']='\n'.join(text).encode('utf-8-sig')
    with zipfile.ZipFile(target,'x',compression=zipfile.ZIP_DEFLATED) as z:
        for name,raw in payload.items():z.writestr(name,raw)
    with zipfile.ZipFile(target) as z:
        if z.testzip() or json.loads(z.read('diagnosis.json'))!=summary:raise ValueError('压缩包校验失败')
    return summary
