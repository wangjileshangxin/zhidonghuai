"""Foreground Doubao observation after one-shot Send. Only a verified
viewport jump or bounded wheel scroll may expose the current reply. Does not
send, download, or infer actual image count from a completion sentence.
"""
import argparse, re, sys, time, unicodedata
from pathlib import Path
from urllib.parse import urlsplit
from functools import lru_cache
import numpy as np
from PIL import Image
from generation_vision import match as _match, grayscale, ocr_image
from result_card_vision import result_landmarks
from reply_viewport import below_view_cue, stable_cue
from gallery_vision import gallery_content_evidence
def normalized(text):return ''.join(c for c in unicodedata.normalize('NFKC',text) if c.isalnum())
from auto_draft import load_state, resume_target
from batch_paste import WindowsAdapter, fresh_url, now
from image_stage import load_job, JobLock, require, StageError
from core import write_json
ROOT=Path(__file__).resolve().parent
REPORT='generation_result.json'

@lru_cache(maxsize=8)
def refs(folder):
    return {k:np.asarray(Image.open(Path(folder)/(k+'.png')).convert('L')) for k in ('toolbar','stop','mic','footer6','footer1')}

def completion_text(text,count):
    text=normalized(text)
    # Exact positive, count-specific phrases; do not read a negation as completion.
    return text in {normalized(f'{prefix}{count}张{kind}') for prefix in ('已按顺序完成','已完成本批','本批已完成','已完成') for kind in ('白底精修图','白底产品图','白底图片')}

def inspect_frame(rgb,count,templates=ROOT/'generation_templates',ocr=None,force_marker=False):
    gray=grayscale(rgb);H,W=gray.shape
    if H<300 or W<500:return {'state':'unknown'}
    r=refs(str(templates)); candidates=[]
    for s in (.75,.85,.9,1.,1.1,1.15,1.25,1.4,1.5):
        y0=int(H*.65);a=_match(gray[y0:,:],r['toolbar'],s)
        if not a or a[0]<.86:continue
        score,(x,y,w,h)=a;y+=y0
        l=x+w+round(450*s);t=max(0,y-round(15*s));b=min(H,y+h+round(15*s));right=min(W,x+round(1450*s))
        if l>=right:continue
        scores={}
        for k in ('stop','mic'):
            z=_match(gray[t:b,l:right],r[k],s)
            if z:
                v,(u,vv,ww,hh)=z
                if abs(t+vv+hh/2-y-h/2)<=9*s:scores[k]=v
        stop=scores.get('stop',0);mic=scores.get('mic',0)
        if max(stop,mic)<.86 or abs(stop-mic)<.07:continue
        candidates.append((min(score,max(stop,mic)),s,x,y,stop,mic))
    if not candidates:return {'state':'unknown'}
    _,s,x,y,stop,mic=max(candidates)
    if stop>mic:return {'state':'generating','stop_score':round(stop,3),'mic_score':round(mic,3)}
    # A visible jump-to-latest button means the viewport is not at the current
    # response. Even an old, fully visible completion caption must not win.
    cue=below_view_cue(gray,(x,y,0,0),s,templates,allow_marker=False)
    if cue:return {'state':'result_below_view','completion_evidence':None,'mic_score':round(mic,3),'stop_score':round(stop,3),**cue}
    # The assistant's completion sentence is above the composer, not in the draft.
    top=max(0,y-round(410*s));bottom=max(top,y-round(105*s));left=max(0,x-round(30*s));right=min(W,x+round(850*s))
    roi=gray[top:bottom,left:right];proof=None;geometry={}
    if not force_marker and count in (1,6):
        f=_match(roi,r['footer'+str(count)],s)
        if f and f[0]>=.94:
            proof=('single_image_completion_template' if count==1 else 'six_image_completion_template')
            fx,fy,fw,fh=f[1];geometry={'footer_rect':(left+fx,top+fy,fw,fh),'scale':s,'footer_score':round(f[0],3)}
    if not proof and count>=1:
        card=result_landmarks(gray,(x,y,0,0),s,templates,allow_thinking=count>1)
        if card and card.get('marker_kind')=='thinking':
            # Thinking completion alone is not image completion. Require the
            # existing gallery geometry and visible image content as well.
            try:
                from gallery_vision import layout
                layout(rgb,card,templates)
            except Exception:card=None
        if card and (count==1 or gallery_content_evidence(gray,card,templates)):
            proof='single_image_system_marker' if count==1 else 'gallery_system_marker';geometry=card
    if proof and count>1 and 'result_marker_rect' not in geometry:
        card=result_landmarks(gray,(x,y,0,0),s,templates,allow_thinking=count>1)
        if card:geometry={**geometry,**card}
    if not force_marker and not proof and ocr is not None and roi.size:
        result,_=ocr(ocr_image(roi))
        lines=[str(t) for _,t,c in (result or []) if float(c)>=.8]
        if any(completion_text(t,count) for t in lines):proof='completion_text_ocr'
    if force_marker and count>1 and not proof:
        from vertical_result import locate
        stack=locate(gray,x,y,s,count,templates)
        if stack:geometry=stack;proof="vertical_image_stack"
    if not proof and count==1:
        cue=below_view_cue(gray,(x,y,0,0),s,templates,allow_marker=True)
        if cue:return {'state':'result_below_view','completion_evidence':None,'mic_score':round(mic,3),'stop_score':round(stop,3),**cue}
    return {'state':'completion_candidate' if proof else 'idle_unconfirmed','completion_evidence':proof,'mic_score':round(mic,3),'stop_score':round(stop,3),**geometry}

