"""Read-only proof of the selected Doubao message editor via the paired extension.
Only the editor, never chat history; native Ctrl+V/Send remain separate actions.
"""
import hashlib,json,re,secrets,time
from pathlib import Path
from http.server import HTTPServer
from fixed_dialogs import chat_id
from batch_paste import fresh_url
from task04_browser import extension_pin
from amazon_dom_bridge import handler,ID_RE
from amazon_dom_bridge_config import PORT

def canonical_doubao(url):
    ident=chat_id(url)
    if ident:return 'https://doubao.com/chat/'+ident
    if isinstance(url,str) and fresh_url(url):return 'https://doubao.com/chat/'
    return None

def normalized(text):
    # Browser editors can emit NBSP, zero-width caret anchors and line breaks.
    # Do not casefold, omit punctuation or accept a partial match.
    return re.sub(r'\s+',' ',text.replace('\u200b','').replace('\ufeff','')).strip()

# Only formatting at a source line boundary can be omitted by a list renderer.
# No substring, fuzzy matching or global punctuation removal.
def list_forms(text):
    marker=r'(?m)^[ \t]*[-*•][ \t]+(?=[A-Za-z\u4e00-\u9fff【])'
    if not re.search(marker,text):return set()
    return {normalized(re.sub(marker,prefix,text)) for prefix in ('','• ','- ','* ')}

def copy_plain(text):
    # Only strip paired emphasis and presentation controls in the body.
    # Keep signed values, model punctuation, digit spacing and binding footer.
    import unicodedata
    head,sep,tail=text.partition('文案开始：')
    if not sep or '文案结束：' not in tail:return text
    head=unicodedata.normalize('NFC',head)
    head=re.sub(r'[\u00ad\u2060\ufe0e\ufe0f\u200e\u200f]','',head)
    head=re.sub(r'(?m)^[ \t]*(?:[-*•+▪●▶✓✔]|#{1,6})[ \t]+(?=[A-Za-z\u4e00-\u9fff【])','',head)
    head=re.sub(r'(?<!\w)(\*\*|__|\*)(?=[A-Za-z\u4e00-\u9fff])([^*\n_]{1,180}?)\1(?!\w)',r'\2',head)
    return head+sep+tail

def format_source(text):
    # The source archive, variant selection, user rules and response schema stay intact.
    lines=[]
    for line in text.splitlines():
        line=re.sub(r'[\u00ad\u200b\u2060\ufeff\ufe0e\ufe0f\u200e\u200f]','',line)
        line=re.sub(r'[🚗🚙👉✅✔⭐🔹🔸◆✦]+',' ',line)
        line=re.sub(r'\s+',' ',line).strip()
        if not line:continue
        line=re.sub(r'^(?:[-*•+▪●▶✓]|#{1,6}) +(?=[A-Za-z\u4e00-\u9fff【])','',line)
        line=re.sub(r'^(?:•|▪|●|▶|✓)+\s*','',line)
        line=re.sub(r'(?<!\w)(\*\*|__|\*)(?=[A-Za-z\u4e00-\u9fff])([^*\n_]{1,180}?)\1(?!\w)',r'\2',line)
        if line in ('标题：','五点描述：','产品描述：'):
            lines.append(line)
        elif line:
            if lines and lines[-1] in ('标题：','五点描述：','产品描述：'):lines[-1]+=line
            else:lines.append(line)
    return '\n'.join(lines)

def diff_kind(ch):
    import unicodedata
    if not ch:return 'end'
    if ch.isspace():return 'space'
    if ch in '*_#•-+':return 'marker'
    return unicodedata.category(ch)

