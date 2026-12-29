"""Conservative one-shot visual Send for a newly composed Doubao draft.
Only ordinary foreground UI, no browser internals. Evidence is not server receipt.
"""
import time, re, unicodedata
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
from image_stage import require
from adaptive_wait import delay_for
ROOT=Path(__file__).resolve().parent


def _match(gray, ref, scale):
    h,w=ref.shape; w,h=round(w*scale),round(h*scale)
    if min(w,h)<2 or h>gray.shape[0] or w>gray.shape[1]:return None
    r=cv2.matchTemplate(gray,cv2.resize(ref,(w,h)),cv2.TM_CCOEFF_NORMED)
    _,score,_,(x,y)=cv2.minMaxLoc(r)
    return float(score),(x,y,w,h)


def _cards(gray, x, y, right, scale):
    # Only the visible, single-row thumbnail layout observed on the user's page.
    # The first row must start just above the left toolbar edge and have uniform spacing.
    left=max(0,x-round(14*scale)); top=max(0,y-round(700*scale));
    roi=gray[top:max(top,y-round(65*scale)),left:right]
    if not roi.size:return []
    mask=(roi<248).astype('uint8')*255
    contours,_=cv2.findContours(mask,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)
    boxes=[]
    for c in contours:
        a,b,w,h=cv2.boundingRect(c)
        if not (51*scale<=w<=64*scale and 51*scale<=h<=64*scale and .9<=w/h<=1.1):continue
        patch=roi[b+max(1,round(5*scale)):b+h-max(1,round(5*scale)),a+max(1,round(5*scale)):a+w-max(1,round(5*scale))]
        if not patch.size or (patch<195).mean()<.035:continue
        boxes.append((a+left,b+top,w,h))
    # Deduplicate the inner and outer borders of the same card.
    unique=[]
    for b in sorted(boxes,key=lambda b:(-b[2]*b[3],b[0])):
        if not any(abs(b[0]-q[0])<8*scale and abs(b[1]-q[1])<8*scale for q in unique):unique.append(b)
    rows=[]
    for anchor in unique:
        if abs(anchor[0]-x)>16*scale:continue
        row=sorted([b for b in unique if abs(b[1]-anchor[1])<=5*scale],key=lambda b:b[0])
        if row and row[0]==anchor and all(58*scale<=v[0]-u[0]<=75*scale for u,v in zip(row,row[1:])):
            if not any(row==old for old in rows):rows.append(row)
    return rows[0] if len(rows)==1 else []


