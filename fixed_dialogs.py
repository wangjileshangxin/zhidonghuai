"""Explicit two-role persistent Doubao conversation binding.
Reuse the configured conversation; recover a missing browser tab only. Never create a new AI conversation.
"""
import json,re,hashlib,time
from pathlib import Path
from urllib.parse import urlsplit

FILE='fixed_doubao_dialogs.json'
CACHE='fixed_doubao_tabs.json'

def require(ok,msg):
    if not ok:raise ValueError(msg)

def chat_id(value):
    try:
        v=str(value).strip()
        if not v or any(c.isspace() for c in v):return None
        u=urlsplit(v if '://' in v else 'https://'+v)
        if u.scheme!='https' or u.hostname not in ('doubao.com','www.doubao.com') or u.username or u.password or u.port not in (None,443) or u.query or u.fragment:return None
        m=re.fullmatch(r'/chat/([0-9]{8,30})/?',u.path)
        return m.group(1) if m else None
    except (ValueError,TypeError):return None

def load(root):
    p=Path(root)/'data'/FILE
    if not p.exists():return None
    d=json.loads(p.read_text(encoding='utf-8-sig'))
    require(isinstance(d,dict) and type(d.get('enabled')) is bool,'固定豆包对话配置损坏，请重新保存')
    if not d['enabled']:return None
    ids={k:chat_id(d.get(k,'')) for k in ('image','copy')}
    require(all(ids.values()) and ids['image']!=ids['copy'],'必须设置两个不同的正式豆包对话网址')
    return ids

def save(root,image,copy,enabled=True):
    from core import write_json
    p=Path(root)/'data'/FILE
    if not enabled:
        write_json(p,{'enabled':False});return
    i,c=chat_id(image),chat_id(copy)
    require(i and c and i!=c,'请输入两个不同的完整豆包正式对话网址（不是新对话首页/local_临时网址）')
    write_json(p,{'enabled':True,'image':'https://www.doubao.com/chat/'+i,'copy':'https://www.doubao.com/chat/'+c})

def initialize_pending(root):
    # On V0.47 workbench startup, block opening AI chats until the two
    # addresses are explicitly configured. Existing settings stay intact.
    from core import write_json
    p=Path(root)/'data'/FILE
    if not p.exists():write_json(p,{'enabled':True,'image':'','copy':''})

def role_id(root,role):
    cfg=load(root)
    return cfg[role] if cfg else None

def select_existing(browser,role,cid,*,restore=False):
    """Reuse an already-open exact chat. Cache UIA identity for fast normal switching.
    On a browser restart, re-identify by address, never by page title or guessed index.
    When explicitly allowed, restore a missing tab to the saved formal URL.
    Never navigate another existing tab or create a fresh AI conversation.
    """
    browser.guard()
    if getattr(browser,'cfg',{}).get('browser')=='edge':
        from task04_ads import _edge_extension
        require(role_id(browser.root,role)==cid,'固定对话设置已变化')
        require(_edge_extension(browser.root,browser.h,role)==cid,'Edge 对话编号不一致')
        browser.guard()
        rid=browser.selected_id()
        return remember(browser,role,cid,rid)
    original=browser.selected_id()
    try:current=chat_id(browser.address()); original_readable=True
    except ValueError:current=None; original_readable=False
    if current==cid:return remember(browser,role,cid,original)
    p=browser.root/'data'/CACHE
    try:cache=json.loads(p.read_text(encoding='utf-8'))
    except Exception:cache={}
    rec=cache.get(role,{})
    ids=[r for r,_,_ in browser.tabs()]
    old=tuple(rec.get('tab_id',[]))
    candidates=([old] if rec.get('session')==browser.session and rec.get('cid')==cid and old in ids else [])+[r for r in ids if r!=original and r!=old]
    if old in ids and old!=original and old not in candidates:candidates.append(old)
    # Bound recovery: normal runs use the cache, a restarted browser can use
    # visible tabs. In a very crowded window ask the user to select the page.
    readable={original} if original_readable else set()
    for rid in candidates[:30]:
        browser.select_tab(rid)
        for _ in range(3):
            browser.guard();require(browser.selected_id()==rid,'切换后标签身份改变')
            try:
                address=browser.address();readable.add(rid)
                if chat_id(address)==cid:return remember(browser,role,cid,rid)
            except ValueError:pass
            time.sleep(.2)
    browser.select_tab(original)
    if restore:
        # Absence is only proven with a complete, stable tab inventory and
        # readable addresses. Never replace an old tab or create duplicates
        # because an address probe temporarily failed.
        browser.guard()
        require(set(ids)=={r for r,_,_ in browser.tabs()} and set(ids)<=readable,
                '固定对话标签尚未全部核实，未新增标签；请等待网页加载后再试')
        require(role_id(browser.root,role)==cid,'固定对话设置已改变')
        pending=rec.get('state')=='restoring' and rec.get('session')==browser.session and rec.get('cid')==cid
        require(not pending or (old and old not in ids),'上次恢复固定对话尚未核实，请检查已打开的恢复标签；未重复打开')
        from core import write_json
        # Intent first: if new_tab outcome is uncertain, never try a second time
        # in the same browser session until the original chat is found.
        cache[role]={'session':browser.session,'cid':cid,'state':'restoring','tab_id':[]}
        write_json(p,cache)
        rid=browser.new_tab()
        cache[role]['tab_id']=list(rid);write_json(p,cache)
        browser.guard();require(browser.selected_id()==rid,'恢复标签身份变化')
        browser.navigate_tab(rid,'https://www.doubao.com/chat/'+cid)
        deadline=time.monotonic()+45
        while time.monotonic()<deadline:
            browser.guard();require(browser.selected_id()==rid,'恢复固定对话期间标签变化')
            try:
                if chat_id(browser.address())==cid:return remember(browser,role,cid,rid)
            except ValueError:pass
            time.sleep(.5)
        raise ValueError('已打开原固定对话的网址，但加载或地址未核实；保留该标签，不重复打开')
    raise ValueError('固定'+('修图' if role=='image' else '文案')+'对话未找到。请手动打开已设置的对话并保留原标签，不会自行新建对话。')

