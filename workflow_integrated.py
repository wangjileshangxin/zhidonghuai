"""Orchestrate the tested local stages without submitting data to an AI service."""
import json, os, subprocess, sys, uuid, hashlib, time, re
from datetime import datetime, timezone
from pathlib import Path
from core import write_json
from adaptive_wait import ARCHIVE_TIMEOUT
ROOT=Path(__file__).resolve().parent
VERSION='V0.37B'
STAGES=(('archive','03E.6 原图获取与归档','task03_start.py','task03e6_run.json'),('prepare','04A.2 修图任务准备','task04a.py','task04a_result.json'),('browser','04B.8.6 AI网页就绪检测','task04b86.py','task04b86_result.json'))

def now():return datetime.now(timezone.utc).isoformat()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def fingerprint(path):
    try:
        p=Path(path); return (p.stat().st_mtime_ns,hashlib.sha256(p.read_bytes()).hexdigest())
    except FileNotFoundError:return None

def latest_report(root=ROOT):
    """Recover a completed mirror only for the exact same run; never guess a new run."""
    data=Path(root)/'data'; current=read(data/'workflow_integrated_result.json')
    uid=current.get('run_id','')
    if current.get('status')!='running' or not isinstance(uid,str) or not re.fullmatch(r'\d{8}-\d{6}-[0-9a-f]{8}',uid):return current
    try:
        saved=read(data/'integrated_runs'/uid/'result.json')
        if saved.get('run_id')==uid and saved.get('started_at')==current.get('started_at') and saved.get('finished_at') and saved.get('status') in ('local_workflow_complete','prepared_only','stopped'):
            return saved
    except (OSError,ValueError):pass
    return current

def initialize_files(root=ROOT):
    root=Path(root); data=root/'data'; data.mkdir(exist_ok=True)
    prompts=root/'prompts'; prompts.mkdir(exist_ok=True)
    for name in ('image_prompt.txt','copy_prompt.txt'):
        dst=prompts/name
        if not dst.exists():
            try:
                with dst.open('xb') as out:out.write((root/'default_prompts'/name).read_bytes())
            except FileExistsError:pass
    for name,value in [('task04_ai_settings.json',{'mode':'doubao','primary':'豆包'}),('task04_browser_settings.json',{'browser':'adspower','exe':''})]:
        try:
            with (data/name).open('x',encoding='utf-8') as out:json.dump(value,out,ensure_ascii=False,indent=2)
        except FileExistsError:pass

def check_result(stage, report, prior=None):
    if stage=='archive':
        if report.get('stage')!='03E.6' or report.get('status')!='complete' or report.get('phase')!='done':raise ValueError('03E.6 原图归档未完成')
    elif stage=='prepare':
        if report.get('stage')!='04A.2' or report.get('status')!='ready_for_ai' or report.get('remote_submitted') is not False:raise ValueError('04A.2 修图任务未通过')
    elif stage=='browser':
        if report.get('stage')!='04B.8.6' or report.get('phase')!='done' or report.get('worker_exit_code')!=0 or not report.get('finished_at') or report.get('remote_submitted') is not False or report.get('action_authorized') is not False or report.get('foreground_verified') is not True:raise ValueError('04B.8.6 网页检测未通过')
        if report.get('status') not in ('visual_ready_unverified','foreground_verified'):raise ValueError('网页检测未完成')
    pid=report.get('product_id'); n=report.get('count')
    if not isinstance(pid,str) or len(pid)!=9 or not pid.isascii() or not pid.isdigit() or type(n)!=int or not 1<=n<=200:raise ValueError('商品编号或图片数量无效')
    if prior and (pid,n)!=(prior.get('product_id'),prior.get('count')):raise ValueError('前后任务商品编号或图片数量不一致，已停止')
    if stage=='browser' and (not prior or prior.get('platform')!=report.get('platform')):raise ValueError('AI平台与任务不一致')
    if stage=='prepare' and prior and report.get('source_folder')!=prior.get('folder'):raise ValueError('修图任务归档目录不一致')
    return report

