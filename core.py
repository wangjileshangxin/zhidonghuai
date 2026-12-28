from pathlib import Path
import json, sqlite3, os, tempfile, time
ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data'
URLS = {'豆包':'https://www.doubao.com/chat/', 'ChatGPT':'https://chatgpt.com/'}
DEFAULT = {'exe':'', 'hint':'智赢', 'image_ai':'豆包', 'copy_ai':'ChatGPT', 'download':str(Path.home()/'Downloads'), 'output':str(Path.home()/'ZYing_Output')}

def read_config(path=DATA/'config.json'):
    path=Path(path)
    if not path.exists(): return DEFAULT.copy()
    obj=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(obj,dict): raise ValueError('配置必须为 JSON 对象')
    return {k:str(obj.get(k,v)) for k,v in DEFAULT.items()}

def write_json(path, obj):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    fd, tmp=tempfile.mkstemp(dir=path.parent,suffix='.tmp')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f: json.dump(obj,f,ensure_ascii=False,indent=2)
        for attempt in range(6):
            try:
                os.replace(tmp,path);break
            except PermissionError:
                if attempt==5:raise
                time.sleep(.1*(attempt+1))
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def migrate_confirmed_download_dir(path,preferred=Path(r'D:\浏览器下载'),legacy=Path.home()/'Downloads'):
    """Use the user-confirmed D: path when it exists and the old value is the
    default Downloads folder. Do not overwrite another configured folder."""
    path,preferred,legacy=Path(path),Path(preferred),Path(legacy)
    if not preferred.is_absolute() or not preferred.is_dir():return False
    cfg=json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else DEFAULT.copy()
    if not isinstance(cfg,dict):raise ValueError('配置必须为 JSON 对象')
    if norm(cfg.get('download',DEFAULT['download']))!=norm(legacy):return False
    cfg['download']=str(preferred);write_json(path,cfg);return True

def norm(p): return str(p).replace('\\','/').casefold().rstrip('/')

def choose_windows(windows, exe='', hint='智赢'):
    # Never select the workflow window by its title; backend filters own process.
    if exe.strip(): return [w for w in windows if w.get('exe') and norm(w['exe'])==norm(exe)]
    if not hint.strip(): return []
    return [w for w in windows if hint.casefold() in w.get('title','').casefold()]

def prepare(cfg, root=ROOT):
    root=Path(root); data=root/'data'; data.mkdir(parents=True,exist_ok=True)
    for k in ('image_ai','copy_ai'):
        if cfg[k] not in URLS: raise ValueError('不支持的平台：'+cfg[k])
    if not cfg['download'].strip() or not cfg['output'].strip(): raise ValueError('目录不能为空')
    download=Path(cfg['download']).expanduser(); output=Path(cfg['output']).expanduser()
    if not download.is_absolute() or not output.is_absolute(): raise ValueError('请使用绝对目录路径')
    if not download.is_dir(): raise ValueError('浏览器下载目录不存在，请检查实际浏览器设置')
    if download.resolve()==output.resolve() or download.resolve() in output.resolve().parents or output.resolve() in download.resolve().parents:
        raise ValueError('下载目录和归档目录不能相同或相互包含')
    output.mkdir(parents=True,exist_ok=True)
    for p in (download,output,data):
        with tempfile.NamedTemporaryFile(dir=p): pass
    for name in ('image_prompt.txt','copy_prompt.txt'):
        if not (root/'prompts'/name).read_text(encoding='utf-8-sig').strip(): raise ValueError('提示词为空：'+name)
    with sqlite3.connect(data/'tasks.sqlite3') as db:
        db.execute('CREATE TABLE IF NOT EXISTS tasks (product_id TEXT PRIMARY KEY, status TEXT NOT NULL DEFAULT \'pending\', updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)')
        history=db.execute('SELECT count(*) FROM tasks').fetchone()[0]
    return history