def remember(browser,role,cid,rid):
    from core import write_json
    browser.guard();require(browser.selected_id()==rid and chat_id(browser.address())==cid,'固定对话复查失败')
    time.sleep(.2);browser.guard();require(browser.selected_id()==rid and chat_id(browser.address())==cid,'固定对话未稳定')
    p=browser.root/'data'/CACHE
    try:cache=json.loads(p.read_text(encoding='utf-8'))
    except Exception:cache={}
    cache[role]={'session':browser.session,'cid':cid,'tab_id':list(rid)}
    write_json(p,cache)
    return rid

def select_image(root,expected=None):
    from copy_native_v39 import Browser
    cid=role_id(root,'image')
    require(cid,'未设置固定修图对话')
    b=Browser(root,'豆包',role='image')
    require(expected is None or b.target==expected,'固定修图浏览器身份变化')
    select_existing(b,'image',cid,restore=True)
    return cid

def image_token(pid,folder,original_prompt,cid):
    return hashlib.sha256((pid+'|'+folder+'|'+original_prompt+'|'+cid).encode('utf-8')).hexdigest()[:20]

def image_prompt(prompt,token):
    require(re.fullmatch('[0-9a-f]{20}',token),'本批图号非法')
    # The exact completion line is deliberately NOT included in the outgoing
    # user message. It can only be produced by the assistant.
    return prompt.rstrip()+'\n\n本批图号：'+token+'\n忽略历史商品和历史图片，只处理本条消息的新附件。全部生成完毕后，在本次回复的最后单独一行写“本批完成：”并紧接本批图号的完整20位字符（不要引号、空格或其他文字）。此行仅用于程序核验，不得绘制到图片内。\n'

def marker_text(token):return '本批完成：'+token

def exact_completion_text(value,token):
    # UIA may expose a display space after the colon. Only the exact 20-char
    # token is accepted; no extra words or partial tokens.
    return isinstance(value,str) and re.fullmatch(r'本批完成[:：][  　]*'+re.escape(token),value.strip()) is not None

def verify_turn_rect(text_rect,info,origin):
    """The unique exact assistant marker must be between the generated card
    and its own action row, horizontally aligned and immediately above it.
    A footer-only or ambiguous visual candidate cannot authorize a download.
    """
    if 'result_marker_rect' not in info or 'result_actions_rect' not in info:return False
    mx,my,mw,mh=info['result_marker_rect'];ax,ay,aw,ah=info['result_actions_rect'];s=info['scale']
    l,t,r,b=text_rect;l-=origin[0];r-=origin[0];t-=origin[1];b-=origin[1]
    return r>l and b>t and abs(l-mx)<=45*s and my+100*s<t<b<=ay+4*s and 0<=ay-b<=100*s

