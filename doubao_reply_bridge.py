"""Read only the exact completed, task-marked reply in a pinned fixed chat.
The paired browser extension returns bounded candidate text; never clicks or
requires foreground. Strict task/format validation and stability happen here.
"""
import json,secrets,time
from pathlib import Path
from http.server import HTTPServer
from task04_browser import extension_pin
from amazon_dom_bridge import handler,ID_RE
from amazon_dom_bridge_config import PORT
from fixed_dialogs import chat_id
from doubao_draft_bridge import canonical_doubao
from copy_contract_v39 import reply_markers,extract_reply

class ReplySession:
    def __init__(self,root,url,pid,token,diag,clock=time.monotonic):
        if not chat_id(url):raise ValueError('未核实固定文案对话')
        self.url=canonical_doubao(url);reply_markers(pid,token);self.pid=pid;self.token=token
        self.clock=clock;self.job=secrets.token_hex(16);self.diag=diag;self.finished=False;self.connected=False
        self.result=None;self.last=None;self.since=None;self.samples=0
        try:self.client=json.loads(extension_pin(root).read_text(encoding='utf-8'))['client_id']
        except Exception as e:raise RuntimeError('缺少原扩展配对记录') from e
        if not isinstance(self.client,str) or not ID_RE.fullmatch(self.client):raise ValueError('原扩展配对记录无效')
        self.diag.update(state='waiting_extension',verified=False,samples=0)

    def reset(self,state):
        self.last=None;self.since=None;self.samples=0;self.diag.update(state=state,stable_samples=0)
        return 200,{'accepted':False}

    def route(self,path,body):
        if not isinstance(body,dict):return 400,{'error':'invalid body'}
        if body.get('client_id')!=self.client:return 409,{'error':'different browser profile'}
        if path=='/job':
            if type(body.get('reply_protocol')) is not int or body['reply_protocol']!=1 or body.get('protocol')!=2:
                self.diag['old_extension_observed']=True
                return 409,{'error':'reload extension 1.3.0'}
            if self.finished:return 200,{}
            self.connected=True
            return 200,{'job_id':self.job,'kind':'doubao_reply','url':self.url,'product_id':self.pid,'task_token':self.token}
        if not self.connected or self.finished or body.get('job_id')!=self.job:return 409,{'error':'stale job'}
        if path!='/result':return 404,{'error':'not found'}
        self.diag['samples']+=1
        state=body.get('status')
        if state!='ok':
            self.bad_text=None
            return self.reset(state if state in ('waiting_tab','ambiguous_tab','waiting_reply','generating','page_changed','error','ambiguous_reply') else 'invalid_reply')
        if canonical_doubao(body.get('url'))!=self.url or body.get('generating') is not False or not isinstance(body.get('text'),str) or len(body['text'])>20000:
            self.bad_text=None
            return self.reset('invalid_reply')
        try:result=extract_reply(body['text'],self.pid,self.token,allow_json=False)
        except (ValueError,TypeError) as exc:
            self.diag['validation_error']=str(exc)[:150]
            start,end=reply_markers(self.pid,self.token)
            text=body['text']
            if (text.count('文案开始')==text.count('文案结束')==1 and start in text and end in text
                and text.index(start)<text.index(end) and 'Short Title' in text and 'Keywords' in text
                and any(c.isdigit() for c in text.split(start,1)[1].split(end,1)[0])):
                now=self.clock()
                if getattr(self,'bad_text',None)!=text:
                    self.bad_text=text;self.bad_since=now;self.bad_count=0
                self.bad_count+=1
                self.reset('invalid_reply')
                if self.bad_count>=4 and now-self.bad_since>=10:
                    self.diag.update(state='copy_format_rejected',bound_invalid=True)
                    self.finished=True
                return 200,{'accepted':False}
            self.bad_text=None
            return self.reset('invalid_reply')
        self.bad_text=None
        self.diag.pop('validation_error',None)
        self.diag.pop('bound_invalid',None)
        # A complete end marker, all 4 sections, 5 bullets, and three stable
        # observations over >=4s. Reject changes and any generation signal.
        now=self.clock()
        if self.last!=result:self.last=result;self.since=now;self.samples=1
        else:self.samples+=1
        self.diag.update(state='waiting_stable',stable_samples=self.samples,stable_seconds=round(now-self.since,1))
        if self.samples>=3 and now-self.since>=4:
            self.result=result;self.finished=True;self.diag.update(state='verified',verified=True)
            return 200,{'accepted':True}
        return 200,{'accepted':False}

def read_reply(root,url,pid,token,diag,timeout=480,port=PORT,progress=None):
    s=ReplySession(root,url,pid,token,diag)
    try:server=HTTPServer(('127.0.0.1',port),handler(s,port))
    except OSError as e:raise RuntimeError('本机文案回复核验端口被占用；不要重发') from e
    begin=time.monotonic();last=None
    try:
        server.timeout=.35
        while time.monotonic()-begin<timeout:
            server.handle_request()
            elapsed=int(time.monotonic()-begin)
            key=(diag.get('state'),elapsed//2)
            if progress and key!=last:progress(dict(diag),elapsed);last=key
            if s.finished:
                if diag.get('bound_invalid'):raise RuntimeError('本批文案格式错误：'+diag['validation_error'])
                return s.result
            if not s.connected and diag.get('old_extension_observed') and elapsed>=5:
                raise RuntimeError('本次回复读取需要扩展1.3.0；请勿重新发送已发送任务')
        raise RuntimeError('等待本次完整AI回复超时（'+str(diag.get('state'))+'）；不重发、不写入智赢')
    finally:server.server_close()
