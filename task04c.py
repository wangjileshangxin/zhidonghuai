"""Read-only local AdsPower connection test. No browser navigation or remote upload."""
import json, os, re, sys, tempfile, uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlencode
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parent
STAGE = '04C.2'
TARGETS = {'豆包': {'doubao.com','www.doubao.com'}, 'ChatGPT': {'chatgpt.com','www.chatgpt.com'}}

class Stop(Exception):
    pass
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def now(): return datetime.now(timezone.utc).isoformat()
def read(path): return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def write(path, data):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f: json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def local_origin(raw):
    try:
        u = urlsplit(raw.strip())
        if u.scheme != 'http' or u.hostname not in ('127.0.0.1','localhost','::1') or u.username is not None or u.password is not None or u.path not in ('','/') or u.query or u.fragment or not u.port:
            raise ValueError()
        host = '[::1]' if u.hostname=='::1' else '127.0.0.1'
        return f'http://{host}:{u.port}'
    except (ValueError, AttributeError): raise Stop('invalid_local_api_address') from None

def local_debug_origin(profile):
    ws = profile.get('ws') or {}
    addr = ws.get('selenium')
    if not isinstance(addr,str) or not addr: raise Stop('debug_address_missing')
    return local_origin('http://'+addr)

def request_json(url, key=''):
    # Only request loopback HTTP endpoints, no proxies, no redirects. Never log raw responses.
    u = urlsplit(url)
    local_origin(f'{u.scheme}://{u.netloc}')
    headers = {'Accept':'application/json'}
    if key: headers['Authorization'] = 'Bearer '+key
    req = Request(url,headers=headers,method='GET')
    try:
        with build_opener(ProxyHandler({}),NoRedirect()).open(req,timeout=8) as response:
            raw = response.read(4*1024*1024+1)
            if len(raw)>4*1024*1024: raise Stop('local_response_too_large')
            return json.loads(raw.decode('utf-8-sig'))
    except HTTPError as e:
        raise Stop('local_http_'+str(e.code)) from None
    except (URLError,TimeoutError,OSError): raise Stop('local_connection_failed') from None
    except (ValueError,UnicodeError): raise Stop('local_response_invalid') from None

def validate_prior(root):
    p = root/'data'/'task04b86_result.json'
    r = read(p); a = read(root/'data'/'task04a_result.json')
    if r.get('stage')!='04B.8.6' or r.get('phase')!='done' or r.get('worker_exit_code')!=0 or r.get('status') not in ('visual_ready_unverified','foreground_verified') or not r.get('finished_at') or r.get('remote_submitted') is not False: raise Stop('previous_page_check_incomplete')
    pid = r.get('product_id'); n = r.get('count'); platform = r.get('platform')
    if not isinstance(pid,str) or not re.fullmatch(r'[0-9]{9}',pid) or type(n) is not int or not 1<=n<=200 or platform not in TARGETS: raise Stop('invalid_task_identity')
    if a.get('status')!='ready_for_ai' or any(a.get(k)!=r.get(k) for k in ('product_id','count','platform')): raise Stop('task_reports_mismatch')
    if r.get('browser_selection',{}).get('browser')!='adspower': raise Stop('adspower_not_selected')
    return {'product_id':pid,'count':n,'platform':platform,'previous_run_id':r.get('run_id')}

def api_diagnostics(resp):
    """Only report numeric code and a fixed category; never raw API messages."""
    result={'api_response_received':True,'api_error_category':'unknown'}
    if not isinstance(resp,dict):
        result['api_error_category']='invalid_response'; return result
    code=resp.get('code')
    if type(code) is int: result['api_code']=code
    if type(code) is int and code==0:
        result['api_error_category']='none'; return result
    msg=resp.get('msg')
    msg=msg.lower()[:2000] if isinstance(msg,str) else ''
    categories=[
      ('authentication',('api key','api-key','api_key','token','authorization','unauthenticated','authentication','鉴权','认证','密钥')),
      ('subscription',('paid plan','paid version','subscription','upgrade your plan','free plan','套餐','付费','订阅','会员')),
      ('permission',('permission','forbidden','access denied','not authorized','权限','无权','禁止访问')),
      ('profile',('user account does not exist','profile not found','profile does not exist','user_id','profile_id','环境不存在','环境id','账号不存在')),
      ('rate_limit',('rate limit','too many requests','frequency','频率','请求过于频繁')),
      ('endpoint',('not found','unsupported','not supported','unknown endpoint','接口不存在','不支持')),
    ]
    for category,terms in categories:
        if any(t in msg for t in terms):
            result['api_error_category']=category; break
    return result

