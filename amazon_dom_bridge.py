"""A narrowly scoped loopback bridge to the installed Amazon DOM extension.

No browser debugging port, private endpoints, credentials or automated clicks.
The extension reads only the requested ASIN's three public DOM sections.
"""
import json,re,secrets,time,hmac
from http.server import HTTPServer,BaseHTTPRequestHandler
from pathlib import Path
from amazon_content import canonical,check_content
from amazon_dom_bridge_config import PORT,BRIDGE_KEY,EXTENSION_ORIGIN
from core import write_json
from task04_browser import extension_pin,check_edge_pair

ID_RE=re.compile(r'[a-f0-9]{32}\Z')
MAX_BODY=180_000

class Session:
    def __init__(self,root,url,diagnostics):
        self.root=Path(root);self.url=canonical(url);self.diag=diagnostics
        self.job=secrets.token_hex(16);self.client=None;self.connected=False;self.result=None;self.error=None
        self.finished=False;self.pin=extension_pin(self.root)
        check_edge_pair(self.root)
        if self.pin.exists():
            old=json.loads(self.pin.read_text(encoding='utf-8'))
            self.client=old.get('client_id')
            if not isinstance(self.client,str) or not ID_RE.fullmatch(self.client):
                raise ValueError('Amazon 原文扩展配对记录无效；请核对本地 amazon_dom_client.json')
        self.diag.update(method='amazon_extension_dom',bridge_connected=False,bridge_phase='waiting_extension')

    def _evidence(self,body):
        # Keep raw DOM counts distinct from the verified unique result.
        for key in ('counts','raw_counts'):
            if isinstance(body.get(key),dict):
                dst='dom_counts' if key=='counts' else 'raw_dom_counts'
                self.diag[dst]={k:v for k,v in body[key].items() if k in ('title','bullets','description') and type(v) is int and v>=0}
        for key in ('visible_title_count','main_title_count','bullet_count','available_sections'):
            if type(body.get(key)) is int and body[key]>=0:self.diag[key]=body[key]
        for key in ('title_strategy',):
            if isinstance(body.get(key),str):self.diag[key]=body[key][:180]
        if isinstance(body.get('field_status'),dict):
            self.diag['field_status']={k:v[:80] for k,v in body['field_status'].items() if k in ('title','bullets','description') and isinstance(v,str)}
        if type(body.get('background_only')) is bool:self.diag['background_only']=body['background_only']

    def route(self,path,body):
        if not isinstance(body,dict):return 400,{'error':'invalid body'}
        client=body.get('client_id')
        if not isinstance(client,str) or not ID_RE.fullmatch(client):return 400,{'error':'invalid client'}
        if self.client and self.client!=client:
            self.diag['different_extension_client_observed']=True
            return 409,{'error':'different browser profile'}
        if path=='/job':
            # Older extensions could activate a newly opened Amazon tab.
            # Never dispatch a job to them under the new background-only rule.
            if type(body.get('protocol')) is not int or body['protocol']!=2:
                self.diag['outdated_extension_observed']=True
                if not self.connected:self.diag['bridge_phase']='outdated_extension'
                return 409,{'error':'reload extension 1.1.0'}
            self.diag['extension_protocol']=2
            if self.finished:return 200,{}
            if self.client is None:self.client=client
            self.connected=True;self.diag['bridge_connected']=True
            if self.diag['bridge_phase'] in ('waiting_extension','outdated_extension'):self.diag['bridge_phase']='extension_connected'
            return 200,{'job_id':self.job,'url':self.url}
        if not self.connected or body.get('job_id')!=self.job or self.finished:
            return 409,{'error':'stale or unknown job'}
        if path=='/progress':
            self.diag['bridge_phase']=str(body.get('status','waiting'))[:80]
            self._evidence(body)
            if isinstance(body.get('detail'),str):self.diag['last_dom_detail']=body['detail'][:180]
            return 200,{'accepted':True}
        if path!='/result':return 404,{'error':'not found'}
        if body.get('status')=='error':
            self.error=str(body.get('error') or '扩展未取得原文')[:400];self.finished=True
            self.diag['bridge_phase']='extension_stopped'
            return 200,{'accepted':False}
        try:
            if body.get('status')!='ok' or canonical(body.get('url'))!=self.url:raise ValueError('返回网址不是本次 Amazon ASIN')
            counts=body.get('counts')
            if not isinstance(counts,dict) or set(counts)!= {'title','bullets','description'} or any(type(v) is not int for v in counts.values()) or any(v not in (0,1) for v in counts.values()):
                raise ValueError('网页三个目标区域未唯一核实')
            src=body.get('source')
            if not isinstance(src,dict) or not isinstance(src.get('title'),str) or not isinstance(src.get('description'),str) or not isinstance(src.get('bullets'),list) or any(not isinstance(x,str) for x in src['bullets']):
                raise ValueError('原文结构无效')
            if bool(counts['title'])!=bool(src['title'].strip()) or (not counts['bullets'] and src['bullets']) or (not counts['description'] and src['description']):
                raise ValueError('目标区域计数与原文不一致')
            result=check_content(src['title'],src['bullets'],src['description'],allow_partial=True,selected_color=src.get('selected_color'),item_model=src.get('item_model'))
            # Pin the first successfully used extension installation; future
            # requests will not automatically move to another AdsPower profile.
            if not self.pin.exists():write_json(self.pin,{'client_id':client})
            self._evidence(body)
            self.diag.update(bridge_phase='dom_verified',extraction_method='amazon_extension_dom',dom_counts=counts,bullet_count=len(result['bullets']),tab_reused=body.get('tab_reused') is True,available_sections=3-len(result['missing_sections']),missing_sections=result['missing_sections'])
            self.result=result;self.finished=True
            return 200,{'accepted':True}
        except Exception as e:
            self.error=str(e)[:400];self.finished=True;self.diag['bridge_phase']='invalid_result'
            return 400,{'error':self.error}

