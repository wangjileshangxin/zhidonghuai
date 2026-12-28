import json,os,sys,time,re,hashlib,tempfile,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data'
def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))
def digest(p):
    with p.open('rb') as f:
        h=hashlib.sha256()
        for chunk in iter(lambda:f.read(1048576),b''): h.update(chunk)
        return h.hexdigest()
def check(ok,msg):
    if not ok: raise ValueError(msg)
def sync(r,output,base):
    pid=r['product_id']
    check(r['status']=='originals_saved' and re.fullmatch('[0-9]{9}',pid),'商品记录无效')
    src=Path(r['folder']).resolve()
    check(src.parent==(output/pid/'originals').resolve(),'来源目录不匹配')
    entries=r['files']
    check(len(entries)==r['count']>0,'数量不符')
    batch={}
    for i,e in enumerate(entries,1):
        name=e['filename']
        check(re.fullmatch(r'[0-9]+\.(jpg|jpeg|png|webp|bmp|tif|gif)',name,re.I) and e['index']==i,'顺序或文件名异常')
        p=src/name
        check(p.resolve().parent==src and p.stat().st_size==e['bytes'] and digest(p)==e['sha256'],'原图校验失败 '+name)
        batch[e['sha256']]=p
    check(len(batch)==len(entries),'本批存在重复图')
    dst=base/pid
    dst.mkdir(parents=True,exist_ok=True)
    check(dst.resolve().parent==base.resolve(),'目标目录异常')
    sizes={e['bytes'] for e in entries}
    existing={digest(p):p for p in dst.iterdir() if p.is_file() and not p.is_symlink() and p.suffix.lower() in {'.jpg','.jpeg','.png','.webp','.bmp','.tif','.gif'} and p.stat().st_size in sizes}
    result=[]; added=0
    for sha,p in batch.items():
        q=existing.get(sha)
        if q is None:
            q=dst/('zy_'+sha+p.suffix)
            with tempfile.NamedTemporaryFile(dir=dst,suffix='.part',delete=False) as f:
                tmp=Path(f.name)
            try:
                import shutil
                shutil.copyfile(p,tmp)
                check(digest(tmp)==sha,'写入校验失败')
                if os.name=='nt': tmp.rename(q)
                else: os.link(tmp,q)
                added+=1
            finally:
                if tmp.exists(): tmp.unlink()
        check(digest(q)==sha,'目标文件变化')
        result.append(str(q))
    return result,added
def main():
    import msvcrt
    lock=(ROOT/'zy_sync.lock').open('a+b')
    try: msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    except OSError: print('同步窗口已打开'); return
    report=DATA/'task03e_result.json'
    check((DATA/'config.json').is_file(),'请把两个文件放在工作台主目录')
    launch=ROOT/'start_workbench.bat'
    if launch.exists() and '--only' not in sys.argv:
        subprocess.Popen(['cmd.exe','/c',launch.name],cwd=ROOT,creationflags=subprocess.CREATE_NEW_CONSOLE)
    else: print('请按原方法启动工作台。')
    print('原图同步运行中。工作结束后关闭本窗口。')
    last=None; error=None
    while True:
        try:
            if report.exists():
                key=report.read_bytes()
                if key!=last:
                    r=json.loads(key.decode('utf-8-sig'))
                    if r.get('status')=='originals_saved':
                        paths,n=sync(r,Path(read(DATA/'config.json')['output']),Path(r'D:\ZYing\image'))
                        record=dict(product_id=r['product_id'],source=r['folder'],ordered_paths=paths,added=n)
                        with (ROOT/'zy_sync.jsonl').open('a',encoding='utf8') as f:
                            print(json.dumps(record,ensure_ascii=False),file=f)
                        print(r['product_id'],'校验通过',len(paths),'张，新增',n,'张，目录',Path(paths[0]).parent,flush=True)
                    last=key;error=None
        except Exception as ex:
            if str(ex)!=error: error=str(ex); print('同步未完成，将重试',error,flush=True)
            time.sleep(2)
        time.sleep(.4)
if __name__=='__main__': main()