DIAGNOSTIC_LABELS={
 'authentication':'检查安全校验，若已启用，请填写当前 API Key。',
 'subscription':'检查当前 AdsPower 套餐是否包含 Local API。',
 'permission':'检查管理员是否已授予 Local API 权限。',
 'profile':'检查环境 ID（不是账号名或窗口标题）是否正确。',
 'rate_limit':'接口返回频率限制，请避免连续点击。',
 'endpoint':'检查客户端及补丁版本是否支持该接口。',
 'invalid_response':'接口返回格式异常，请核对本地 API 地址。',
 'unknown':'接口拒绝原因未分类，请核对 AdsPower 的 API 页面。',
}

def select_profile(resp, profile_id):
    if not isinstance(resp,dict) or type(resp.get('code')) is not int or resp.get('code')!=0: raise Stop('adspower_api_rejected')
    data = resp.get('data')
    if not isinstance(data,dict): raise Stop('adspower_response_invalid')
    if profile_id:
        if data.get('status')!='Active': raise Stop('specified_profile_not_active')
        return data, 1
    rows = data.get('list')
    if not isinstance(rows,list) or any(not isinstance(x,dict) for x in rows): raise Stop('adspower_response_invalid')
    if not rows: raise Stop('no_active_profile')
    if len(rows)!=1: raise Stop('multiple_active_profiles')
    return rows[0], len(rows)

def count_targets(tabs, platform):
    if not isinstance(tabs,list): raise Stop('debug_tab_response_invalid')
    count = 0
    for item in tabs:
        if not isinstance(item,dict) or item.get('type')!='page' or not isinstance(item.get('url'),str): continue
        try:
            u=urlsplit(item['url'])
            if u.scheme=='https' and u.hostname in TARGETS[platform] and not u.username and not u.password and u.port in (None,443):
                if platform=='ChatGPT' or u.path=='/chat' or u.path.startswith('/chat/'):
                    count+=1
        except ValueError: continue
    return count

def run(root, address, profile_id='', key='', getter=request_json):
    root=Path(root); out={'stage':STAGE,'run_id':uuid.uuid4().hex[:12],'started_at':now(),'status':'starting','remote_submitted':False,'action_authorized':False,'login_verified':False,'composer_detected':False,'api_connected':False,'debug_connected':False}
    dest=root/'data'/'task04c_result.json'
    write(dest,out)
    try:
        out.update(validate_prior(root))
        base=local_origin(address)
        profile_id=profile_id.strip(); key=key.strip()
        if profile_id and not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',profile_id): raise Stop('invalid_profile_id')
        if '\r' in key or '\n' in key: raise Stop('invalid_api_key')
        out['profile_selection']='explicit_id' if profile_id else 'unique_active'
        out['api_key_supplied']=bool(key)
        out['api_response_received']=False
        out['api_endpoint']='/api/v1/browser/active' if profile_id else '/api/v1/browser/local-active'
        url=base+out['api_endpoint']+('?' + urlencode({'user_id':profile_id}) if profile_id else '')
        try:
            resp=getter(url,key)
        except Stop as e:
            if str(e).startswith('local_http_'):
                out['api_response_received']=True
                out['http_status']=int(str(e).rsplit('_',1)[1])
                out['api_error_category']={401:'authentication',403:'permission',404:'endpoint',429:'rate_limit'}.get(out['http_status'],'unknown')
            raise
        out.update(api_diagnostics(resp))
        if isinstance(resp,dict) and type(resp.get('code')) is int and resp.get('code')==0: out['api_connected']=True
        if not profile_id and isinstance(resp,dict) and isinstance(resp.get('data'),dict) and isinstance(resp['data'].get('list'),list): out['active_profile_count']=len(resp['data']['list'])
        profile,n=select_profile(resp,profile_id)
        if not profile_id: out['active_profile_count']=n
        out['profile_verified']=True
        # Never use a remote debug endpoint, never pass the AdsPower API key to the browser.
        debug=local_debug_origin(profile)
        tabs=getter(debug+'/json/list','')
        matches=count_targets(tabs,out['platform'])
        out.update(debug_connected=True,target_tab_count=matches,target_tab_verified=matches==1)
        out['status']='target_tab_verified' if matches==1 else ('target_tab_missing' if matches==0 else 'multiple_target_tabs')
    except Stop as e:
        out['status']=str(e)
    except (FileNotFoundError,ValueError,KeyError,TypeError): out['status']='task_report_missing_or_invalid'
    except Exception as e: out.update(status='unexpected_error',error_type=type(e).__name__)
    finally:
        out['finished_at']=now(); write(dest,out)
    return out