def chat_id(value):
    try:
        v=str(value).strip();u=urlsplit(v if '://' in v else 'https://'+v)
        if u.scheme!='https' or u.hostname not in ('doubao.com','www.doubao.com') or u.port not in (None,443) or u.username or u.password or u.query or u.fragment:return None
        m=re.fullmatch(r'/chat/([0-9]{8,30})/?',u.path)
        return m.group(1) if m else None
    except (TypeError,ValueError):return None

class GenerationFocusLost(StageError):
    """Known browser window still exists but no longer has foreground focus."""

class GenerationOccluded(StageError):
    """The verified browser remains open but its result area is obscured."""

class AddressPending(StageError):
    """A bounded read-only retry, not proof the browser changed or closed."""
    def __init__(self,kind,diagnostic=None):
        self.kind=kind;self.diagnostic=diagnostic or {}
        super().__init__('豆包地址暂未稳定（'+kind+'）')

class AddressRejected(StageError):
    """A definite conflicting origin, rather than an unreadable address."""
    def __init__(self,diagnostic=None):
        self.diagnostic=diagnostic or {}
        super().__init__('当前地址明确不是可信豆包对话，停止观察（未关闭网页）。')

# Strip only invisible display-direction marks, not ordinary embedded whitespace.
DISPLAY_MARKS='\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\u200b\ufeff'
HOSTS=('doubao.com','www.doubao.com')

def parse_address(value):
    raw=value if isinstance(value,str) else ''
    v=raw.translate(dict.fromkeys(map(ord,DISPLAY_MARKS))).strip()
    d={'value_length':len(raw),'display_marks_removed':sum(c in DISPLAY_MARKS for c in raw),
       'kind':'unreadable'}
    def pending(reason):
        d['kind']=reason;raise AddressPending(reason,d)
    def rejected(reason):
        d['kind']=reason;raise AddressRejected(d)
    if not v or v.casefold() in ('about:blank','about:blank#blocked','about:newtab','chrome://newtab/','chrome://newtab'):
        pending('address_empty_or_loading')
    # UIA sometimes returns a page title, partial address, or transient display
    # label. Never turn that into a valid URL, but give it a bounded retry.
    if any(c.isspace() or ord(c)<32 or ord(c)==127 for c in v):
        pending('address_display_not_canonical')
    try:
        if '://' in v:
            u=urlsplit(v)
            if u.scheme not in ('http','https'):pending('address_internal_or_loading')
        else:
            u=urlsplit('https://'+v)
        host=u.hostname
        if not host:pending('address_unparseable')
        if host not in HOSTS:
            # A complete, explicit foreign origin is a hard stop. A fragment
            # of the omnibox value is only pending, never a valid chat.
            if '://' in v or re.fullmatch(r'(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,63}',host) or u.username or u.password:
                rejected('foreign_origin')
            pending('address_partial')
        if u.username is not None or u.password is not None or u.port not in (None,443):
            rejected('unsafe_origin')
        if u.scheme!='https':pending('doubao_scheme_not_ready')
        if u.path in ('/chat','/chat/') and not u.query and not u.fragment:
            d['kind']='fresh';return ('fresh',None),d
        # Doubao's optimistic chat route is a real transitional address, not
        # an unreadable omnibox. It cannot authorize scrolling or downloading.
        local=re.fullmatch(r'/chat/(local_[0-9]{8,30})/?',u.path)
        if local and not u.query and not u.fragment:
            d['kind']='local';return ('local',local.group(1)),d
        m=re.fullmatch(r'/chat/([0-9]{8,30})/?',u.path)
        if m:
            d.update(kind='chat',id_digits=len(m.group(1)));return ('chat',m.group(1)),d
        pending('doubao_address_not_canonical')
    except ValueError:
        pending('address_unparseable')

def address_state(value):
    return parse_address(value)[0]

def resolve_native_address(control):
    """Prefer current ValuePattern. If unreadable, try other native properties.
    No clipboard, DevTools, keyboard navigation, or guessed conversation ID.
    Alternate reads must not contradict each other or show a foreign origin."""
    diagnostic=[]
    def evaluate(source,getter):
        try:value=getter()
        except Exception:
            diagnostic.append({'source':source,'kind':'native_read_failed'});return None
        try:
            state,detail=parse_address(value)
        except AddressPending as e:
            diagnostic.append({'source':source,**e.diagnostic});return None
        except AddressRejected as e:
            raise AddressRejected({'source':source,**e.diagnostic}) from None
        diagnostic.append({'source':source,**detail})
        return state
    primary=evaluate('get_value',lambda:control.get_value())
    if primary is not None:return primary,{'source':'get_value','reads':diagnostic}
    states=[s for s in (
        evaluate('value_pattern',lambda:control.iface_value.CurrentValue),
        evaluate('legacy_value',lambda:control.legacy_properties().get('Value')),
        evaluate('text_pattern',lambda:control.iface_text.DocumentRange.GetText(-1)),
    ) if s is not None]
    if states and len(set(states))==1:
        return states[0],{'source':'alternate_native','reads':diagnostic}
    raise AddressPending('native_address_conflict' if states else 'native_address_unconfirmed',{'reads':diagnostic})

def reconcile_addresses(before,after,bound=None):
    """Only one fresh -> actual chat transition is permitted. Do not classify
    a screenshot while its address changes, even if the transition is valid."""
    a,old=address_state(before);b,new=address_state(after)
    if bound is not None:
        require(old==bound and new==bound,'观察期间对话编号改变，停止。')
    if (a,b) in (('fresh','local'),('fresh','chat'),('local','chat')):
        return new,True
    require(a==b and old==new,'观察期间对话编号改变，停止。')
    return new,False