def run_child(root, script, log_path, expected_pid=None):
    exe=root/'.venv'/'Scripts'/'python.exe'
    if not exe.is_file():raise RuntimeError('未找到 .venv，请先安装依赖')
    with log_path.open('w',encoding='utf-8') as log:
        p=subprocess.Popen([str(exe),'-X','utf8','-u','-B',str(root/script)]+([expected_pid] if expected_pid else []),cwd=root,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if script=='task04b86.py':return p.wait() # own watchdog; do not kill supervisor and orphan browser worker
        limit=ARCHIVE_TIMEOUT if script=='task03_start.py' else 90
        try:return p.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            p.kill();p.wait(timeout=10)
            if script=='task03_start.py':
                try:report=read(root/'data'/'task03e6_run.json')
                except Exception:report={}
                report.update(stage='03E.6',status='watchdog_timeout',error='智赢任务超过总时限，已停止自动化子进程；不会重启智赢或再次点击',timeout_seconds=limit,finished_at=now())
                write_json(root/'data'/'task03e6_run.json',report)
            return 124

def run(root=ROOT, mode='fresh', emit=lambda r:None, runner=run_child, expected_pid=None):
    root=Path(root); initialize_files(root); data=root/'data'
    if mode not in ('fresh','reuse','browser','prepare'):raise ValueError('运行模式无效')
    uid=datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]; folder=data/'integrated_runs'/uid;folder.mkdir(parents=True)
    out={'version':VERSION,'run_id':uid,'started_at':now(),'mode':mode,'status':'running','phase':'startup','steps':{},'remote_submitted':False,'erp_modified':False,'run_folder':str(folder)}
    def publish():
        out['updated_at']=now();write_json(folder/'result.json',out);write_json(data/'workflow_integrated_result.json',out);emit(json.loads(json.dumps(out)))
    lock=(data/'workflow_integrated.lock').open('a+b')
    try:
        lock.seek(0);lock.write(b'0');lock.flush();lock.seek(0)
        if os.name=='nt':
            import msvcrt
            try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:
                out.update(status='stopped',error='已有总控任务运行',finished_at=now());write_json(folder/'result.json',out);emit(out);return out
        publish()
        if runner is run_child and mode!='prepare':
            # Fail before copying/archiving anything when the release is invalid.
            from task04b86 import verify
            out['browser_engine_sha256']=verify(root)
        prior=None
        if mode in ('reuse','browser','prepare'):
            prior=check_result('archive',read(data/'task03e6_run.json'));out['steps']['archive']={'status':'reused','product_id':prior['product_id'],'count':prior['count'],'folder':prior['folder']}
        if mode=='browser':
            prior=check_result('prepare',read(data/'task04a_result.json'),prior);out['steps']['prepare']={'status':'reused','product_id':prior['product_id'],'count':prior['count'],'job_folder':prior['job_folder'],'platform':prior['platform']}
        for key,label,script,report_name in STAGES:
            if key in out['steps']:continue
            if mode=='prepare' and key=='browser':break
            report_path=data/report_name;before=fingerprint(report_path)
            out['phase']=key;out['steps'][key]={'status':'running','started_at':now(),'report':report_name,'log':str(folder/(key+'.log'))};publish()
            args=(root,script,folder/(key+'.log'))
            if key=='archive' and expected_pid is not None:
                if not re.fullmatch('[0-9]{9}',expected_pid):raise ValueError('批次商品编号无效')
                args+=(expected_pid,)
            code=runner(*args);after=fingerprint(report_path)
            if after is None or before==after:raise RuntimeError(label+' 未生成新的报告，请查看运行日志')
            result=read(report_path);write_json(folder/report_name,result)
            if code!=0:raise RuntimeError(label+f' 停止（退出代码 {code}，状态 {result.get("status")}）'+('：'+str(result.get('error')) if result.get('error') else ''))
            prior=check_result(key,result,prior)
            if key=='prepare' and runner is run_child:
                from product_tasks import remember_pair
                remember_pair(Path(root),result,read(data/'task03e6_run.json'))
            out['steps'][key].update(status='complete',result_status=result['status'],product_id=result['product_id'],count=result['count'],finished_at=now())
            for k in ('folder','job_folder','platform','visual_ready','composer_detected','login_verified','elapsed_seconds'):
                if k in result:out['steps'][key][k]=result[k]
            out.update(product_id=result['product_id'],count=result['count']);publish()
        out.update(status='prepared_only' if mode=='prepare' else 'local_workflow_complete',phase='done',product_id=prior['product_id'],count=prior['count'],platform=prior['platform'],page_status=prior['status'],visual_ready=prior.get('visual_ready',False),composer_detected=prior.get('composer_detected',False),login_verified=prior.get('login_verified',False),action_authorized=False)
    except Exception as e:
        out.update(status='stopped',error=str(e))
        if out['phase'] in out['steps']:out['steps'][out['phase']]['status']='stopped'
    finally:
        try:
            if out.get('error')!='已有总控任务运行':
                out['finished_at']=now();publish()
        finally:lock.close()
    return out