LABELS={
 'target_tab_verified':'成功：本地 API、浏览器连接和唯一目标网页已核对。',
 'target_tab_missing':'浏览器连接成功，但没有找到目标网页。',
 'multiple_target_tabs':'找到多个目标网页；请保留一个要处理商品的目标标签页。',
 'multiple_active_profiles':'有多个已打开的环境；请填写指定环境 ID 再测试。',
 'no_active_profile':'没有已打开的环境，请在 AdsPower 中打开目标环境。',
 'specified_profile_not_active':'指定环境没有运行。',
 'adspower_api_rejected':'AdsPower API 拒绝请求，请检查 API 权限和安全校验设置。',
 'local_connection_failed':'本地接口连接失败，请检查 AdsPower API 状态与端口。',
 'invalid_local_api_address':'仅接受 localhost 或 127.0.0.1 的 HTTP 地址（含端口）。',
 'debug_address_missing':'Local API 未返回浏览器调试地址。',
 'previous_page_check_incomplete':'未找到已完成的04B.8.6报告。',
 'task_reports_mismatch':'04A与04B报告中的商品任务不一致。',
}

def main():
    import tkinter as tk
    from tkinter import ttk
    import threading
    from queue import Queue, Empty
    win=tk.Tk(); win.title('智赢跨境 04C.2 - AdsPower 本地连接测试'); win.geometry('680x430'); win.minsize(620,390)
    frame=ttk.Frame(win,padding=18); frame.pack(fill='both',expand=True)
    ttk.Label(frame,text='AdsPower 官方 Local API · 只读检查',font=('Microsoft YaHei UI',14,'bold')).pack(anchor='w')
    ttk.Label(frame,text='保持目标 SunBrowser 和豆包网页打开。不上传、不发送、不关闭浏览器。',wraplength=560).pack(anchor='w',pady=(6,12))
    fields=ttk.Frame(frame); fields.pack(fill='x'); fields.columnconfigure(1,weight=1)
    settings=ROOT/'data'/'task04c_settings.json'
    try: cfg=read(settings)
    except Exception: cfg={}
    address=tk.StringVar(value=cfg.get('address','http://127.0.0.1:50325'))
    profile=tk.StringVar(value=cfg.get('profile_id','')); key=tk.StringVar(); status=tk.StringVar(value='准备测试')
    for i,(label,var,hide) in enumerate([('本地 API 地址',address,False),('环境 ID（单环境可留空）',profile,False),('API Key（未启用安全校验可留空）',key,True)]):
        ttk.Label(fields,text=label).grid(row=i,column=0,sticky='w',pady=5,padx=(0,8))
        ttk.Entry(fields,textvariable=var,show='*' if hide else '').grid(row=i,column=1,sticky='ew',pady=5)
    ttk.Label(frame,text='API Key 仅本次使用，不保存、不写入报告。',wraplength=560).pack(anchor='w',pady=(5,10))
    ttk.Label(frame,textvariable=status,wraplength=560).pack(anchor='w',pady=6)
    q=Queue(); running=False
    def begin():
        nonlocal running
        if running:return
        running=True; button.config(state='disabled'); status.set('正在检查本地 API 和目标浏览器…')
        a,p,k=address.get(),profile.get(),key.get()
        key.set('')
        try: write(settings,{'address':local_origin(a),'profile_id':p.strip()})
        except Exception: pass
        def work():
            try: q.put(run(ROOT,a,p,k))
            except Exception: q.put({'status':'report_write_failed'})
        threading.Thread(target=work,daemon=True).start(); win.after(100,poll)
    def poll():
        nonlocal running
        try:r=q.get_nowait()
        except Empty:win.after(150,poll);return
        running=False; button.config(state='normal'); s=r.get('status','unknown'); status.set(LABELS.get(s,s)+'\n'+DIAGNOSTIC_LABELS.get(r.get('api_error_category'),'')+('\nAPI code: '+str(r['api_code']) if 'api_code' in r else '')+'\n报告：data/task04c_result.json')
    button=ttk.Button(frame,text='开始连接测试',command=begin); button.pack(anchor='w',pady=8)
    win.mainloop()
if __name__=='__main__': main()