def inspect_frame(rgb, templates=ROOT/'send_templates', diagnostics=None,anchor=None,bound_cards=None):
    rgb=np.asarray(rgb,dtype=np.uint8);gray=cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
    H,W=gray.shape
    if diagnostics is None:diagnostics={}
    diagnostics.update(gate='composer_size',frame_size=[W,H])
    if W<500 or H<300:return None
    refs={k:np.asarray(Image.open(Path(templates)/(k+'.png')).convert('L')) for k in ('toolbar','send','footer6')}
    y0=int(H*.55); candidates=[];progress=0
    def note(rank,gate,**kwargs):
        nonlocal progress
        if rank>=progress:progress=rank;diagnostics.update(gate=gate,**kwargs)
    for s in (.65,.75,.85,.9,1.,1.1,1.15,1.25,1.4,1.5,1.75,2.):
        if anchor:
            ax,ay,scale=anchor
            if abs(s-scale)>.12:continue
            left=max(0,ax-round(20*s));top=max(y0,ay-round(36*s))
            region=gray[top:ay+round(55*s),left:ax+round(72*s)]
            a=_match(region,refs['toolbar'][:,:44],s)
            if not a or a[0]<.9:continue
            val,(xx,yy,ww,hh)=a
            a=val,(xx+left,yy+top-y0,ww,hh)
        else:a=_match(gray[y0:,:],refs['toolbar'],s)
        if a is None or a[0]<.85:
            note(1,'toolbar_not_matched',toolbar_score=round(a[0],3) if a else 0);continue
        score,(x,y,w,h)=a;y+=y0
        note(2,'send_button_not_matched',toolbar_score=round(score,3),toolbar_rect=[x,y,w,h],scale=s)
        # Send lies to the right of the toolbar on the very same row.
        l=x+w; t=max(0,y-round(18*s)); b=min(H,y+h+round(18*s))
        z=_match(gray[t:b,l:],refs['send'],s)
        if z is None or z[0]<.88:
            note(2,'send_button_not_matched',send_score=round(z[0],3) if z else 0);continue
        ss,(sx,sy,sw,sh)=z;sx+=l;sy+=t
        note(3,'send_button_wrong_location',send_score=round(ss,3),toolbar_score=round(score,3),toolbar_rect=[x,y,w,h],scale=s)
        if abs((sy+sh/2)-(y+h/2))>9*s:continue
        if not (550*s<=sx-x<=1600*s):continue
        patch=rgb[sy:sy+sh,sx:sx+sw].astype('int16');r,g,bl=patch.transpose(2,0,1)
        blue=(bl>170)&(bl-r>85)&(bl-g>35)
        note(4,'send_button_not_blue',blue_ratio=round(float(blue.mean()),3),send_score=round(ss,3),toolbar_score=round(score,3),toolbar_rect=[x,y,w,h],scale=s)
        if blue.mean()<.30:continue
        # The user-observed composer has a top outline above the thumbnails.
        if bound_cards is not None:
            cards=bound_cards;method='edge_dom'
            if not cards or not all(x-40*s<=l and l+cw<=sx+sw+40*s and 0<=t<t+ch<=y-25*s
                                    for l,t,cw,ch in cards):continue
        else:cards=_cards(gray,x,y,sx+sw,s);method='original_contours'
        if not cards and score>=.95 and ss>=.96:
            from send_evidence import anchored_cards
            cards=anchored_cards(rgb,x,y,sx+sw,s);method='anchored_rounded_cards'
        note(5,'attachment_outline_not_matched',visible_thumbnail_count=len(cards),toolbar_score=round(score,3),toolbar_rect=[x,y,w,h],scale=s,send_score=round(ss,3))
        if not cards:continue
        cy=min(c[1] for c in cards); top=max(0,cy-round(25*s)); stop=max(top,cy-round(5*s))
        edge=rgb[top:stop,x:min(W,sx+sw-round(20*s))].astype('int16')
        note(6,'composer_border_not_matched',visible_thumbnail_count=len(cards),card_locator=method,toolbar_score=round(score,3),toolbar_rect=[x,y,w,h],scale=s,send_score=round(ss,3))
        if bound_cards is None:
            if not edge.size:continue
            rr,gg,bb=edge.transpose(2,0,1)
            if ((bb-rr>12)&(gg-rr>5)).mean(axis=1).max()<.45:continue
        note(7,'attachment_position_invalid',toolbar_score=round(score,3),toolbar_rect=[x,y,w,h],scale=s,send_score=round(ss,3))
        if bound_cards is None and cy+cards[0][3]>=y-round(60*s):continue
        footer_box=(max(0,x-round(5*s)),max(0,y-round(105*s)),min(W,sx+sw),max(0,y-round(8*s)))
        fx,fy,fr,fb=footer_box; footer=gray[fy:fb,fx:fr]
        f6=_match(footer,refs['footer6'],s)
        candidates.append((min(score,ss),{'point':(sx+sw//2,sy+sh//2),'cards':cards,'count':len(cards),'toolbar_score':round(score,3),'send_score':round(ss,3),'footer_box':footer_box,'footer6_score':round(f6[0],3) if f6 else 0,'scale':s,'composer_rect':(x,cy,sx+sw,sy+sh),'card_locator':method}))
    if not candidates:return None
    candidates.sort(key=lambda q:q[0],reverse=True);best=candidates[0][1]
    if any(abs(q['point'][0]-best['point'][0])>12 or abs(q['point'][1]-best['point'][1])>12 for _,q in candidates[1:]):
        diagnostics['gate']='ambiguous_send_buttons';return None
    diagnostics.update(gate='visual_located',toolbar_score=best['toolbar_score'],send_score=best['send_score'],visible_thumbnail_count=best['count'],card_locator=best['card_locator'])
    return best


def normalized(text):return ''.join(c for c in unicodedata.normalize('NFKC',text) if c.isalnum())
def footer_expected(count):return normalized(f'本次任务共 {count} 张原始图片，仅处理本批，按顺序一图一结果，不拼图、不漏图、不重复。')
def footer_matches(text,count):return footer_expected(count) in normalized(text)

def verify_footer(rgb,v,count,ocr=None):
    # Exact screenshot template is only valid for the six-image footer shown by user.
    if count==6 and v['footer6_score']>=.96:return 'six_image_footer_template'
    l,t,r,b=v['footer_box'];patch=rgb[t:b,l:r]
    if ocr is None:
        from adaptive_wait import get_ocr_engine
        ocr=get_ocr_engine()
    result,_=ocr(cv2.resize(patch[:,:,::-1].copy(),None,fx=2,fy=2))
    text=''.join(str(t) for _,t,s in (result or []) if float(s)>=.75)
    if footer_matches(text,count):return 'footer_ocr'
    from send_evidence import wide_footer
    return wide_footer(rgb,v,count,ocr,footer_expected)


def stable(a,b):
    if a.shape!=b.shape:return False
    return float((np.max(np.abs(a.astype('int16')-b.astype('int16')),axis=2)>25).mean())<=.004


class SendCheck:
    def __init__(self,adapter):
        self.a=adapter;self.focus_events=[];self.observations=[];self.last_diagnostic={};self.last_preview=None;self.scroll_candidate=None;self.scroll_events=[];self.image_turn_token=None
    def ensure_foreground(self):
        # Recovery is only allowed during pre-Send observation, never after intent.
        a=self.a;current=a.select(a.cfg)
        require(current==a.target,'目标浏览器身份已变化，未切换或发送。')
        foreground=a.g.GetForegroundWindow()
        if foreground==a.h and not a.g.IsIconic(a.h):return False
        require(len(self.focus_events)<3,'发送前焦点恢复次数已达上限，未发送。')
        from task04_focus import bring_browser
        event={'foreground_before':foreground,'target_hwnd':a.h,'target_pid':a.target['pid']}
        self.focus_events.append(event)
        try:
            event['restored']=bool(bring_browser(a.target,event))
            require(event['restored'],'无法恢复原浏览器前台，未发送。')
            a.identity_guard()
        except Exception as e:
            event['error']=str(e)[:300];raise
        return True
    def capture(self):
        from PIL import ImageGrab
        a=self.a;a.guard();require(a.empty_address(),'当前不是本次豆包新对话。')
        l,t,r,b=a.g.GetClientRect(a.h);l,t=a.g.ClientToScreen(a.h,(l,t));r,b=a.g.ClientToScreen(a.h,(r,b))
        im=np.array(ImageGrab.grab(bbox=(l,t,r,b),all_screens=True).convert('RGB'))
        a.guard();require(a.empty_address(),'豆包地址变化。');require(im.shape[:2]==(b-t,r-l),'浏览器截图尺寸异常。')
        return im,(l,t)
    def check_editor(self,count):
        text=getattr(self,'expected_draft',None)
        cid=getattr(self.a,'fixed_chat_id',None)
        if not text or not cid:return None
        from send_evidence import fixed_footer_matches
        require(fixed_footer_matches(text,count,self.image_turn_token,footer_expected),'任务图号或数量不一致')
        from doubao_draft_bridge import verify_draft
        diag={"image_only":True}
        try:
            verify_draft(self.a.root,'https://doubao.com/chat/'+cid,text,diag,timeout=2)
        except Exception:
            state=diag.get('state','unavailable')
            self.last_diagnostic['editor_state']=state
            self.last_diagnostic['editor_compare']={k:diag[k] for k in ('first_difference','expected_normalized_chars','actual_normalized_chars') if k in diag}
            if state=='text_mismatch':
                self.editor_bound=True
                self.last_diagnostic['repairable_image']=diag.get('repairable_image',False)
                self.last_diagnostic['editor_digest']=diag.get('actual_sha256')
            # A visible footer cannot establish that the rest of the prompt survived.
            # Allow the paired extension to reconnect on the next observation.
            return False
        self.editor_bound=True
        return True
    def observe(self,count):
        self.last_diagnostic={};self.scroll_candidate=None;self.last_preview=None
        rgb,origin=self.capture();options={}
        if getattr(self.a,'dom_preview',False) is True:
            bound=self.a.send_cards(rgb.shape)
            if not bound or len(bound)!=count:
                self.last_diagnostic.update(gate='attachment_count_mismatch',visible_thumbnail_count=len(bound or []))
                return None
            fresh,new_origin=self.capture()
            if new_origin!=origin or fresh.shape!=rgb.shape:return None
            rgb=fresh;options['bound_cards']=bound
        v=inspect_frame(rgb,self.a.root/'send_templates',diagnostics=self.last_diagnostic,**options)
        if not v and self.image_turn_token and self.last_diagnostic.get('gate')!='ambiguous_send_buttons':
            g=getattr(self.a,'last_composer_geometry',None)
            if isinstance(g,dict) and tuple(g.get('screen_origin',()))==tuple(origin) and getattr(self.a,'cfg',{}).get('browser')=='edge':
                x,y,w,h=g['toolbar_rect']
                v=inspect_frame(rgb,self.a.root/'send_templates',diagnostics=self.last_diagnostic,anchor=(x,y,w/328),**options)
                if v:self.last_diagnostic['toolbar_locator']='composer_plus'
        # Retain only a bounded composer crop in memory; never save account,
        # sidebar, address bar, or the entire browser screenshot.
        if v:
            l,t,r,b=v['composer_rect'];self.last_preview=rgb[max(0,t-20):min(rgb.shape[0],b+10),max(0,l-12):min(rgb.shape[1],r+12)].copy()
        else:
            self.last_preview=None
            tr=self.last_diagnostic.get('toolbar_rect')
            if tr and self.last_diagnostic.get('toolbar_score',0)>=.95:
                x,y,w,h=tr;s=self.last_diagnostic.get('scale',1)
                # Crop the lower composer band only when the toolbar was located.
                self.last_preview=rgb[max(0,y-round(310*s)):min(rgb.shape[0],y+h+10),max(0,x-12):min(rgb.shape[1],x+round(1130*s))].copy()
        if not v:return None
        self.last_diagnostic.update(visible_thumbnail_count=v['count'],expected_attachment_count=count)
        if v['count']!=count:self.last_diagnostic['gate']='attachment_count_mismatch';return None
        from attachment_check import upload_evidence
        upload=upload_evidence(rgb,v['cards'],count)
        self.last_diagnostic.update(upload_state=upload['upload_ui_state'],loading_thumbnail_count=upload['loading_thumbnail_count'])
        if not upload['upload_ui_clear']:self.last_diagnostic['gate']='attachment_upload_not_clear';return None
        if self.image_turn_token is not None:
            from send_evidence import fixed_footer
            from adaptive_wait import get_ocr_engine
            dom=self.check_editor(count)
            if dom is False or (not dom and getattr(self,'expected_draft',None)):
                self.last_diagnostic['gate']='fixed_editor_unverified'
                return None
            if dom:
                # Recheck after the extension round trip; never click stale coordinates.
                fresh,new_origin=self.capture()
                if origin!=new_origin or fresh.shape!=rgb.shape:return None
                x,y,x2,y2=v['composer_rect']
                if not stable(rgb[y:y2,x:x2],fresh[y:y2,x:x2]):return None
                proof='fixed_editor_prompt_count_token_dom'
            else:
                proof=fixed_footer(rgb,v,count,self.image_turn_token,get_ocr_engine(),footer_expected)
            self.last_diagnostic['fixed_batch_token_verified']=bool(proof)
        else:
            proof=verify_footer(rgb,v,count)
        if not proof:
            self.last_diagnostic['gate']='prompt_footer_not_matched'
            from send_evidence import footer_scroll_point
            local=footer_scroll_point(v,rgb.shape)
            if local:self.scroll_candidate=(origin[0]+local[0],origin[1]+local[1])
            return None
        self.last_diagnostic.update(gate='send_ready',prompt_footer_evidence=proof)
        l,t,r,b=v['composer_rect'];part=rgb[t:b,l:r].copy();pt=(origin[0]+v['point'][0],origin[1]+v['point'][1]);self.a.hit(pt)
        return pt,part,{'visible_thumbnail_count':v['count'],'toolbar_score':v['toolbar_score'],'send_score':v['send_score'],'prompt_footer_evidence':proof,'button_blue':True,'upload_ui_clear':True,'loading_thumbnail_count':0,'upload_completion_verified':False,'full_prompt_verified':proof=='fixed_editor_prompt_count_token_dom','card_locator':v.get('card_locator','original_contours')}
    def reveal_footer(self):
        # Read-only scrolling of the specifically verified composer. No
        # clicking, paste, submit, or navigating. Never run this in dispatch.
        pt=self.scroll_candidate
        if not pt or len(self.scroll_events)>=2:return False
        event={'point':list(pt),'action':'scroll_composer_down','wheel_dist':-3,'dispatched':False}
        self.scroll_events.append(event);self.scroll_candidate=None
        try:
            from pywinauto import mouse
            a=self.a;a.guard();require(a.empty_address(),'滚动前不再是本批新对话。');a.hit(pt)
            mouse.scroll(coords=pt,wheel_dist=-3);event['dispatched']=True
            a.guard();require(a.empty_address(),'滚动后豆包地址变化。')
        except Exception as e:event['error']=str(e)[:250];raise
        return True

    def repair_text(self,count,digest):
        from pywinauto import keyboard
        a=self.a
        # Plain single-line paste prevents rich-editor conversion of numbered lists.
        text=re.sub(r'[\r\n]+',' ',self.expected_draft).strip()
        seq=a.set_text(text)
        require(a.empty_address(),'修图对话变化，未修复')
        require(self.check_editor(count) is False and self.last_diagnostic.get('editor_state')=='text_mismatch'
                and self.last_diagnostic.get('repairable_image') and self.last_diagnostic.get('editor_digest')==digest,
                '当前草稿发生变化，未替换')
        a.verify_text(text,seq)
        keyboard.send_keys('^a',pause=.04)
        a.verify_text(text,seq)
        keyboard.send_keys('^+v',pause=.04)
        time.sleep(.5)

    def wait_ready(self,count,timeout=120):
        attempted=False;bad=None;repeats=0;unreadable=0
        deadline=time.monotonic()+timeout;attempt=0;last=None
        while time.monotonic()<deadline:
            if self.ensure_foreground():last=None
            try:
                cur=self.observe(count)
                self.observations.append({'attempt':attempt+1,'ready_visual':cur is not None,**self.last_diagnostic})
                if cur is None and time.monotonic()<deadline and self.last_diagnostic.get('gate')=='prompt_footer_not_matched' and self.reveal_footer():
                    # Scroll invalidates any old evidence; re-capture before
                    # allowing the ordinary two stable observations.
                    last=None;attempt+=1
                    time.sleep(min(.65,max(0,deadline-time.monotonic())))
                    continue
            except Exception as e:
                self.observations.append({'attempt':attempt+1,'ready_visual':False,'error':str(e)[:250]})
                # A temporary focus loss invalidates old observations. Recheck the
                # original window on the next iteration; do not navigate or paste.
                cur=None
            diag=self.last_diagnostic
            unreadable=(unreadable+1 if diag.get('gate')=='fixed_editor_unverified'
                        and diag.get('editor_state')!='text_mismatch' else 0)
            if unreadable>=3:
                raise RuntimeError('修图提示词全文未能读回（'+str(diag.get('editor_state','未连接'))+'）。请检查已配对扩展和修图标签。保留草稿，未发送。')
            key=diag.get('editor_digest') if diag.get('gate')=='fixed_editor_unverified' and diag.get('editor_state')=='text_mismatch' else None
            repeats=(repeats+1 if bad==key else 1) if key else 0
            bad=key
            if repeats>=2 and not attempted and diag.get('repairable_image'):
                attempted=True
                self.repair_text(count,key)
                self.observations.append({'event':'image_plain_text_repair','attachments_reuploaded':False})
                last=None;bad=None;repeats=0;continue
            if repeats>=3:
                raise RuntimeError('修图草稿文字连续不一致，未点击发送；已保留附件。差异位置：'+str(diag.get('editor_compare',{}).get('first_difference')))
            if time.monotonic()>=deadline:break
            if cur is not None and last is not None and cur[0]==last[0] and stable(cur[1],last[1]):
                self.a.identity_guard();return cur
            last=cur;time.sleep(min(.35 if cur is not None else delay_for(attempt),max(0,deadline-time.monotonic())));attempt+=1
        if self.image_turn_token is not None and self.last_diagnostic.get('gate')=='prompt_footer_not_matched':
            raise RuntimeError('未核实本批图片数量和专属图号，未点击发送；保留原草稿，禁止重复上传。')
        if self.last_diagnostic.get('gate')=='fixed_editor_unverified':
            raise RuntimeError('固定修图输入框未通过校验：'+str(self.last_diagnostic.get('editor_state'))+'。保留草稿，未发送。')
        raise RuntimeError('未可靠识别全部可见附件、提示词末行及蓝色发送按钮；未点击发送。')
    def dispatch(self,count,ready):
        # Revalidate the whole evidence after durable intent, immediately before one click.
        cur=self.observe(count)
        require(cur is not None and cur[0]==ready[0] and stable(cur[1],ready[1]),'发送前草稿已变化；未点击。')
        self.a.click(cur[0])