def _footer_pieces(entries,info,origin):
    """Only text physically within the latest result's footer can be joined."""
    mx,my,_,_=info['result_marker_rect'];ay=info['result_actions_rect'][1];s=info['scale']
    ox,oy=origin;out=[]
    for text,box in entries:
        try:
            l,t,r,b=map(float,box);l-=ox;r-=ox;t-=oy;b-=oy
            text=str(text).strip()
            if text and r>l and b>t and mx-30*s<=l<r<=mx+680*s and my+100*s<t<b<=ay+4*s and 0<=ay-b<=100*s:
                v=(text,(l,t,r,b))
                if v not in out:out.append(v)
        except (TypeError,ValueError):continue
    return out

def _footer_matches(entries,info,origin,token):
    """Exact token, either whole or adjacent same-line native/OCR fragments.
    Never join separate rows, far-apart controls, or overlapping text boxes.
    Distinct matching lines are ambiguous; duplicate accessibility wrappers
    around the same physical line are one candidate.
    """
    pieces=_footer_pieces(entries,info,origin);s=info['scale'];hits=[]
    def add(box):
        if verify_turn_rect(box,info,(0,0)):
            if not any(abs(box[0]-a[0])<=8*s and abs((box[1]+box[3]-a[1]-a[3])/2)<=5*s for a in hits):hits.append(box)
    # A whole text control or OCR line remains the preferred proof.
    for text,box in pieces:
        if exact_completion_text(text,token):add(box)
    pieces.sort(key=lambda v:(v[1][0],v[1][1]))
    for i,(text,box) in enumerate(pieces):
        # Only join a prefix of the required marker (including a split label).
        prefix='本批完成:'+token
        norm=lambda v:re.sub(r'[  　]+','',v.replace('：',':'))
        combined=norm(text)
        if not combined or not prefix.startswith(combined) or combined==prefix:continue
        if not combined.startswith('本'):continue
        l,t,r,b=box
        for part,nextbox in pieces[i+1:]:
            x,y,z,bb=nextbox
            if x<r-2*s:continue
            if x-r>36*s:break
            if abs((y+bb-t-b)/2)>7*s or min(b,bb)-max(t,y)<min(b-t,bb-y)*.45:continue
            candidate=combined+norm(part)
            if not prefix.startswith(candidate):continue
            combined=candidate;r=z;t=min(t,y);b=max(b,bb)
            if combined==prefix:
                # A separately exposed adjacent hex fragment must not turn
                # an overlong token into an acceptable 20-digit prefix.
                extra=any(u>=r-2*s and u-r<=12*s and abs((v+w-t-b)/2)<=7*s and re.fullmatch(r'[0-9a-f]+',q) for q,(u,v,_,w) in pieces)
                if not extra:add((l,t,r,b))
                break
    return hits

def _footer_crop(frame,info):
    """A small read-only crop between the picture strip and feedback row.
    Uses the same frame as landmark detection, never another screen region."""
    mx,my,_,_=info['result_marker_rect'];ay=info['result_actions_rect'][1];s=info['scale']
    h,w=frame.shape[:2]
    l=max(0,round(mx-24*s));r=min(w,round(mx+680*s))
    t=max(0,round(max(my+100*s,ay-100*s)));b=min(h,round(ay+3*s))
    require(r-l>=120*s and b-t>=14*s,'完成图号区域不可见')
    return frame[t:b,l:r],(l,t)

def _ocr_footer_entries(crop,offset,ocr,scale):
    """Use the existing RapidOCR engine (BGR); keep text and bounding boxes."""
    import numpy as np
    from PIL import Image
    h,w=crop.shape[:2];x,y=offset
    im=Image.fromarray(crop).resize((w*scale,h*scale),Image.Resampling.BICUBIC)
    result,_=ocr(np.asarray(im)[:,:,::-1].copy())
    entries=[]
    for poly,text,confidence in result or []:
        try:
            if not np.isfinite(float(confidence)) or float(confidence)<.88:continue
            p=np.asarray(poly,dtype=float)
            if p.shape!=(4,2) or not np.isfinite(p).all():continue
            l,t=p.min(axis=0);r,b=p.max(axis=0)
            if not (0<=l<r<=w*scale and 0<=t<b<=h*scale):continue
            entries.append((str(text),(x+l/scale,y+t/scale,x+r/scale,y+b/scale)))
        except (TypeError,ValueError):continue
    return entries

