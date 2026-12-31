"""One shared worker launcher for standalone buttons and continuous processing.

This is orchestration only. The original scripts own UI, image, copy, retry
and durable mutation checks. Do not reimplement their business operations here.
"""
from dataclasses import dataclass
from pathlib import Path
import os,re,subprocess,time
from workflow_integrated import read,fingerprint

class StepStopped(RuntimeError):pass

@dataclass(frozen=True)
class Request:
    name:str
    script:str
    args:tuple
    report:str
    timeout:int
    expected:tuple
    run_id:str=None
    watch:str=None
    copy:bool=False

    def matches(self,r):
        if not isinstance(r,dict):return False
        if any(r.get(k)!=v for k,v in self.expected):return False
        if self.run_id is None:return True
        return r.get('run_id')==self.run_id or (self.copy and r.get('resume_run_id')==self.run_id)

    def command(self,root):
        root=Path(root)
        return [str(root/'.venv'/'Scripts'/'python.exe'),'-X','utf8','-u','-B',str(root/self.script),*self.args]

# All normal/recovery image launches use these existing script entry points.
IMAGE_WORKERS={
    'image_send':('auto_draft.py','auto_draft_result.json',480,'send_dispatched_unverified'),
    'image_generate':('generation_watch.py','generation_result.json',1260,'completion_observed'),
    'image_download':('visual_download.py','visual_download_result.json',None,'download_file_observed'),
    'image_return':('erp_return.py','erp_return_result.json',300,'addition_count_observed'),
    'image_submit':('erp_submit.py','erp_submit_result.json',300,'submission_ui_completed'),
    'image_verify_saved':('erp_submit.py','image_saved_recovery_result.json',180,'submission_ui_completed'),
}
IMAGE_ORDER=tuple(IMAGE_WORKERS)

def image_ref(ctx,run_id=None):
    """Build a reference from the validated archived job, not a global report."""
    return {'job_id':ctx['job'].name,'product_id':ctx['product_id'],'count':ctx['count'],'platform':ctx['platform'],'run_id':run_id}

def image_request(name,ref,*,resume=False,manual=False):
    script,report,limit,_=IMAGE_WORKERS[name]
    job=ref['job_id'];n=ref['count']
    if not isinstance(job,str) or not job or '/' in job or '\\' in job or not isinstance(n,int) or isinstance(n,bool) or n<1:
        raise StepStopped('图片任务编号或数量异常')
    expected=tuple((k,ref[k]) for k in ('job_id','product_id','count','platform'))
    args=['--job',job];uid=None
    if name in IMAGE_ORDER[:3]:
        uid=ref['run_id']
        if not isinstance(uid,str) or not re.fullmatch(r'[a-f0-9]{32}',uid):
            raise StepStopped('图片任务运行编号异常')
        args+=['--run-id',uid]
    if name=='image_send':args+=['--resume-send' if resume else '--auto-send']
    elif name=='image_generate' and resume:args+=['--resume']
    elif name=='image_download' and manual:args+=['--manual']
    elif name=='image_verify_saved':args+=['--verify-saved']
    if limit is None:limit=max(180,110*n+90)
    return Request(name,script,tuple(args),'data/'+report,limit,expected,uid)

def image_status_ok(name,r):
    if name in ('image_submit','image_verify_saved') and r.get('status')=='submission_count_accepted':
        n=r.get('count')
        return (type(n) is int and n>0 and r.get('count_only_policy')=='twice_original_count'
                and r.get('count_only_accepted') is True and r.get('original_image_count')==n
                and r.get('observed_image_count')==2*n and r.get('submit_intent') is True
                and r.get('save_clicked') is True and r.get('backend_receipt_verified') is False)
    return r.get('status')==IMAGE_WORKERS[name][3]

def image_step_ok(name,r):
    """One transition criterion used by both controllers; identity is checked by Request."""
    if not image_status_ok(name,r):return False
    if name=='image_send':
        if r.get('send_dispatched') is not True:return False
        if not r.get('fixed_chat_id'):return True
        if r.get('send_origin')=='external_result_verified':
            return r.get('program_clicked_send') is False and len(r.get('external_turn_checks',[]))==2
        proof=r.get('input_proof') or {}
        return (r.get('paste_dispatched') is True and r.get('prompt_paste_dispatched') is True
                and r.get('send_intent') is True and r.get('phase')=='await_generation'
                and proof.get('full_text_matched') is True and proof.get('run_id')==r.get('run_id')
                and proof.get('image_turn_token')==r.get('image_turn_token') and r.get('image_turn_token') is not None
                and type(r.get('count')) is int and r['count']>0
                and proof.get('clipboard_count')==proof.get('preview_count')==proof.get('send_count')==r['count'])
    if name=='image_download':return r.get('downloaded_count')==r.get('count') and isinstance(r.get('count'),int)
    return True

