"""Select a local installed browser; no profile changes, shell or remote submission."""
import json, os, subprocess, webbrowser
from pathlib import Path
ROOT=Path(__file__).resolve().parent
EXES={'edge':'msedge.exe','chrome':'chrome.exe','firefox':'firefox.exe'}
LABELS={'edge':'Microsoft Edge','chrome':'Google Chrome','firefox':'Mozilla Firefox','default':'系统默认浏览器','adspower':'AdsPower / SunBrowser（已打开环境）'}
DIRS={'edge':('Microsoft','Edge','Application'),'chrome':('Google','Chrome','Application'),'firefox':('Mozilla Firefox',)}

def normalize_browser(cfg):
    if not isinstance(cfg,dict) or cfg.get('browser') not in LABELS: raise ValueError('浏览器设置无效')
    browser=cfg['browser']; path=cfg.get('exe','')
    if not isinstance(path,str): raise ValueError('浏览器路径无效')
    path=path.strip()
    if browser=='default': path=''
    return {'browser':browser,'exe':path}

def load_browser(root=ROOT):
    p=Path(root)/'data'/'task04_browser_settings.json'
    return normalize_browser(json.loads(p.read_text(encoding='utf-8-sig')) if p.exists() else {'browser':'edge','exe':''})

def save_browser(root,cfg):
    from task04a import write
    cfg=normalize_browser(cfg)
    if cfg['browser']!='default': resolve_browser(cfg)
    data=Path(root)/'data'
    active=data/'task04_browser_settings.json'
    if active.exists():
        previous=load_browser(root)
        if previous['browser']!=cfg['browser']:
            write(data/('browser_previous_'+previous['browser']+'.json'),previous)
    write(active,cfg)
    return cfg

def registry_paths(exe):
    try: import winreg
    except ImportError: return
    for hive in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
        for flag in (0,winreg.KEY_WOW64_64KEY,winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive,r'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths'+'\\'+exe,0,winreg.KEY_READ|flag) as k:
                    yield os.path.expandvars(winreg.QueryValueEx(k,'')[0].strip('"'))
            except (OSError,TypeError,AttributeError): pass

def resolve_browser(cfg):
    cfg=normalize_browser(cfg); b=cfg['browser']
    if b=='default': return None
    if b=='adspower':
        if not cfg['exe']: return None
        p=Path(cfg['exe']).expanduser()
        if p.is_absolute() and p.suffix.casefold()=='.exe' and p.is_file(): return p.resolve()
        raise FileNotFoundError('指定的 SunBrowser EXE 不存在，请选择真实运行的浏览器程序，不是 AdsPower 管理器。')
    exe=EXES[b]
    if cfg['exe']: candidates=[cfg['exe']]
    else:
        candidates=list(registry_paths(exe))
        for env in ('ProgramFiles','ProgramFiles(x86)','ProgramW6432','LOCALAPPDATA'):
            if os.environ.get(env): candidates.append(str(Path(os.environ[env]).joinpath(*DIRS[b],exe)))
    for v in candidates:
        p=Path(v).expanduser()
        if p.is_absolute() and p.name.casefold()==exe and p.is_file(): return p.resolve()
    raise FileNotFoundError(f'找不到 {LABELS[b]}，请在工作台 AI / 浏览器设置中指定 {exe} 的实际路径；不会打开其他浏览器。')

def request_url(url,cfg,*,popen=None,default_open=None):
    from task04a import URLS
    if url not in URLS.values(): raise ValueError('只允许打开已配置的 AI 网页')
    cfg=normalize_browser(cfg)
    if cfg['browser']=='default': return bool((default_open or webbrowser.open)(url,new=2))
    if cfg['browser']=='adspower':
        from task04_ads import open_in_running_window
        return open_in_running_window(url,cfg)
    exe=resolve_browser(cfg)
    arg='-new-tab' if cfg['browser']=='firefox' else '--new-tab'
    (popen or subprocess.Popen)([str(exe),arg,url],shell=False)
    return True

def page_matches(page,cfg,resolved=None):
    cfg=normalize_browser(cfg)
    if cfg['browser']=='default': return page.get('browser') in EXES
    if cfg['browser']=='adspower':
        from task04_ads import exe_matches
        return exe_matches(page.get('browser_exe'),cfg)
    if page.get('browser')!=cfg['browser']: return False
    if resolved is None: resolved=resolve_browser(cfg)
    # Compare actual running executable, not just a shared Chromium window class.
    actual=page.get('browser_exe')
    return bool(actual and os.path.normcase(os.path.normpath(actual))==os.path.normcase(os.path.normpath(str(resolved))))

def edge_selected(root):
    return (Path(root)/'data'/'task04_browser_settings.json').is_file() and load_browser(root)['browser']=='edge'

def extension_pin(root):
    return Path(root)/'data'/('amazon_dom_client_edge.json' if edge_selected(root) else 'amazon_dom_client.json')

def check_edge_pair(root):
    if edge_selected(root):
        from amazon_dom_bridge import ID_RE
        pin=extension_pin(root)
        if not pin.is_file() or not ID_RE.fullmatch(str(json.loads(pin.read_text(encoding='utf-8')).get('client_id',''))):
            raise ValueError('请先关闭工作台，运行 pair_zy.bat 单独配对 Edge 扩展。')