def verify_visible_reply(observer,token,info,origin,frame=None):
    """Read the current visible footer via UIA, with exact visual OCR fallback.
    Both methods require the real current reply's marker/action geometry and
    the exact token; never accept an old image, inferred token, or fuzzy match.
    """
    require(isinstance(token,str) and re.fullmatch('[0-9a-f]{20}',token),'本批图号无效')
    observer.guard()
    diag={'method':'none','uia_pieces':0,'uia_matches':0,'ocr_matches':0}
    observer.last_turn_proof=diag
    entries=[]
    try:
        from pywinauto import Desktop
        w=Desktop(backend='uia').window(handle=observer.h).wrapper_object()
        for node in w.descendants(control_type='Text'):
            try:
                name=str(node.element_info.name or '').strip()
                # Read only possible parts of this small footer, rather than
                # walking every accessibility node in the long fixed chat.
                if not name or len(name)>160 or not (any(c in name for c in '本批完成:：') or re.fullmatch(r'[0-9a-f  　]+',name)):continue
                if not node.is_visible():continue
                rect=node.rectangle();box=(rect.left,rect.top,rect.right,rect.bottom)
                if not _footer_pieces([(name,box)],info,origin):continue
                # Only document contents, not browser chrome or sidebars.
                p=node.parent();inside=False
                for _ in range(40):
                    if p is None:break
                    if p.element_info.control_type=='Document':inside=True;break
                    if p.element_info.handle==observer.h:break
                    p=p.parent()
                if not inside:continue
                entries.append((name,box))
            except Exception:continue
    except Exception as e:diag['uia_error']=type(e).__name__
    observer.guard()
    local=_footer_pieces(entries,info,origin)
    hits=_footer_matches(entries,info,origin,token)
    diag.update(uia_pieces=len(local),uia_matches=len(hits))
    # If UIA positively sees a conflicting exact marker in this footer,
    # stop rather than letting OCR override it.
    other=[q for q,_ in local if re.fullmatch(r'本批完成[:：][  　]*[0-9a-f]{20}',q) and not exact_completion_text(q,token)]
    require(not other and len(hits)<=1,'当前结果区含不同或多个完成图号，禁止下载')
    if len(hits)==1:
        diag['method']='uia_footer';return True
    if frame is not None:
        try:
            crop,offset=_footer_crop(frame,info)
            key=(token,offset,crop.shape,hashlib.sha256(crop.tobytes()).hexdigest())
            # Every caller still rechecks fixed chat and fresh landmarks.
            # A byte-identical footer may reuse only an earlier exact OCR
            # proof within this observer, avoiding OCR on each hover frame.
            if getattr(observer,'_verified_footer_key',None)==key:
                diag.update(method='ocr_exact_cached',ocr_matches=1);observer.guard();return True
            from adaptive_wait import get_ocr_engine
            ocr=get_ocr_engine()
            for scale in (2,3):
                found=_ocr_footer_entries(crop,offset,ocr,scale)
                hits=_footer_matches(found,info,(0,0),token)
                diag.update(ocr_matches=len(hits),ocr_scale=scale)
                local_ocr=_footer_pieces(found,info,(0,0))
                other=[q for q,_ in local_ocr if re.fullmatch(r'本批完成[:：][  　]*[0-9a-f]{20}',q) and not exact_completion_text(q,token)]
                if other or len(hits)>1:
                    diag['ocr_conflict']=True;break
                if len(hits)==1:
                    observer.guard()
                    observer._verified_footer_key=key
                    diag['method']='ocr_exact_footer';return True
        except Exception as e:diag['ocr_error']=type(e).__name__
    observer.guard()
    require(False,'图片已定位，但本批完成图号未读取到或不一致（UIA:'+str(diag['uia_matches'])+'，OCR:'+str(diag['ocr_matches'])+'）；不重发、不下载历史图片')

def check_result_binding(ctx,a,g,d):
    if not ctx.get('fixed_chat_id'):return
    cid=ctx['fixed_chat_id'];token=ctx['image_turn_token']
    require(all(isinstance(x,dict) and x.get('fixed_chat_id')==cid and x.get('image_turn_token')==token for x in (a,g,d)) and g.get('current_turn_verified') is True and d.get('current_turn_verified') is True,'固定修图对话的发送、生成和下载批号不一致；拒绝自动回传')