def copy_request(run_id,mode='',expected_product=None):
    if not isinstance(run_id,str) or not re.fullmatch(r'[a-f0-9]{32}',run_id):raise StepStopped('文案运行编号无效')
    if mode not in ('','source','test','resume','recover','supplement') or (mode and expected_product is not None):raise StepStopped('文案运行模式无效')
    args=[run_id]
    if mode:args.append(mode)
    if expected_product is not None:
        if not isinstance(expected_product,str) or not re.fullmatch(r'[0-9]{9}',expected_product):raise StepStopped('目标商品编号无效')
        args+=['--expected-product',expected_product]
    history='amazon_source_history' if mode=='source' else 'copy_test_history' if mode=='test' else 'copy_history'
    folder=f'data/{history}/{run_id}'
    expected=() if expected_product is None else (('product_id',expected_product),)
    return Request('copy','amazon_copy_flow.py',tuple(args),folder+'/completion.json',780,expected,run_id,folder+'/report.json',True)

def progress_key(r):
    return tuple(r.get(k) for k in ('phase','status','preview_count','preview_clear','downloaded_count','draft_step','current_erp_field','wait_seconds','erp_field_state','task_route'))+tuple(
        (r.get(k) or {}).get(v) for k,v in (('browser_source_diagnostics','bridge_phase'),('browser_source_diagnostics','available_sections'),('doubao_reply_diagnostics','state'),('save_diagnostics','state')))

def run_request(root,request,*,log_dir=None,progress=lambda r,elapsed:None,require_zero=False):
    """Run exactly once, follow only matching fresh reports, never re-dispatch.
    Normal UI may display a valid failure report; batch also requires exit 0.
    """
    root=Path(root);path=root/request.report;watch=root/(request.watch or request.report)
    from image_dom import check_batch_abort
    check_batch_abort()
    before=fingerprint(path);watch_before=fingerprint(watch)
    folder=Path(log_dir) if log_dir is not None else root/'data'/'worker_logs'
    folder.mkdir(parents=True,exist_ok=True)
    logfile=folder/(str(time.time_ns())+'_'+request.script+'.log')
    start=time.monotonic();last=None;heartbeat=-10;last_report={}
    with logfile.open('w',encoding='utf-8') as f:
        proc=subprocess.Popen(request.command(root),cwd=root,stdout=f,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            while proc.poll() is None:
                elapsed=round(time.monotonic()-start)
                if elapsed>request.timeout:
                    proc.kill();proc.wait()
                    raise StepStopped(request.script+' 超时；操作可能已经发出，禁止重发。日志：'+logfile.name)
                try:
                    stamp=fingerprint(watch)
                    if stamp is not None and stamp!=watch_before:
                        r=read(watch)
                        if request.matches(r):
                            key=progress_key(r);last_report=r
                            if key!=last:progress(r,elapsed);last=key;heartbeat=elapsed
                except (OSError,ValueError):pass
                if elapsed-heartbeat>=5:progress(last_report,elapsed);heartbeat=elapsed
                time.sleep(.7)
            code=proc.returncode
        finally:
            # If local logging/progress fails, do not leave a child doing UI
            # actions after the dashboard allows a new operation.
            if proc.poll() is None:
                try:proc.wait(timeout=max(1,request.timeout-(time.monotonic()-start)))
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
    stamp=fingerprint(path)
    if stamp is None or stamp==before:raise StepStopped(request.script+' 未生成本次报告；请查看日志 '+logfile.name)
    r=read(path)
    if not request.matches(r):
        # Failed workers may only record the job/run ID; show their error but
        # never turn such an incomplete record into a successful result.
        raise StepStopped(request.script+' 报告身份未核实：'+str(r.get('error') or r.get('status') or '不属于本任务')[:600])
    # An apparent success with a failed process is not permission to continue.
    success=(image_status_ok(request.name,r) if request.name in IMAGE_WORKERS else r.get('status') in ('submission_ui_completed','already_saved','copy_test_passed','amazon_source_saved'))
    if code!=0 and (require_zero or success):raise StepStopped(request.script+' 停止：'+str(r.get('error') or r.get('send_error') or r.get('status') or code))
    return r
