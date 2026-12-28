"""Versioned supervisor with live reports and hard deadline; read-only AI diagnostic."""
import hashlib,json,os,subprocess,sys,time,traceback,uuid,tempfile
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parent
STAGE='04B.8.6'
ENGINE_FILE='task04b86_engine.py'
DEADLINE=660
HEARTBEAT=.5

def now(): return datetime.now(timezone.utc).isoformat()
def write(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=path.parent,suffix='.tmp')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f: json.dump(obj,f,ensure_ascii=False,indent=2)
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
def read(path):
    try: return json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError): return {}
def verify(root):
    """One release manifest is the sole source of expected hashes."""
    root=Path(root)
    manifest=json.loads((root/'release_manifest.json').read_text(encoding='utf-8'))
    files=manifest['files']
    for n in (ENGINE_FILE,'sunbrowser_templates/doubao_placeholder.png','sunbrowser_templates/doubao_tools.png'):
        expected=files.get(n)
        if not isinstance(expected,str) or len(expected)!=64 or any(c not in '0123456789abcdef' for c in expected):
            raise RuntimeError('04B.8.6 发布清单缺少有效校验值：'+n)
        f=root/n
        if not f.is_file():raise RuntimeError('04B.8.6 缺少文件：'+n)
        actual=hashlib.sha256(f.read_bytes()).hexdigest()
        if actual!=expected:raise RuntimeError('04B.8.6 文件与发布清单不一致：'+n)
    return files[ENGINE_FILE]
def worker(path):
    def progress(phase,snapshot):
        write(path,{'phase':phase,'snapshot':snapshot,'progress_at':now(),'done':False})
        print(phase,flush=True)
    try:
        progress('import_engine',{})
        verify(ROOT)
        import task04b86_engine as engine
        result=engine.check(ROOT,progress=progress)
        if result.get('stage')!=STAGE: raise RuntimeError('引擎版本不一致')
        write(path,{'done':True,'phase':'done','snapshot':result,'progress_at':now()})
        return 0
    except BaseException as e:
        write(path,{'done':True,'phase':'failed','snapshot':{'stage':STAGE,'status':'stopped','error':str(e),'error_type':type(e).__name__,'traceback':traceback.format_exc()},'progress_at':now()})
        return 2

def supervise(proc,worker_path,publish,base,timeout=DEADLINE,interval=HEARTBEAT,clock=time.monotonic,sleep=time.sleep):
    start=clock(); last={}
    while True:
        update=read(worker_path)
        if isinstance(update,dict) and isinstance(update.get('snapshot'),dict): last=update
        snapshot=last.get('snapshot',{}); elapsed=round(clock()-start,1)
        out={**base,**snapshot,'heartbeat_at':now(),'elapsed_seconds':elapsed,'phase':last.get('phase','worker_start'),'progress_at':last.get('progress_at'),'worker_pid':proc.pid,'remote_submitted':False,'action_authorized':False}
        rc=proc.poll()
        if rc is not None:
            # Worker may have written its final snapshot just before exiting.
            fresh=read(worker_path)
            if fresh.get('done') is True and isinstance(fresh.get('snapshot'),dict):
                out.update(fresh['snapshot'],phase=fresh.get('phase','done'),progress_at=fresh.get('progress_at'))
            elif not last.get('done'):
                out.update(status='worker_exited_without_result',phase='worker_exit')
            out.update(finished_at=now(),worker_exit_code=rc,remote_submitted=False,action_authorized=False)
            publish(out); return out
        if elapsed>=timeout:
            proc.kill(); proc.wait(timeout=10)
            out.update(status='watchdog_timeout',phase='timeout',finished_at=now(),worker_exit_code=proc.returncode,timeout_seconds=timeout)
            publish(out); return out
        out['engine_status']=snapshot.get('status'); out['status']='running'; publish(out)
        sleep(interval)

def run(root=ROOT):
    root=Path(root); data=root/'data'; uid=datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]
    base={'stage':STAGE,'run_id':uid,'started_at':now(),'launcher':str(root/'task04b86.py'),'python':sys.executable,'remote_submitted':False,'action_authorized':False,'status':'starting'}
    folder=data/'history04b86'/uid; folder.mkdir(parents=True,exist_ok=False)
    def publish(out):
        for p in (folder/'result.json',data/'task04b86_result.json',data/'task04b_result.json'): write(p,out)
    proc=None; lock=None
    try:
        # Serialize 04B.8.6 runs. Earlier versions should be closed before launch.
        lock=(data/'task04b85.lock').open('a+b'); lock.seek(0); lock.write(b'0'); lock.flush(); lock.seek(0)
        if os.name=='nt':
            import msvcrt
            try: msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:
                write(folder/'result.json',{**base,'status':'another_run_active','finished_at':now()}); print('Another 04B.8.6 run is active',flush=True); return 2
        publish(base); engine_sha=verify(root)
        (data/'task04b_page.png').unlink(missing_ok=True)
        base['engine_sha256']=engine_sha
        with (folder/'worker.log').open('w',encoding='utf-8') as log:
            proc=subprocess.Popen([sys.executable,'-X','utf8','-B',str(root/'task04b86.py'),'--worker',str(folder/'worker.json')],cwd=root,stdout=log,stderr=subprocess.STDOUT)
            out=supervise(proc,folder/'worker.json',publish,base)
        print(STAGE,out['status'],uid,flush=True)
        return 0 if out['status'] in ('foreground_verified','visual_ready_unverified') else 2
    except BaseException as e:
        if proc is not None and proc.poll() is None:
            proc.kill(); proc.wait(timeout=10)
        publish({**base,'status':'stopped','error':str(e),'error_type':type(e).__name__,'finished_at':now()})
        print(STAGE,type(e).__name__,flush=True); return 2
    finally:
        if lock is not None: lock.close()
if __name__=='__main__':
    sys.exit(worker(Path(sys.argv[2])) if len(sys.argv)==3 and sys.argv[1]=='--worker' else run())