class Observer(WindowsAdapter):
    def guard(self):
        from adaptive_wait import is_hung
        require(self.select(self.cfg)==self.target,'目标浏览器窗口或进程改变，停止。')
        if self.g.GetForegroundWindow()!=self.h or self.g.IsIconic(self.h):
            raise GenerationFocusLost('原豆包浏览器暂时失焦。')
        require(not is_hung(self.h),'目标浏览器无响应；未重复操作')
    def restore_generation_focus(self,cid,event):
        # Only during read-only generation observation, not download/scroll.
        from task04_focus import bring_browser
        require(self.select(self.cfg)==self.target,'目标浏览器身份改变，不能恢复。')
        require(bool(bring_browser(self.target,event)),'无法恢复原豆包窗口。')
        require(address_state(self.address())==('chat',cid),'恢复前台后发现对话编号改变，停止。')
        return True
    def select_fixed_resume(self,cid):
        from fixed_dialogs import select_image
        require(select_image(self.root,self.target)==cid,'恢复的固定修图对话与本任务不一致')
        require(address_state(self.address())==('chat',cid),'恢复后没有核实原修图对话')
    def address(self):
        if getattr(self,'cfg',{}).get('browser')=='edge':
            from task04_ads import edge_current
            self.guard();value=edge_current(self.root,self.h);self.guard()
            return value
        from pywinauto import Desktop
        from task04b86_engine import address_name
        self.guard();controls=[]
        try:
            edits=Desktop(backend='uia').window(handle=self.h).wrapper_object().descendants(control_type='Edit')
        except Exception:
            self.guard();raise AddressPending('address_control_enumeration_failed')
        for e in edits:
            try:
                if not e.is_visible() or not address_name(e.element_info.name):continue
                p=e.parent()
                for _ in range(30):
                    if p is None or p.element_info.control_type=='Document':break
                    if p.element_info.handle==self.h:controls.append(e);break
                    p=p.parent()
            except Exception:continue
        self.guard()
        if len(controls)!=1:
            raise AddressPending('address_control_missing_or_ambiguous',{'control_count':len(controls)})
        try:
            (kind,cid),detail=resolve_native_address(controls[0])
            self.last_address_diagnostic=detail
        finally:
            self.guard()
        return 'https://doubao.com/chat/'+(cid or '')
    def observe(self,count):
        from PIL import ImageGrab
        addr=self.address();kind,cid=address_state(addr)
        bound=getattr(self,'conversation_id',None)
        if bound is not None:require(cid==bound,'观察期间对话编号改变，停止。')
        l,t,r,b=self.g.GetClientRect(self.h);l,t=self.g.ClientToScreen(self.h,(l,t));r,b=self.g.ClientToScreen(self.h,(r,b))
        im=np.array(ImageGrab.grab(bbox=(l,t,r,b),all_screens=True).convert('RGB'))
        after=self.address()
        after_kind,after_id=address_state(after)
        cid,transition=reconcile_addresses(addr,after,bound)
        if after_kind=='chat':self.conversation_id=cid
        try:self.hit((l+(r-l)//2,t+(b-t)//2))
        except StageError as e:
            if str(e)=='输入框位置被其他窗口遮挡':raise GenerationOccluded(str(e)) from e
            raise
        self.last_frame_origin=(l,t);self.last_frame_size=(r-l,b-t)
        if after_kind=='local':
            # Only inspect a frame that belonged to this exact temporary route.
            # Never use a temporary route for completion/scroll/download actions.
            if transition:v={'state':'unknown'}
            else:v=inspect_frame(im,count,self.root/'generation_templates')
            return None,{'state':'local_generating' if v['state']=='generating' else 'local_waiting',
                         'local_id':after_id,'discarded_transition_frame':transition}
        if transition:
            return cid,{'state':'chat_transition','discarded_transition_frame':True,
                        **({'local_transition_from':address_state(addr)[1]} if kind=='local' else {})}
        token=getattr(self,'image_turn_token',None);token=token if isinstance(token,str) else None
        v=inspect_frame(im,count,self.root/'generation_templates',force_marker=True) if token else inspect_frame(im,count,self.root/'generation_templates')
        if token and cid and count>=1 and v['state'] not in ('generating','chat_transition'):
            from image_dom import read_turn
            try:reply=read_turn(self.root,cid,token,count,background=True)
            except Exception as exc:reply={'status':type(exc).__name__}
            v['image_extension']=reply.get('status')
            v['image_reader']=str(reply.get('reader','legacy'))[:40]
            if reply.get('status')=='no_group':
                raise StageError('插件返回 no_group，浏览器仍在使用旧图片脚本。请重新加载主目录的扩展并刷新豆包。保留本批，未重发。')
            if reply.get('status')=='ok':
                require(address_state(self.address())==('chat',cid),'读取本批图片时对话变化')
                return cid,dict(state='completion_candidate',completion_evidence='extension_images',image_extension='ok',image_reader=v['image_reader'],
                    current_turn_verified=True,turn_proof=dict(method='extension_images',count=count,token=token))
        # OCR only for an idle candidate, at most once per distinct frame digest.
        if v['state']=='idle_unconfirmed' and not token:
            import hashlib
            key=hashlib.sha256(im.tobytes()).hexdigest()
            if getattr(self,'last_ocr_key',None)!=key and getattr(self,'ocr_calls',0)<6:
                self.last_ocr_key=key;self.ocr_calls=getattr(self,'ocr_calls',0)+1
                from adaptive_wait import get_ocr_engine
                self.last_ocr_result=inspect_frame(im,count,self.root/'generation_templates',ocr=get_ocr_engine())
            if getattr(self,'last_ocr_key',None)==key:v=self.last_ocr_result
        token=getattr(self,'image_turn_token',None);token=token if isinstance(token,str) else None
        if token and v.get('state')=='completion_candidate':
            try:
                from fixed_dialogs import verify_visible_reply
                verify_visible_reply(self,token,v,(l,t),frame=im)
                require(address_state(self.address())==('chat',cid),'核验本批图号时对话改变')
                v['current_turn_verified']=True
                v['turn_proof']=getattr(self,'last_turn_proof',{})
            except Exception as e:
                v={**v,'state':'idle_unconfirmed','current_turn_verified':False,'turn_check':str(e)[:250],'turn_proof':getattr(self,'last_turn_proof',{})}
        return cid,v

    def reveal_latest(self,cid,expected,origin=None):
        """Scroll only, never send or download. Verify the same chat, foreground,
        and fresh visual target immediately before acting. No alternate window."""
        origin=self.last_frame_origin if origin is None else origin
        first=expected
        require(address_state(self.address())==('chat',cid),'滚动前对话编号改变。')
        fresh_cid,fresh=self.observe(1)
        require(fresh_cid==cid,'滚动前对话编号改变。')
        if fresh.get('state')!='result_below_view':
            return {'dispatched':False,'reason':'viewport_already_changed','state':fresh.get('state')}
        if self.last_frame_origin!=origin or not stable_cue(first,fresh):
            return {'dispatched':False,'reason':'scroll_target_moved'}
        pt=(origin[0]+fresh['scroll_point'][0],origin[1]+fresh['scroll_point'][1])
        require(address_state(self.address())==('chat',cid),'滚动前对话编号改变。')
        l,t,r,b=self.g.GetClientRect(self.h)
        require(self.g.ClientToScreen(self.h,(l,t))==origin and (r-l,b-t)==self.last_frame_size,'滚动前窗口位置或大小改变。')
        self.hit(pt)
        from pywinauto import mouse
        if fresh['scroll_method']=='latest_reply_arrow':
            mouse.click(coords=pt)  # verified jump-to-latest, not a download
        else:
            require(fresh['scroll_method']=='conversation_wheel','未知滚动方式。')
            mouse.scroll(coords=pt,wheel_dist=-4)
        return {'dispatched':True,'method':fresh['scroll_method'],'point':pt,'score':fresh['scroll_score']}

MAX_REVEAL_ATTEMPTS=3

def exact_result_sample(v):
    """Only the bound, idle result card with a unique exact footer qualifies."""
    if not isinstance(v,dict):return False
    proof=v.get('turn_proof')
    if not isinstance(proof,dict) or proof.get('ocr_conflict'):return False
    if proof.get('method')=='extension_images':
        return (v.get('state')=='completion_candidate' and v.get('current_turn_verified') is True
            and v.get('completion_evidence')=='extension_images' and type(proof.get('count')) is int
            and 1<=proof['count']<=20 and bool(re.fullmatch('[0-9a-f]{20}',str(proof.get('token')))))
    ok=(proof.get('method')=='uia_footer' and proof.get('uia_matches')==1) or (
        proof.get('method') in ('ocr_exact_footer','ocr_exact_cached') and proof.get('ocr_matches')==1)
    return bool(ok and v.get('state')=='completion_candidate' and v.get('current_turn_verified') is True
                and v.get('completion_evidence') in ('single_image_system_marker','gallery_system_marker','vertical_image_stack')
                and v.get('result_marker_rect') and v.get('result_actions_rect'))

def automatic_completion(g):
    """Keep the original busy path. A fast result requires two exact checks."""
    if not isinstance(g,dict) or g.get('status')!='completion_observed' or not g.get('conversation_id'):return False
    if g.get('busy_seen') is True:return True
    samples=g.get('observations')
    return bool(g.get('busy_seen') is False and g.get('completion_basis')=='verified_fixed_turn_twice'
                and g.get('fixed_chat_id')==g['conversation_id'] and g.get('current_turn_verified') is True
                and isinstance(g.get('image_turn_token'),str) and re.fullmatch('[0-9a-f]{20}',g['image_turn_token'])
                and isinstance(samples,list) and len(samples)>=2 and all(exact_result_sample(v) for v in samples[-2:]))

def can_reobserve_completed(ctx,g):
    """Recovery only between a completed observation and the first download."""
    return bool(ctx.get('fixed_chat_id') and ctx.get('image_turn_token') and automatic_completion(g)
                and g.get('stage')=='generation_watch' and g.get('finished_at') and g.get('erp_modified') is False
                and g.get('downloaded_count')==0 and g.get('current_turn_verified') is True
                and g.get('fixed_chat_id')==g.get('conversation_id')==ctx['fixed_chat_id']
                and g.get('image_turn_token')==ctx['image_turn_token']
                and not any((ctx['job']/n).exists() for n in ('visual_download.json','erp_return','erp_submit.json')))


class BackgroundTurn:
    def __init__(self,root):
        self.root=root
        self.failures=0
    def observe(self,count):
        from image_dom import read_turn
        cid=self.conversation_id
        token=self.image_turn_token
        reply=read_turn(self.root,cid,token,count,background=True,max_wait=56)
        state=reply.get('status')
        if state=='ok':
            require((reply.get('cid'),reply.get('token'),reply.get('index'),reply.get('count'))==(cid,token,-1,count),'后台返回的对话、图号或张数不匹配')
            self.failures=0
            return cid,dict(state='completion_candidate',image_extension='ok',current_turn_verified=True,
                completion_evidence='extension_images',turn_proof=dict(method='extension_images',token=token,count=count))
        self.failures=self.failures+1 if state in ('no_extension_contact','timeout','different_browser_pairing','ambiguous') else 0
        require(self.failures<3,'后台连续三次未读到唯一修图页（%s），请检查工作台扩展连接。已保留原批次。'%state)
        return cid,dict(state='idle_unconfirmed',image_extension=state,
            **{k:reply[k] for k in ('extension_version','slot','layers','ready_layers','load_reason','layout_reader','group_count') if k in reply})

def review_fixed(ctx,uid):
    """A historical click is never a reason to enter the live generation loop."""
    from batch_paste import marker,read
    from image_dom import read_turn
    import uuid
    job=ctx['job'];root=ctx['root'];cid=ctx['fixed_chat_id'];token=ctx['image_turn_token'];n=ctx['count']
    path=job/'generation.json'
    with JobLock(ctx):
        a=load_state(ctx)
        identity=dict(job_id=job.name,product_id=ctx['product_id'],platform=ctx['platform'],
                      run_id=uid,count=n,fixed_chat_id=cid,image_turn_token=token)
        def bound(r):return all(r.get(k)==v for k,v in identity.items())
        def no_results():
            return not any((job/name).exists() for name in ('visual_download.json','erp_return','erp_submit.json')) and not any(job.glob('scheme_b_result*'))
        require(a and bound(a) and a==read(marker(ctx)) and a.get('send_dispatched') is True
                and a.get('status')=='send_dispatched_unverified' and a.get('phase')=='await_generation'
                and a.get('prompt_paste_dispatched') is True and not a.get('return_authorized')
                and not a.get('erp_modified') and no_results(),'旧发送记录或下载状态不一致，未重新操作。')
        old=read(path) if path.exists() else None
        if old is not None:
            require(bound(old) and old.get('stage')=='generation_watch' and old.get('conversation_id')==cid
                    and old.get('finished_at') and old.get('downloaded_count')==0 and old.get('erp_modified') is False
                    and (old.get('status')=='generation_unconfirmed' or can_reobserve_completed(ctx,old)),
                    '旧生成记录不属于当前任务或已有后续操作。')
        out=dict(**identity,stage='generation_watch',version='V1.12.18',status='checking_previous',
                 phase='review_previous',previous_result_only=True,resume_generation=False,conversation_id=cid,
                 busy_seen=False,started_at=now(),downloaded_count=0,erp_modified=False,observations=[],
                 current_turn_verified=False,actual_result_count_verified=False,checks=[])
        report=root/'data'/REPORT
        pending_send=bool(old and (old.get('phase') in ('confirm_dispatch','await_fixed_result') or old.get('pending_send_review')))
        out['pending_send_review']=pending_send
        retry_until=time.monotonic()+120
        for i in range(2):
            write_json(report,out)
            for attempt in range(2):
                q=read_turn(root,cid,token,n,background=True,max_wait=56)
                state=q.get('status')
                out['checks'].append(dict(status=state,reader=q.get('reader'),layout_reader=q.get('layout_reader'),boundary=q.get('boundary'),slot=q.get('slot'),layers=q.get('layers'),ready_layers=q.get('ready_layers'),load_reason=q.get('load_reason'),at=now()))
                if state not in ('timeout','no_extension_contact','different_browser_pairing') or attempt:
                    break
                write_json(report,out)
            while pending_send and not (state=='images_loading' and len(out['checks'])>=16 and all(x['status']=='images_loading' for x in out['checks'][-16:])) and state in ('marker_not_loaded','images_loading','no_images','unstable_images') and time.monotonic()<retry_until:
                require((q.get('cid'),q.get('token'),q.get('index'))==(cid,token,-1),'复核时对话或批号改变。')
                write_json(report,out)
                time.sleep(2)
                q=read_turn(root,cid,token,n,background=True,max_wait=56)
                state=q.get('status')
                out['checks'].append(dict(status=state,reader=q.get('reader'),layout_reader=q.get('layout_reader'),boundary=q.get('boundary'),slot=q.get('slot'),layers=q.get('layers'),ready_layers=q.get('ready_layers'),load_reason=q.get('load_reason'),at=now()))
            if state=='different_browser_pairing':
                out.update(status='generation_unconfirmed',phase='pairing_required',error='未收到已配对扩展的响应，只检测到其他身份。请在固定修图页点击智赢扩展并用左侧“重新配对浏览器”核对。未重发。')
                break
            if pending_send and state in ('timeout','no_extension_contact','marker_not_loaded'):
                out.update(status='generation_unconfirmed',phase='await_fixed_result',
                           error='上次已执行发送，本轮读取失败（'+state+'），未重发。确认无图且未在生成时，可点左侧“无图 · 重新复制”。')
                break
            if state=='timeout' and [x['status'] for x in out['checks']]==['timeout','timeout']:
                out.update(status='generation_unconfirmed',phase='previous_timeout',
                           error='两次读取旧批次超时，尚未确认图片结果。')
                break
            if state!='ok':
                if state not in ('marker_not_loaded','no_images','images_loading','unstable_images','duplicate_marker','duplicate_source','reply_boundary','image_after_marker','ambiguous_layers') and not str(state).startswith('image_count_'):
                    raise StageError('旧结果读取失败（'+str(state)+'），请检查配对扩展和唯一的固定修图页。未重发。')
                require((q.get('cid'),q.get('token'),q.get('index'))==(cid,token,-1),'复核旧结果时对话或批号改变。')
                out.update(status='generation_unconfirmed',phase='previous_unconfirmed',
                           error=('请重新加载智赢扩展 1.5.3 并刷新修图页。' if state=='reply_boundary' and not q.get('layout_reader') else '')+'旧批次 '+token+' 未核实 '+str(n)+' 张结果（'+str(state)+'），本轮未重新投图、未进入生成等待。')
                if state=='images_loading':
                    reason={'pending':'尚在加载','broken_or_empty':'资源为空或损坏','small_preview':'仅看到小尺寸预览','unsupported_source':'地址类型不支持'}.get(q.get('load_reason'),'未就绪')
                    out['error']='第 '+str(q.get('slot') or '?')+' 张图片'+reason+'。请先在豆包查看原批次。确认无结果且已停止生成，才点“无图 · 重新复制”。'
                if q.get('boundary')=='reply_boundary_no_images' or state=='no_images':
                    out['error']='旧回复未找到本批图片。自动重取仅一次，仍无图请核对原图和豆包输入框后使用单件重新取图。'
                break
            require((q.get('cid'),q.get('token'),q.get('count'),q.get('index'))==(cid,token,n,-1)
                    and type(q.get('count')) is int,'旧结果的对话、图号或张数不符。')
            out['observations'].append(dict(at=now(),state='completion_candidate',completion_evidence='extension_images',
                current_turn_verified=True,turn_proof=dict(method='extension_images',count=n,token=token)))
            if i==0:time.sleep(.4)
        else:
            out.update(status='completion_observed',phase='completion_observed',current_turn_verified=True,
                       completion_evidence='extension_images',completion_basis='verified_fixed_turn_twice')
            require(automatic_completion(out),'本批网页结果未通过两次核验。')
        out['finished_at']=now()
        require(load_job(root)==ctx and load_state(ctx)==a==read(marker(ctx)) and no_results()
                and (read(path) if path.exists() else None)==old,'复核期间任务发生变化，未覆盖原记录。')
        if old is not None:
            if can_reobserve_completed(ctx,old) and out['status']!='completion_observed':
                write_json(report,out)
                return out
            backup=job/('generation_before_review_'+uuid.uuid4().hex+'.json')
            write_json(backup,old)
            require(read(backup)==old,'原生成记录未备份。')
            out['previous_record']=backup.name
        write_json(path,out);write_json(report,out)
        return out


def run(root,job,uid,observer_factory=None,timeout=1200,clock=time.monotonic,sleep=time.sleep,resume=False):
    """Route fixed-dialog work before constructing any foreground observer."""
    ctx=load_job(Path(root))
    require(ctx['job'].name==job,'工作台商品已变化。')
    if ctx.get('fixed_chat_id') and observer_factory is None:
        a=load_state(ctx)
        if resume or (a and a.get('send_origin')=='external_result_verified'):
            return review_fixed(ctx,uid)
    verify_dispatch=observer_factory is None
    if observer_factory is None:observer_factory=Observer
    with JobLock(ctx):
        a=load_state(ctx);require(a and a.get('run_id')==uid and a.get('send_dispatched') is True and a.get('status')=='send_dispatched_unverified','没有本次明确点击发送的记录。')
        p=ctx['job']/'generation.json';previous={}
        if p.exists():
            require(resume,'本批已经有生成观察记录，不自动重复观察旧对话。')
            from batch_paste import read
            previous=read(p)
            require((previous.get('job_id'),previous.get('run_id'),previous.get('product_id'),previous.get('count'))==(job,uid,ctx['product_id'],ctx['count']) and (previous.get('status')=='generation_unconfirmed' or can_reobserve_completed(ctx,previous)),'只能恢复同一批尚未下载的生成监控。')
        if resume:
            from batch_paste import read
            dp=ctx['job']/'visual_download.json'
            require(not dp.exists() or not read(dp).get('click_intent'),'本批已有下载点击记录，禁止重复下载。')
        bound=previous.get('conversation_id')
        fixed=ctx.get('fixed_chat_id');token=ctx.get('image_turn_token')
        if fixed:
            require(a.get('fixed_chat_id')==fixed and a.get('image_turn_token')==token and (bound is None or bound==fixed),'本次发送与固定修图对话不一致')
            if verify_dispatch:
                from auto_draft import verified_dispatch
                require(not resume,'历史任务仅允许只读核对。')
                verified_dispatch(ctx,uid,a)
            bound=fixed
        require(bound is None or isinstance(bound,str) and re.fullmatch(r'[0-9]{8,30}',bound),'原生成记录编号无效。')
        out={'version':'V0.33B','stage':'generation_watch','run_id':uid,'job_id':job,'product_id':ctx['product_id'],'count':ctx['count'],'platform':ctx['platform'],'status':'watching','phase':'await_conversation','started_at':now(),'busy_seen':False,'formal_busy_seen':False,'local_busy_seen':False,'local_route_seen':False,'local_observation_count':0,'local_busy_carried_to_formal':False,'chat_transition_seen':False,'address_wait_count':0,'actual_result_count_verified':False,'downloaded_count':0,'erp_modified':False,'observations':[],'viewport_events':[],'focus_events':[]}
        def save():write_json(p,out);write_json(ctx['root']/'data'/REPORT,out)
        if resume:
            out.update(resume_generation=True,previous_observation={k:previous.get(k) for k in ('status','error','conversation_id','busy_seen','finished_at')},busy_seen=previous.get('busy_seen') is True)
            if bound:out['conversation_id']=bound
        if fixed:out.update(conversation_id=fixed,fixed_chat_id=fixed,image_turn_token=token)
        if fixed and verify_dispatch:out.update(phase='confirm_dispatch',input_proof=a['input_proof'])
        save();deadline=clock()+timeout;grace_deadline=min(deadline,clock()+20);streak=0;pending_since=None
        local_id=None;local_busy_continuous=False;fixed_idle_since=None;consecutive_focus_losses=0;occluded_since=None
        try:
            from deferred_images import result_observer
            ob=BackgroundTurn(ctx["root"]) if fixed and verify_dispatch else result_observer(observer_factory,ctx,resume_target(ctx,a),resume and fixed,out)
            if bound:ob.conversation_id=bound
            if fixed:
                ob.image_turn_token=token
                if resume:ob.select_fixed_resume(fixed)
            while clock()<deadline:
                from image_dom import check_batch_abort
                check_batch_abort()
                try:
                    cid,v=ob.observe(ctx['count']);state=v['state']
                    # Each fresh, identity-guarded frame proves that focus
                    # recovered. Only consecutive losses count toward the
                    # existing two-attempt recovery bound.
                    consecutive_focus_losses=0;occluded_since=None
                except GenerationOccluded:
                    # Read-only waiting only: never move or dismiss an unknown
                    # window, never reuse a frame captured while obstructed.
                    known=getattr(ob,'conversation_id',None)
                    require(bound and known==bound,'遮挡时固定对话未核实，停止。')
                    if occluded_since is None:occluded_since=clock()
                    streak=0;local_busy_continuous=False
                    out['occlusion_count']=out.get('occlusion_count',0)+1
                    out['phase']='wait_for_browser_uncovered';save()
                    if clock()-occluded_since>=20:
                        raise StageError('豆包页面持续被其他窗口遮挡；请移开遮挡窗口后继续，不会重新发送。')
                    sleep(min(.5,max(0,deadline-clock())));continue
                except GenerationFocusLost as e:
                    # Reacquire only an already bound formal chat. Never reuse
                    # old frames or steal focus after a scroll/download intent.
                    known=getattr(ob,'conversation_id',None)
                    require(bound and known==bound,'生成观察未绑定正式对话，失焦后停止。')
                    require(consecutive_focus_losses<2,'生成观察连续失焦，恢复已达上限；请保持原豆包窗口无遮挡后继续。')
                    consecutive_focus_losses+=1
                    streak=0;local_busy_continuous=False
                    event={'at':now(),'reason':'generation_focus_lost','restored':False}
                    out['focus_events'].append(event);out['phase']='restore_generation_focus';save()
                    event['restored']=bool(ob.restore_generation_focus(bound,event));save()
                    require(event['restored'],'未恢复原豆包前台。')
                    sleep(min(.5,max(0,deadline-clock())));continue
                except AddressPending as e:
                    # Browser identity guard still runs before and after every native read.
                    # Never navigate, resend, or accept an alternate conversation.
                    known=getattr(ob,'conversation_id',None)
                    if isinstance(known,str) and re.fullmatch(r'[0-9]{8,30}',known):
                        if bound is not None:require(bound==known,'观察期间对话编号改变，停止。')
                        else:bound=known;out['conversation_id']=known
                    if pending_since is None:pending_since=clock()
                    # Only explicit, continuously observed local routes get
                    # the full generation budget. Read failures remain bounded.
                    local_busy_continuous=False
                    limit=min(deadline,pending_since+5) if bound else (min(deadline,pending_since+20) if local_id else grace_deadline)
                    out['address_wait_count']+=1;streak=0
                    out['last_address_diagnostic']=e.diagnostic
                    out['observations']=(out['observations']+[{'at':now(),'state':'address_pending','reason':e.kind,'address_diagnostic':e.diagnostic}])[-100:]
                    out['phase']='address_stabilizing';save()
                    if clock()>=limit:raise StageError('豆包地址持续无法核实（'+e.kind+'）；未关闭网页、未重发。')
                    sleep(min(.5,max(0,limit-clock())))
                    continue
                pending_since=None
                detail=getattr(ob,'last_address_diagnostic',None)
                if isinstance(detail,dict):out['last_address_diagnostic']=detail
                if state in ('local_generating','local_waiting'):
                    require(not bound and not resume and cid is None,'正式对话已绑定或正在恢复，不能改为临时对话。')
                    observed_local=v.get('local_id')
                    require(isinstance(observed_local,str) and re.fullmatch(r'local_[0-9]{8,30}',observed_local),'临时对话编号无效。')
                    require(local_id is None or local_id==observed_local,'临时对话编号改变，停止。')
                    local_id=observed_local;out['local_route_seen']=True;out['local_observation_count']+=1
                    if state=='local_generating':
                        local_busy_continuous=True;out['local_busy_seen']=True
                    out['phase']='await_formal_conversation'
                    out['status']='generating' if out['local_busy_seen'] else 'watching'
                    streak=0
                    out['observations']=(out['observations']+[{'at':now(),'state':state}])[-100:]
                    save();sleep(min(2,max(0,deadline-clock())));continue
                if local_id and not cid:raise StageError('临时对话返回空白页，停止（未重发）。')
                if resume and not bound and not cid:
                    raise StageError('恢复时必须选中原商品已发送的正式对话，不接受空白新对话。')
                if bound is not None:require(cid==bound,'观察期间对话编号改变，停止。')
                if cid and bound is None:
                    transition_from=v.get('local_transition_from')
                    require(not transition_from or not local_id or transition_from==local_id,'临时对话编号改变，停止。')
                    bound=cid;out['conversation_id']=cid;out['phase']='watch_conversation'
                    if local_id:
                        out['chat_transition_seen']=True
                        # Same guarded window, same local route, no observation
                        # gap or intervening fresh/other route; formal ID is
                        # required before a completion can ever be accepted.
                        if local_busy_continuous:
                            out['busy_seen']=True;out['local_busy_carried_to_formal']=True
                if state=='chat_transition':out['chat_transition_seen']=True
                if cid and cid==bound and state=='generating':out['busy_seen']=True;out['formal_busy_seen']=True;out['phase']='watch_generation'
                if fixed and verify_dispatch and not out['busy_seen'] and clock()>=grace_deadline:
                    out['phase']='await_fixed_result'
                out['observations']=(out['observations']+[{'at':now(),'state':state,**{k:w for k,w in v.items() if k not in ('state','local_transition_from')}}])[-100:]
                recent=out['observations'][-16:]
                if len(recent)==16 and all(x.get('image_extension')=='images_loading' for x in recent):
                    save()
                    raise StageError('已找到本批标记，连续16次无法核实图片。第%s张，原因 %s，扩展 %s。请保留原任务并导出详细诊断包，未重发。'%(v.get('slot','?'),v.get('load_reason','unknown'),v.get('extension_version','未知')))
                if state=='result_below_view' and bound and cid==bound and (ctx['count']==1 or v.get('scroll_method')=='latest_reply_arrow') and (out['busy_seen'] or resume or (fixed and v.get('scroll_method')=='latest_reply_arrow')):
                    streak=0
                    if fixed and len(out['viewport_events'])>=MAX_REVEAL_ATTEMPTS and v.get('image_extension')=='reload_extension_1.5':
                        raise StageError('请重新加载工作台 amazon_dom_extension 1.5.0 并刷新固定修图页，再继续，未重发')
                    require(len(out['viewport_events'])<MAX_REVEAL_ATTEMPTS,'结果仍被输入框遮挡；已尝试自动滚动，请使用向下箭头后恢复本任务（未重发）。')
                    event={'at':now(),'intent':True,'method':v.get('scroll_method'),'dispatched':False}
                    out['viewport_events'].append(event);out['phase']='reveal_latest_result';save()
                    try:result=ob.reveal_latest(cid,v)
                    except GenerationFocusLost:
                        event.update(reason='focus_lost_before_scroll');save()
                        streak=0;sleep(.5);continue
                    require(isinstance(result,dict),'滚动结果未核实。')
                    event.update(result);save()
                    sleep(min(1.1,max(0,deadline-clock())))
                    continue
                if fixed and state=='idle_unconfirmed' and (out['busy_seen'] or resume) and not verify_dispatch:
                    if fixed_idle_since is None:fixed_idle_since=clock()
                    if clock()-fixed_idle_since>=90:raise StageError('豆包已空闲，但90秒内未核实本轮完成图号和对应结果位置；请检查最新回复，不下载历史图片、不重新发送。')
                else:fixed_idle_since=None
                # A fast answer can arrive before the first observation. Only
                # accept it in the original fixed chat with the exact unique
                # 20-character token on two consecutive verified result cards.
                fast=bool(fixed and isinstance(token,str) and re.fullmatch('[a-f0-9]{20}',token)
                          and exact_result_sample(v))
                if (bound and cid==bound and (out['busy_seen'] or resume or fast)
                        and state=='completion_candidate' and (not fixed or v.get('current_turn_verified') is True)):
                    streak+=1
                else:streak=0
                if streak>=2:
                    if out['busy_seen']:
                        basis='observed_local_busy_then_formal_complete' if out['local_busy_carried_to_formal'] and not out['formal_busy_seen'] else 'observed_busy_then_complete'
                    elif fast and all(exact_result_sample(x) for x in out['observations'][-2:]):
                        basis='verified_fixed_turn_twice'
                    else:basis='operator_selected_current_chat'
                    out.update(status='completion_observed',phase='completion_observed',completion_evidence=v['completion_evidence'],
                               current_turn_verified=bool(fixed and v.get('current_turn_verified')),
                               completion_basis=basis,finished_at=now());save();return out
                out['status']='generating' if out['busy_seen'] else 'watching';save();sleep(min(.25 if state=='chat_transition' else 2 if out['busy_seen'] else .75,max(0,deadline-clock())))
            out.update(status='generation_unconfirmed',error='等待超时；豆包仍未提供正式对话编号，未下载或重发。' if local_id and not bound else '等待超时；未同时观察到同一对话的生成中与完成状态。未重发。')
        except Exception as e:
            out.update(status='generation_unconfirmed',error=str(e)[:400])
            if isinstance(e,AddressRejected):out['last_address_diagnostic']=e.diagnostic
        out['finished_at']=now();save();return out

def main():
    p=argparse.ArgumentParser();p.add_argument('--job',required=True);p.add_argument('--run-id',required=True);p.add_argument('--resume',action='store_true');a=p.parse_args()
    try:return 0 if run(ROOT,a.job,a.run_id,resume=a.resume)['status']=='completion_observed' else 2
    except Exception as e:write_json(ROOT/'data'/REPORT,{'version':'V0.33B','job_id':a.job,'run_id':a.run_id,'status':'generation_unconfirmed','error':str(e)[:400]});return 2
if __name__=='__main__':sys.exit(main())