def minor_copy_difference(expected,observed):
    """Permit small presentation edits only in the body of a bound copy job."""
    import unicodedata
    a,b=map(normalized,(expected,observed))
    key=re.search(r'文案结束：(\d{9} [a-f0-9]{32})$',a)
    if not key:return False
    boundary='文案开始：'+key[1]
    if any(x.count('文案开始：')!=1 or x.count('文案结束：')!=1 or boundary not in x for x in (a,b)):return False
    left,tail=a.split(boundary);right,other=b.split(boundary)
    if tail!=other:return False
    budget=min(24,max(2,len(left)//100))
    if abs(len(left)-len(right))>budget:return False
    def presentation(t):
        t=unicodedata.normalize('NFC',t)
        # Markdown may consume both stars in "1*Fuel ... 1* gasket".
        # Never remove a dimension separator between numbers or model punctuation.
        t=re.sub(r'(?<![\w./-])(\d{1,3})\s*\\?[*×]\s*(?=[A-Za-z]{2})',r'\1',t)
        t=re.sub(r'(?<![\w./-])(\d{1,3}) +(?=[A-Za-z]{2})',r'\1',t)
        t=re.sub(r'(?<!\w)\\?\*{1,2}(?=[A-Za-z\u4e00-\u9fff])|(?<=[A-Za-z\u4e00-\u9fff])\\?\*{1,2}(?!\w)','',t)
        t=t.translate(str.maketrans('，。；：！？',',.;:!?'))
        return normalized(re.sub(r'\s*([,;:!?])\s*',r'\1',t))
    if presentation(left)!=presentation(right):return False
    # Bounded edit distance avoids accepting widespread changes.
    prev={i:i for i in range(min(len(right),budget)+1)}
    for i,ch in enumerate(left,1):
        row={}
        for j in range(max(0,i-budget),min(len(right),i+budget)+1):
            row[j]=min(prev.get(j,budget)+1,row.get(j-1,budget)+1,
                       prev.get(j-1,budget+1)+(j==0 or ch!=right[j-1]))
        if min(row.values())>budget:return False
        prev=row
    return prev.get(len(right),budget+1)<=budget

class CopyProbe(dict):
    # Attribute is transient, never serialized into the diagnostic report.
    observed=None

def fingerprint(s):
    return hashlib.sha256(s.encode('utf-8')).hexdigest()

def image_equivalent(expected,actual):
    import unicodedata
    def clean(s):
        s=unicodedata.normalize('NFKC',s)
        return re.sub(r'[\s\u200b\u200c\u200d\ufeff\u2060]+','',s)
    left=clean(expected);right=clean(actual)
    tokens=re.findall(r'本批图号:([0-9a-f]{20})(?![0-9a-f])',left)
    if len(tokens)!=1 or '张原始图片' not in left:return False
    return left==right

def plain_image_prompt(text):
    head,sep,tail=text.rpartition('本次任务共')
    if not sep:return text
    return re.sub(r'[\r\n]+',' ',head).strip()+'\n\n'+sep+tail

def repairable_image(expected,actual):
    # Only allow deletions in the body, never a different batch or added text.
    def compact(s):return re.sub(r'[\s\u200b\ufeff]+','',s)
    a,b=map(compact,(expected,actual))
    n=a.rfind('本次任务共')
    if n<32 or a[:24]!=b[:24] or not b.endswith(a[n:]):return False
    if not 0<len(a)-len(b)<=len(a)*.10:return False
    if len(re.findall(r'本批图号[：:][a-f0-9]{20}',b))!=1:return False
    it=iter(a)
    return all(ch in it for ch in b)

class DraftSession:
    def __init__(self,root,url,expected,diag,require_reply=False):
        self.url=canonical_doubao(url)
        if not self.url:raise ValueError('豆包文案对话网址未核实')
        if not isinstance(expected,str) or len(expected)>40000:raise ValueError('文案超出输入框核验长度限制（40000字符）')
        self.raw_expected=expected
        self.forms=list_forms(expected) if "文案开始：" in expected and "文案结束：" in expected else set()
        self.expected=normalized(expected);self.diag=diag;self.require_reply=require_reply
        self.job=secrets.token_hex(16);self.finished=False;self.connected=False
        try:self.client=json.loads(extension_pin(root).read_text(encoding='utf-8'))['client_id']
        except Exception as e:raise RuntimeError('未找到原 Amazon 扩展配对，请先使用仅采集原文完成配对') from e
        if not isinstance(self.client,str) or not ID_RE.fullmatch(self.client):raise ValueError('原扩展配对记录无效')
        self.diag.update(state='waiting_draft_extension',verified=False,expected_chars=len(expected),expected_normalized_chars=len(self.expected),expected_sha256=fingerprint(self.expected),samples=0)

    def route(self,path,body):
        if not isinstance(body,dict):return 400,{'error':'invalid body'}
        if body.get('client_id')!=self.client:
            self.diag['different_client_observed']=True
            return 409,{'error':'different browser profile'}
        if path=='/job':
            if type(body.get('protocol')) is not int or body['protocol']!=2 or type(body.get('draft_protocol')) is not int or body['draft_protocol']!=1 or (self.require_reply and (type(body.get('reply_protocol')) is not int or body['reply_protocol']!=1)):
                self.diag['old_extension_observed']=True
                return 409,{'error':'reload extension 1.3.0'}
            if self.finished:return 200,{}
            self.connected=True
            return 200,{'job_id':self.job,'url':self.url,'kind':'doubao_draft'}
        if not self.connected or self.finished or body.get('job_id')!=self.job:return 409,{'error':'stale job'}
        if path!='/result':return 404,{'error':'not found'}
        stage=body.get('status')
        self.diag['samples']+=1
        self.diag['state']=stage if stage in ('waiting_active_tab','ambiguous_tab','waiting_editor','ambiguous_editor','not_focused','editor_attachment','editor_too_long','page_changed','error','ok') else 'invalid_result'
        if stage!='ok':return 200,{'accepted':False}
        if canonical_doubao(body.get('url'))!=self.url or body.get('focused') is not True or body.get('count')!=1 or type(body.get('count')) is not int:
            self.diag['state']='invalid_result';return 200,{'accepted':False}
        value=body.get('text')
        if not isinstance(value,str) or len(value)>40000:
            self.diag['state']='invalid_result';return 200,{'accepted':False}
        actual=normalized(value);self.diag.update(actual_chars=len(value),actual_normalized_chars=len(actual),actual_sha256=fingerprint(actual))
        if isinstance(self.diag,CopyProbe):self.diag.observed=value
        if not getattr(self,'image_only',False) and actual!=self.expected and actual in self.forms:
            self.diag.update(list_format_verified=True)
            actual=self.expected
        if (isinstance(self.diag,CopyProbe) and actual!=self.expected and not getattr(self,'image_only',False)
                and '文案开始：' in self.raw_expected and '文案结束：' in self.raw_expected
                and normalized(copy_plain(self.raw_expected))==normalized(copy_plain(value))):
            self.diag.update(copy_format_verified=True)
            actual=self.expected
        if (actual!=self.expected and isinstance(self.diag,CopyProbe)
                and not getattr(self,'image_only',False) and minor_copy_difference(self.raw_expected,value)):
            self.diag.update(minor_format_accepted=True)
            actual=self.expected
        if actual!=self.expected and getattr(self,'image_only',False):
            if image_equivalent(self.expected,actual):
                self.diag.update(image_format_equivalent=True)
                actual=self.expected
        if actual!=self.expected:
            if getattr(self,'image_only',False):
                self.diag['repairable_image']=repairable_image(self.expected,actual)
            self.diag['state']='text_mismatch'
            self.diag['first_difference']=next((i for i,(a,b) in enumerate(zip(actual,self.expected)) if a!=b),min(len(actual),len(self.expected)))
            if isinstance(self.diag,CopyProbe):
                i=self.diag['first_difference']
                self.diag.update(expected_kind=diff_kind(self.expected[i:i+1]),actual_kind=diff_kind(actual[i:i+1]))
            return 200,{'accepted':False}
        self.diag.pop('first_difference',None)
        self.diag.update(state='verified',verified=True);self.finished=True
        return 200,{'accepted':True}

def verify_draft(root,url,expected,diag,timeout=20,port=PORT,require_reply=False):
    s=DraftSession(root,url,expected,diag,require_reply)
    s.image_only=diag.get('image_only') is True
    # Reuse exactly the existing authenticated localhost endpoint; never
    # bind to the network or start a browser/tab from this reader.
    try:server=HTTPServer(('127.0.0.1',port),handler(s,port))
    except OSError as e:raise RuntimeError('本机文案核验端口被占用，请关闭其他工作台任务') from e
    begin=time.monotonic()
    try:
        server.timeout=.3
        while time.monotonic()-begin<timeout:
            server.handle_request()
            if s.finished:return True
            if not s.connected and time.monotonic()-begin>=5 and diag.get('old_extension_observed'):
                raise RuntimeError('豆包输入框核验需要扩展1.3.0；请重新加载原扩展并刷新文案对话页')
        state=diag.get('state')
        if not s.connected:
            if diag.get('different_client_observed'):raise RuntimeError('当前扩展不是原 Amazon 配对的浏览器环境')
            raise RuntimeError('豆包文案扩展未连接；请检查扩展1.3.0并刷新固定文案对话')
        reasons={'text_mismatch':'输入框文字与本次文案不一致','waiting_editor':'未找到可输入的文案编辑框','ambiguous_editor':'网页存在多个编辑框','not_focused':'文案编辑框没有键盘焦点','ambiguous_tab':'有多个相同文案对话标签','waiting_active_tab':'没有选中指定文案对话','editor_attachment':'文案框有非文本附件','editor_too_long':'文案框内容过长','page_changed':'文案对话网址已变化'}
        raise RuntimeError('豆包输入框核验未通过：'+reasons.get(state,str(state))+'；不发送，不自动重复粘贴')
    finally:server.server_close()