def handler(session,port):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def reply(self,code,result):
            data=json.dumps(result,ensure_ascii=False).encode('utf-8')
            self.send_response(code);self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store')
            # Explicitly authorize the bundled extension origin only. No
            # arbitrary website CORS or remote bind; no credentials.
            if self.headers.get('Origin')==EXTENSION_ORIGIN:self.send_header('Access-Control-Allow-Origin',EXTENSION_ORIGIN)
            self.end_headers();self.wfile.write(data)
        def do_OPTIONS(self):
            if self.headers.get('Origin')!=EXTENSION_ORIGIN or self.headers.get('Host')!=f'127.0.0.1:{port}':
                self.reply(403,{'error':'forbidden'});return
            self.send_response(204);self.send_header('Access-Control-Allow-Origin',EXTENSION_ORIGIN)
            self.send_header('Access-Control-Allow-Methods','POST, OPTIONS')
            self.send_header('Access-Control-Allow-Headers','Content-Type, X-ZYing-Bridge-Key')
            self.send_header('Access-Control-Max-Age','60');self.end_headers()
        def do_POST(self):
            origin=self.headers.get('Origin')
            if (self.headers.get('Host')!=f'127.0.0.1:{port}' or origin not in (None,EXTENSION_ORIGIN)
                    or not hmac.compare_digest(self.headers.get('X-ZYing-Bridge-Key',''),BRIDGE_KEY)
                    or self.headers.get('Content-Type','').split(';')[0].strip().lower()!='application/json'):
                self.reply(403,{'error':'forbidden'});return
            if self.path not in ('/job','/progress','/result'):self.reply(404,{'error':'not found'});return
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=MAX_BODY:raise ValueError('length')
                body=json.loads(self.rfile.read(length).decode('utf-8'))
            except Exception:self.reply(400,{'error':'invalid request'});return
            if getattr(session,'edge_only',False) and 'Edg/' not in self.headers.get('User-Agent',''):
                self.reply(409,{'error':'Edge pairing only'});return
            code,result=session.route(self.path,body);self.reply(code,result)
        def setup(self):
            super().setup();self.connection.settimeout(4)
    return Handler

def read_from_extension(root,url,diagnostics,timeout=115,connect_timeout=50,port=PORT,progress=None):
    session=Session(root,url,diagnostics)
    try:server=HTTPServer(('127.0.0.1',port),handler(session,port))
    except OSError as e:raise RuntimeError('本机 Amazon 采集端口无法启动；请关闭其他正在运行的工作台文案任务') from e
    start=time.monotonic();last=None
    try:
        server.timeout=.35
        while time.monotonic()-start<timeout:
            server.handle_request()
            now=(diagnostics.get('bridge_phase'),diagnostics.get('bullet_count'),diagnostics.get('available_sections'),diagnostics.get('different_extension_client_observed'))
            if progress and now!=last:progress(dict(diagnostics));last=now
            if session.finished:
                if session.error:raise RuntimeError(session.error)
                return session.result
            if not session.connected and time.monotonic()-start>=connect_timeout:
                if diagnostics.get('outdated_extension_observed'):raise RuntimeError('检测到旧版 Amazon 扩展。请在原 SunBrowser 的 chrome://extensions 点击重新加载，确认扩展版本 1.1.0。')
                if diagnostics.get('different_extension_client_observed'):raise RuntimeError('已收到其他浏览器环境的扩展消息；请打开此前配对的环境')
                raise RuntimeError('未连接 Amazon 原文采集扩展。请在指定浏览器的扩展管理页 加载本项目 amazon_dom_extension 文件夹，并保持浏览器运行。')
        phase=diagnostics.get('bridge_phase')
        if phase=='waiting_any_field':
            raise RuntimeError('当前 Amazon 商品页三个指定区域均无可核实的原文，请检查商品页是否已加载或是否存在登录验证。')
        if phase=='ambiguous_title':
            raise RuntimeError('Amazon 商品页存在多个内容不同的可见标题，无法唯一确认正式商品标题；已停止，未保存错误文案。')
        if phase=='ambiguous_sections':
            raise RuntimeError('Amazon 五点描述或产品描述区域不唯一；已停止，未保存错误文案。')
        if phase=='waiting_fields' and (diagnostics.get('dom_counts') or {}).get('title',0)>1:
            raise RuntimeError('检测到旧版 Amazon 扩展的重复标题限制；请在浏览器的扩展管理页 重新加载智赢 Amazon 原文采集扩展（1.1.0）。')
        if phase=='extension_connected':
            raise RuntimeError('Amazon 扩展已连接，但没有返回商品页读取进度；请检查扩展是否更新并保持目标浏览器打开。')
        raise RuntimeError('Amazon 原文等待超时（阶段：'+str(phase)+'）；请查看对应商品页及最新报告。')
    finally:server.server_close()
