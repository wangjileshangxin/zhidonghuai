"""One-click draft preparation using the existing authorized Windows UI path.
No fabricated attachment count; optional guarded one-shot Send; no retries after uncertain input.
"""
import argparse, hashlib, sys, time, uuid
from pathlib import Path
from core import write_json
from batch_paste import report_base, persist, marker, read, now
from prompt_paste import PromptAdapter, request_path
from prompt_editor import atomic_text
from image_stage import load_job, JobLock, require
from task04a import URLS
ROOT=Path(__file__).resolve().parent
REPORT='auto_draft_result.json'

def state_path(ctx):return ctx['job']/'auto_draft.json'
def identity(ctx,r):
    require((r.get('job_id'),r.get('product_id'),r.get('count'),r.get('platform'))==(ctx['job'].name,ctx['product_id'],ctx['count'],ctx['platform']),'自动草稿记录与本任务不一致。')
def load_state(ctx):
    if not state_path(ctx).exists():return None
    r=read(state_path(ctx));identity(ctx,r);return r

def publish(ctx,r):
    r={**r,'updated_at':now()};write_json(state_path(ctx),r);write_json(ctx['root']/'data'/REPORT,r);return r

def fixed_input_proof(ctx,r,evidence):
    """Proof of this local draft, not a claim of server-side receipt."""
    from draft_flow import snapshot
    from send_evidence import fixed_footer_matches
    from auto_send import footer_expected
    identity(ctx,r)
    n=ctx['count'];token=ctx['image_turn_token']
    require(ctx['fixed_chat_id']==r.get('fixed_chat_id') and token==r.get('image_turn_token')
            and n==r.get('expected_attachment_count')==r.get('clipboard_count')
            and r.get('clipboard_format')=='CF_HDROP' and r.get('paste_dispatched') is True,
            '本批原图复制或粘贴记录不全，未通过发送核对。')
    v=r.get('post_image_visual') or {}
    require(v.get('attachment_preview_verified') is True and v.get('upload_ui_clear') is True
            and v.get('visible_thumbnail_count')==n and v.get('loading_thumbnail_count')==0
            and v.get('unknown_thumbnail_count')==0 and v.get('stable_observations',0)>=3
            and v.get('stable_clear_seconds',0)>=1,'本批缩略图未全部稳定，未通过发送核对。')
    require(r.get('prompt_copied') is True and r.get('prompt_paste_dispatched') is True
            and r.get('copied_prompt_sha256')==ctx['prompt_sha256']
            and snapshot(ctx,r)==(ctx['prompt'],ctx['prompt_sha256'])
            and fixed_footer_matches(ctx['prompt'],n,token,footer_expected),
            '本批修图提示词、张数或图号不匹配。')
    require(evidence.get('visible_thumbnail_count')==n and evidence.get('upload_ui_clear') is True
            and evidence.get('loading_thumbnail_count')==0 and evidence.get('button_blue') is True
            and evidence.get('full_prompt_verified') is True
            and evidence.get('prompt_footer_evidence')=='fixed_editor_prompt_count_token_dom',
            '未核实输入框中的全部图片和修图提示词全文，未通过发送核对。')
    return dict(clipboard_count=n,preview_count=n,send_count=n,full_text_matched=True,
                prompt_sha256=ctx['prompt_sha256'],image_turn_token=token,run_id=r['run_id'])

def verified_dispatch(ctx,uid,report=None):
    """Reopen both job records. The shared last-result file is never sufficient."""
    r=load_state(ctx)
    require(r and r==read(marker(ctx)) and (report is None or r==report)
            and r.get('run_id')==uid and r.get('status')=='send_dispatched_unverified'
            and r.get('phase')=='await_generation' and r.get('send_dispatched') is True
            and r.get('send_intent') is True and r.get('send_dispatched_at')
            and r.get('erp_modified') is False and not r.get('return_authorized'),
            '本批发送记录不完整或不一致，未进入生成等待。')
    proof=fixed_input_proof(ctx,r,r.get('send_visual_evidence') or {})
    require(proof==r.get('input_proof'),'本批图片与修图提示词核对凭据不符，未进入生成等待。')
    return proof

def fixed_editor_idle(rgb,geometry,visual,v,templates):
    # A stop indication always wins. Unknown toolbar layout alone is not evidence of idle.
    mic=v.get('mic_score') or 0
    stop=v.get('stop_score') or 0
    if v.get('state')=='generating' or visual.get('editor_control')=='busy' or stop>=.86:
        return False
    if mic>=.90 and mic-stop>=.10:return True
    if visual.get('locator')!='edge_dom' or not visual.get('editor_right'):return False
    from generation_watch import refs
    from generation_vision import grayscale,match
    k=visual['editor_scale'];x=visual['editor_right'];y=geometry['placeholder_rect'][1]
    area=rgb[max(0,y+round(21*k)):y+round(96*k),max(0,x-round(90*k)):x+round(48*k)]
    if not area.size:return False
    gray=grayscale(area);icons=refs(str(templates))
    def score(name):
        return max((m[0] for f in (.8,.9,.95,1,1.05,1.1,1.2) if (m:=match(gray,icons[name],k*f))),default=0)
    mic=score('mic');stop=score('stop')
    visual.update(local_mic_score=round(mic,3),local_stop_score=round(stop,3))
    if stop>=.86:return False
    if visual.get('editor_control') in ('image_ready','chat_ready'):
        visual['idle_evidence']=visual['editor_control']
        return True
    if visual.get('editor_control')=='voice':
        visual['idle_evidence']='voice_control'
        return True
    if mic>=.90 and mic-stop>=.10:
        visual['idle_evidence']='editor_microphone'
        return True
    return False

class AutoAdapter(PromptAdapter):
    def open_fresh(self):
        # Start a new conversation in the verified existing Doubao tab.
        from task04_ads import open_in_running_window
        self.guard()
        from fixed_dialogs import role_id,select_image
        fixed=role_id(self.root,'image')
        if fixed:
            self.fixed_chat_id=fixed
            if not self.empty_address():select_image(self.root,self.target)
            self.require_fixed_idle()
            self.fresh_page_action='reuse_fixed_conversation'
            return
        # If the integrated browser stage already prepared an empty new chat,
        # retain it rather than reloading the page again before paste.
        try:
            self.preflight(timeout=2);self.require_empty();self.fresh_page_action='reused_verified_empty_composer';return
        except Exception:pass
        self.guard();open_in_running_window(URLS['豆包'],self.cfg,expected=self.target,force_new=True);self.fresh_page_action='navigated_same_tab'
    def require_fixed_idle(self):
        from generation_watch import inspect_frame
        from attachment_check import empty_composer
        deadline=time.monotonic()+30
        self.fixed_idle_diagnostics=[]
        focused=False;stable=0;last_geometry=None
        while time.monotonic()<deadline:
            self.guard();require(self.empty_address(),'固定豆包对话地址变化')
            pt,visual=self.preflight(timeout=max(.1,deadline-time.monotonic()))
            require(self.empty_address(),'固定豆包对话地址变化')
            g=self.last_composer_geometry;rgb=self.last_composer_frame
            cards=self.cards()
            empty=empty_composer(rgb,g['placeholder_rect'],g['toolbar_rect'])
            v=inspect_frame(rgb,1,self.root/'generation_templates')
            idle=fixed_editor_idle(rgb,g,visual,v,self.root/'generation_templates')
            visual['idle_verified']=idle
            obs={'state':v.get('state'),'mic_score':v.get('mic_score'),'stop_score':v.get('stop_score'),'visible_cards':len(cards),'empty_layout':bool(empty),'focused_once':focused,**visual}
            self.fixed_idle_diagnostics.append(obs)
            require(not cards,'固定豆包对话仍有附件草稿，未清除或粘贴')
            if idle and empty:
                stable=stable+1 if g==last_geometry else 1;last_geometry=dict(g)
                if stable>=2:
                    self.require_empty();require(self.empty_address(),'固定豆包对话地址变化')
                    return pt,visual
            else:
                stable=0;last_geometry=None
                if idle and not focused:
                    # The same empty placeholder can appear with a grey border
                    # when unfocused. Only focus the verified placeholder once;
                    # never clear/edit text or infer emptiness from the click.
                    self.guard();require(self.empty_address(),'固定豆包对话地址变化')
                    if self.edge_input() is True:
                        self.focus_for_paste(pt);obs['dom_focus']=True
                    else:
                        self.click(pt);obs['focus_recovery_clicked']=True
                    focused=True
            time.sleep(min(.4,max(0,deadline-time.monotonic())))
        if self.fixed_idle_diagnostics and not self.fixed_idle_diagnostics[-1].get('idle_verified'):
            raise RuntimeError('固定对话已定位，未核实输入栏空闲状态，请检查扩展是否已更新及页面是否仍在生成。未粘贴或发送，请查看 fixed_idle_diagnostics。')
        raise RuntimeError('固定豆包对话在30秒内未核实为空白且空闲的输入框；未清除、粘贴或发送，请检查草稿及生成状态')
    def composer_band(self,pt):
        """Read a bounded local region immediately above the verified composer."""
        from PIL import ImageGrab
        import numpy as np
        self.guard();self.hit(pt)
        l,t,r,b=self.g.GetClientRect(self.h)
        l,t=self.g.ClientToScreen(self.h,(l,t));r,b=self.g.ClientToScreen(self.h,(r,b))
        x,y=pt;bounds=(max(l,x-125),max(t,y-160),min(r,x+660),min(b,y-12))
        require(bounds[2]-bounds[0]>=100 and bounds[3]-bounds[1]>=50,'输入框上方区域不可见。')
        im=ImageGrab.grab(bbox=bounds,all_screens=True).convert('RGB')
        self.guard();return np.asarray(im).copy()
    def cards(self):
        from attachment_check import inspect_attachments
        from image_stage import require
        self.guard()
        if self.edge_input() is True and getattr(self,'editor_cards',None) is not None:
            require(self.editor_cards,'网页附件尚未就绪、被遮挡或位置不明，未继续。')
            return list(self.editor_cards)
        g=self.last_composer_geometry;rgb=self.last_composer_frame
        return inspect_attachments(rgb,g['placeholder_rect'],g['toolbar_rect'])
    def verify_preview(self,count):
        from attachment_check import upload_evidence
        if getattr(self,'dom_preview',False) is True:
            require(getattr(self,'editor_cards',None),'网页附件证据已变化，未写入提示词。')
        evidence=upload_evidence(self.last_composer_frame,self.cards(),count)
        require(evidence['upload_ui_clear'],'当前输入框附件数量不符、仍在上传或状态不明，停止提示词粘贴。')
        return evidence
    def require_empty(self):
        from attachment_check import empty_composer
        g=self.last_composer_geometry
        require(empty_composer(self.last_composer_frame,g['placeholder_rect'],g['toolbar_rect']) and not self.cards(),'当前豆包输入框未核实为空白新草稿，未粘贴图片。')
    def prepare_image_clipboard(self,ctx,paths):
        from clipboard_transfer import prepare
        return prepare(self,ctx,paths,force_shell=bool(ctx.get('fixed_chat_id')))
    def send_cards(self,shape):
        from task04_ads import _edge_extension
        from batch_paste import editor_attachments
        self.guard();require(self.edge_input() and self.empty_address(),'固定修图对话已变化。')
        values=_edge_extension(self.root,self.h,editor_cid=self.fixed_chat_id,action='attachments')
        self.guard();require(self.empty_address(),'核对附件时对话已变化。')
        return editor_attachments(values,shape[1],shape[0])
    def edge_input(self):
        return getattr(self,'cfg',{}).get('browser')=='edge' and bool(getattr(self,'fixed_chat_id',None))
    def editor_action(self,action,prompt=''):
        from task04_ads import _edge_extension
        self.guard();require(self.empty_address(),'固定对话地址变化')
        values=_edge_extension(self.root,self.h,editor_cid=self.fixed_chat_id,action=action,prompt=prompt)
        self.guard()
        require(isinstance(values,list) and len(values)==8 and values[-1]!='busy' and self.empty_address(),'网页编辑操作未确认，未重复输入')
    def focus_for_paste(self,pt):
        if self.edge_input() is True:
            self.editor_action('focus')
            return dict(method='edge_dom_focus',mouse_click=False)
        from composer_focus import focus_input
        return focus_input(self,pt)
    def paste(self):
        from native_paste import dispatch
        evidence=dispatch(self)
        if not hasattr(self,'paste_events'):self.paste_events=[]
        self.paste_events.append(evidence)
    def set_bitmap(self,payload):
        # CF_DIB is an actual single image on the Windows clipboard (not a file path).
        self.guard()
        g,cb,con=self.g,self.cb,self.con
        h=g.CreateWindowEx(0,'STATIC','ZYing single image clipboard',0,0,0,0,0,0,0,self.wa.GetModuleHandle(None),None)
        try:
            deadline=time.monotonic()+5
            while True:
                self.guard()
                try:cb.OpenClipboard(h);break
                except Exception:
                    if time.monotonic()>=deadline:raise RuntimeError('剪贴板占用，未粘贴图片。')
                    time.sleep(.1)
            try:
                cb.EmptyClipboard()
                # PNG and DIB are alternate encodings of the SAME image, not two files.
                png=png_from_dib(payload);png_id=cb.RegisterClipboardFormat('PNG')
                cb.SetClipboardData(png_id,png);cb.SetClipboardData(con.CF_DIB,payload)
                require(bytes(cb.GetClipboardData(png_id))==png,'PNG 剪贴板写入核对失败。')
                require(bytes(cb.GetClipboardData(con.CF_DIB))==payload,'位图剪贴板写入核对失败。')
            finally:cb.CloseClipboard()
        finally:g.DestroyWindow(h)
        return self.sequence()
    def verify_bitmap(self,payload,seq):
        self.guard();require(self.sequence()==seq,'图片剪贴板已变化。')
        self.open_checked_clipboard(seq)
        try:require(bytes(self.cb.GetClipboardData(self.con.CF_DIB))==payload,'剪贴板位图不是本批图片。')
        finally:self.cb.CloseClipboard()
        require(self.sequence()==seq,'图片剪贴板已变化。')
    def wait_for_prompt(self,count,timeout=25,upload_timeout=120):
        # Two distinct budgets: wait for the first visible thumbnail, then
        # allow the batch to finish its upload. No fixed delay if already ready.
        from attachment_check import upload_evidence,empty_composer
        start=time.monotonic();deadline=start+timeout;seen=False
        last=None;last_cards=None;clear_since=None;clear_streak=0
        self.attachment_observations=[];self.attachment_focus_events=[]
        while time.monotonic()<deadline:
            require(self.select(self.cfg)==self.target,'目标浏览器身份变化，未继续粘贴。')
            if self.g.GetForegroundWindow()!=self.h or self.g.IsIconic(self.h):
                require(len(self.attachment_focus_events)<2,'附件检查前焦点恢复次数已达上限。')
                from task04_focus import bring_browser
                event={};self.attachment_focus_events.append(event)
                try:
                    fg=self.g.GetForegroundWindow();event.update(foreground_class=self.g.GetClassName(fg),foreground_pid=self.wp.GetWindowThreadProcessId(fg)[1])
                except Exception:pass
                require(bring_browser(self.target,event),'无法恢复原浏览器前台。')
                last=None;last_cards=None;clear_since=None;clear_streak=0
            try:
                pt,vis=self.preflight(timeout=max(.1,min(3,deadline-time.monotonic())))
                cards=self.cards()
                g=self.last_composer_geometry;frame=self.last_composer_frame
                ev=upload_evidence(frame,cards,count)
                source='edge_dom' if isinstance(getattr(self,'editor_cards',None),list) and self.editor_cards else 'visual'
                ev['attachment_source']=source
                if cards and not seen:
                    seen=True
                    # First card may appear near the initial deadline. Extend
                    # once, never indefinitely; subsequent errors do not reset it.
                    deadline=max(deadline,time.monotonic()+upload_timeout)
                is_empty=not cards and empty_composer(frame,g['placeholder_rect'],g['toolbar_rect'])
                self.attachment_observations.append({**ev,'placeholder_score':vis.get('placeholder_score'),'empty_layout':is_empty,
                    'elapsed_seconds':round(time.monotonic()-start,2),
                    'remaining_seconds':round(max(0,deadline-time.monotonic()),2)})
                if callable(getattr(self,'preview_progress',None)):self.preview_progress(ev)
                if ev['upload_ui_clear']:
                    l=min(c[0] for c in cards);t=min(c[1] for c in cards);r=max(x+w for x,y,w,h in cards);b=max(y+h for x,y,w,h in cards)
                    crop=frame[t:b,l:r].copy()
                    steady=last_cards==cards and last is not None and last.shape==crop.shape and band_change(last,crop)<=.012
                    if not steady:clear_since=time.monotonic();clear_streak=1
                    else:clear_streak+=1
                    last=crop;last_cards=cards
                    if clear_streak>=3 and time.monotonic()-clear_since>=1.0 and time.monotonic()<deadline:
                        self.dom_preview=source=='edge_dom'
                        return pt,{**vis,**ev,'stable_observations':clear_streak,'stable_clear_seconds':round(time.monotonic()-clear_since,2)}
                else:last=None;last_cards=None;clear_since=None;clear_streak=0
            except Exception as e:
                self.attachment_observations.append({'error':str(e)[:180],'elapsed_seconds':round(time.monotonic()-start,2)})
                last=None;last_cards=None;clear_since=None;clear_streak=0
            time.sleep(min(.45,max(0,deadline-time.monotonic())))
        if seen:
            raise RuntimeError('已出现缩略图，但上传状态或数量在等待预算内未稳定核实；不粘贴提示词、不发送、不重复粘贴。')
        raise RuntimeError('等待图片出现超时；保留原图片剪贴板，不粘贴提示词、不发送、不重复粘贴。')

def png_from_dib(payload):
    from PIL import Image
    from io import BytesIO
    import struct
    data=b'BM'+struct.pack('<IHHI',len(payload)+14,0,0,54)+payload
    with Image.open(BytesIO(data)) as im:
        out=BytesIO();im.save(out,format='PNG');return out.getvalue()

def single_bitmap(paths):
    """Opaque one-image batches use decoded RGB DIB. Transparent originals keep CF_HDROP."""
    if len(paths)!=1:return None
    from PIL import Image,ImageOps
    from io import BytesIO
    with Image.open(paths[0]) as original:
        im=ImageOps.exif_transpose(original)
        if ('A' in im.getbands() and im.getchannel('A').getextrema()[0]<255) or 'transparency' in im.info:return None
        out=BytesIO();im.convert('RGB').save(out,format='BMP')
    data=out.getvalue();require(data[:2]==b'BM' and len(data)>54,'无法生成单张图片位图。')
    return data[14:]

def band_change(before,after):
    import numpy as np
    require(before.shape==after.shape and len(before.shape)==3,'输入区域尺寸变化。')
    return float((np.max(np.abs(before.astype('int16')-after.astype('int16')),axis=2)>25).mean())

def unsent_attachment(ctx,*,existing=False):
    """Only a finished upload check, with two matching pre-prompt records."""
    j=ctx['job']
    if not ctx.get('fixed_chat_id') or not ctx.get('image_turn_token'):return
    if any((j/k).exists() for k in ('generation.json','visual_download.json','erp_return',
            'erp_submit.json')) or (not existing and (j/'empty_paste_backup.json').exists()) or any(j.glob('scheme_b_result*')):return
    if not marker(ctx).is_file() or not state_path(ctx).is_file():return
    r=load_state(ctx)
    if (r!=read(marker(ctx)) or r.get('stage')!='auto_draft' or not r.get('finished_at')
        or r.get('status')!='auto_draft_outcome_unverified' or r.get('phase')!='wait_composer_after_images'
        or r.get('fixed_chat_id')!=ctx['fixed_chat_id'] or r.get('image_turn_token')!=ctx['image_turn_token']
        or not r.get('run_id') or r.get('paste_dispatched') is not True
        or r.get('clipboard_source') not in ('zhiying_original_ole','windows_shell_ole')
        or r.get('clipboard_format')!='CF_HDROP' or r.get('clipboard_count')!=ctx['count']):return
    if any(r.get(k) is not False for k in ('prompt_copied','prompt_verified','erp_modified','remote_submitted',
            'generation_submitted','generation_submitted_by_program','return_authorized')):return
    if any(r.get(k) for k in ('send_intent','send_dispatched','program_clicked_send','send_origin','prompt_paste_intent',
            'prompt_paste_dispatched','manual_submission_confirmed')) or (not existing and r.get('retry_from_empty_run')):return
    for name in ('auto_draft_result.json','batch_paste_result.json','generation_result.json','visual_download_result.json'):
        p=ctx['root']/'data'/name
        if not p.exists():continue
        later=read(p)
        if later.get('job_id')==j.name and later!=r:
            if (name=='auto_draft_result.json' and later.get('stage')=='auto_draft'
                and later.get('status') in ('checking','stopped_before_paste')
                and later.get('paste_dispatched') is False and not later.get('send_intent')
                and not later.get('send_dispatched') and later.get('run_id')!=r['run_id']):continue
            return
    return r

def existing_ticket(ctx,old):
    if not old or not old.get('run_id'):return False
    data=ctx['root']/'data'
    p=data/'batch_workflow_result.json'
    if not p.is_file():return False
    batch=read(p)
    import re
    uid=batch.get('run_id','')
    if (batch.get('status')!='running' or batch.get('current_product_id')!=ctx['product_id']
        or not re.fullmatch('[0-9a-f]{32}',uid)):return False
    ticket=data/'attachment_confirmations'/(uid+'.json')
    return (ticket.is_file() and not ticket.is_symlink() and read(ticket)==old
            and unsent_attachment(ctx,existing=True)==old)

def retry_empty(ctx,old):
    """Only one operator-authorized retry of a positively empty, unsent draft."""
    job=ctx['job']
    if not old or not ctx.get('fixed_chat_id') or not ctx.get('image_turn_token'):return False
    if any((job/k).exists() for k in ('empty_paste_backup.json','generation.json','visual_download.json','erp_return','erp_submit.json')):return False
    # A confirmed parked draft may be reloaded only for the same original job.
    # execute() validates the live conversation and backs up before pasting.
    slot=ctx['root']/'data'/'skipped_products'/ctx['product_id']
    if (slot/'reason.json').is_file():
        why=read(slot/'reason.json')
        if why.get('reason')=='operator_parked' and why.get('job_id')==job.name:
            import re
            key=why.get('backup','')
            return bool(why.get('unsent_confirmed') is True and re.fullmatch('hold_[a-f0-9]{32}',key)
                        and why.get('product_id')==ctx['product_id'] and not (slot/key).is_symlink()
                        and (slot/key/'parked.json').is_file() and read(slot/key/'parked.json')==why
                        and read(slot/key/'draft.json')==old==unsent_attachment(ctx))
    ticket=ctx['root']/'data'/'empty_paste_retry'/(job.name+'.json')
    if not ticket.is_file() or not marker(ctx).is_file():return False
    identity(ctx,old)
    if read(marker(ctx))!=old or read(ticket)!={k:old.get(k) for k in ('run_id','job_id','product_id')}:return False
    if (old.get('status')!='auto_draft_outcome_unverified' or old.get('phase')!='wait_composer_after_images'
        or old.get('clipboard_source')!='zhiying_original_ole' or old.get('paste_dispatched') is not True
        or not old.get('finished_at') or old.get('fixed_chat_id')!=ctx['fixed_chat_id']
        or old.get('image_turn_token')!=ctx['image_turn_token']):return False
    if any(old.get(k) is not False for k in ('prompt_copied','prompt_verified','erp_modified','remote_submitted','generation_submitted','generation_submitted_by_program','return_authorized')):return False
    if any(old.get(k) for k in ('send_intent','send_dispatched','prompt_paste_intent','prompt_paste_dispatched','manual_submission_confirmed')):return False
    obs=old.get('attachment_observations') or []
    return (len(obs)>=3 and all(isinstance(x,dict) and x.get('empty_layout') is True
            and x.get('visible_thumbnail_count')==0 and x.get('expected_attachment_count')==ctx['count'] for x in obs))

def execute(root,job,uid,adapter_factory=AutoAdapter, *, auto_send=False, send_factory=None):
    ctx=load_job(Path(root));require(ctx['job'].name==job,'当前商品任务已改变。')
    with JobLock(ctx):
        old=load_state(ctx)
        adopt=auto_send and existing_ticket(ctx,old)
        retry=auto_send and (adopt or retry_empty(ctx,old))
        if not retry and (old is not None or marker(ctx).exists()):
            # Never act again for an existing or uncertain batch. Old reports stay intact.
            out={**(old or report_base(ctx,uid)),'status':'existing_attempt_no_repeat','run_id':uid,'error':'该任务已存在粘贴记录，未重复上传；请保留原对话。','finished_at':now()}
            write_json(ctx['root']/'data'/REPORT,out);return out
        r={**report_base(ctx,uid),'version':'V0.28B','stage':'auto_draft','phase':'new_chat','expected_attachment_count':ctx['count'],'attachment_count_verified':False,'prompt_verified':False,'generation_submitted':False,'generation_submitted_by_program':False,'return_authorized':False}
        armed=False
        try:
            require(ctx['platform']=='豆包','自动草稿目前仅支持豆包 + AdsPower。')
            # Use the immutable snapshot already prepared from saved image_prompt.txt;
            # it already includes the batch size, do not append it twice.
            text=ctx['prompt'];sha=hashlib.sha256(text.encode('utf-8')).hexdigest()
            require(sha==ctx['prompt_sha256'],'提示词快照校验失败。')
            paths=[ctx['job']/'input'/f['filename'] for f in ctx['files']]
            from fixed_dialogs import role_id
            fixed=role_id(ctx['root'],'image')
            require(fixed==ctx.get('fixed_chat_id'),'固定对话设置已改变；请重新准备修图任务，不使用旧提示词')
            if fixed:r.update(fixed_chat_id=fixed,image_turn_token=ctx['image_turn_token'])
            if adopt:
                a=adapter_factory(ctx['root'])
                a.fixed_chat_id=fixed
                require(a.edge_input(),'已有附件恢复仅支持固定 Edge 修图标签。')
                if not a.empty_address():
                    from fixed_dialogs import select_image
                    select_image(a.root,a.target)
                require(a.empty_address(),'请打开原修图对话。')
                for key in ('clipboard_count','clipboard_format','clipboard_source','paste_dispatched'):
                    r[key]=old[key]
                r.update(phase='wait_composer_after_images',existing_attachment_run=old['run_id'],browser_target=dict(a.target))
            else:
                a=adapter_factory(ctx['root']);a.open_fresh();pt,visual=a.preflight()
                if isinstance(a.target,dict):r['browser_target']=dict(a.target)
                r.update(phase='image_clipboard',visual=visual);write_json(ctx['root']/'data'/REPORT,r)
                # Keep the real ERP file-copy clipboard if it still identifies
                # these exact images; otherwise use the Shell's native IDataObject.
                # Single-image jobs no longer change the file clipboard into a bitmap.
                try:a.require_empty()
                except Exception:
                    if not fixed:raise
                    pt,visual=a.require_fixed_idle()
                if retry:
                    from clipboard_transfer import prepare
                    pt,visual=a.require_fixed_idle()
                    a.require_empty()
                    clip=prepare(a,ctx,paths,force_shell=True)
                    r['retry_from_empty_run']=old['run_id']
                else:clip=a.prepare_image_clipboard(ctx,paths)
                require(clip['source'] in ('zhiying_original_ole','windows_shell_ole') and len(clip['paths'])==ctx['count'] and 'CF_HDROP' in clip['formats'],'图片文件剪贴板未通过检查。')
                seq=clip['sequence'];verify=lambda:a.verify_clipboard(clip['paths'],seq)
                r.update(clipboard_count=len(paths),clipboard_format='CF_HDROP',clipboard_formats=clip['formats'],clipboard_source=clip['source'],clipboard_sequence=seq,clipboard_owner_pid=clip.get('owner_pid'),original_clipboard_reason=clip.get('original_clipboard_reason',''))
                action=getattr(a,'fresh_page_action',None)
                if isinstance(action,str):r['fresh_page_action']=action
                verify();require(a.empty_address(),'豆包新对话地址变化，未粘贴图片。')
                # UIA or a visible caret — a foreground browser HWND alone is not
                # proof of the text field's focus. No key dispatch if the proof fails.
                focus=a.focus_for_paste(pt);verify()
                if retry:
                    require(retry_empty(ctx,load_state(ctx)) and load_state(ctx)==old,'旧任务已变化，不重复粘贴。')
                    a.preflight();a.require_empty()
                    require(a.empty_address(),'修图对话已变化，不粘贴。')
                    backup=ctx['job']/'empty_paste_backup.json'
                    write_json(backup,old);require(read(backup)==old,'未核实原草稿备份')
                r.update(status='image_paste_intent',phase='image_paste',visual=visual,image_upload_possible=True)
                if isinstance(focus,dict):r['image_focus_proof']=focus
                r=publish(ctx,r);persist(ctx,r,True);armed=True
                verify();a.paste()
                r.update(status='image_paste_dispatched',paste_dispatched=True,phase='wait_composer_after_images');r=publish(ctx,r);persist(ctx,r,True)
            def preview_progress(ev):
                key=(ev.get('visible_thumbnail_count'),ev.get('upload_ui_clear'))
                if key!=(r.get('preview_count'),r.get('preview_clear')):
                    r.update(preview_count=key[0],preview_clear=key[1])
                    if not adopt:write_json(ctx['root']/'data'/REPORT,r)
            if isinstance(a,AutoAdapter):a.preview_progress=preview_progress
            pt,visual=a.wait_for_prompt(ctx['count']);r['post_image_visual']=visual
            require(visual.get('attachment_preview_verified') is True and visual.get('visible_thumbnail_count')==ctx['count'] and visual.get('upload_ui_clear') is True,'未核实全部图片缩略图及上传进度消失，保留图片剪贴板，不粘贴提示词。')
            if adopt:
                require(existing_ticket(ctx,old) and load_state(ctx)==old,'原附件任务变化，未写入。')
                require(visual.get('attachment_source') in ('edge_dom','visual'),'附件未核实。')
                backup=ctx['job']/('before_attachment_'+uid+'.json')
                write_json(backup,old);require(read(backup)==old,'原草稿备份失败。')
            r.update(phase='verify_prompt_snapshot',preview_count=ctx['count'],preview_clear=True)
            if not adopt:write_json(ctx['root']/'data'/REPORT,r)
            # The count is visible UI evidence only, not proof of server upload.
            p=request_path(ctx,sha)
            if p.exists():require(p.read_bytes()==text.encode('utf-8'),'提示词快照变化。')
            else:atomic_text(p,text)
            if fixed:
                from doubao_draft_bridge import plain_image_prompt
                text=plain_image_prompt(text)
                r['pasted_text_sha256']=hashlib.sha256(text.encode('utf8')).hexdigest()
            pt,visual=a.preflight(timeout=4);a.verify_preview(ctx['count']);seq=a.set_text(text);a.verify_text(text,seq);pt,visual=a.preflight(timeout=4);a.verify_preview(ctx['count']);a.verify_text(text,seq);require(a.empty_address(),'豆包新对话地址变化。')
            focus=a.focus_for_paste(pt);a.verify_text(text,seq)
            if adopt:
                require(existing_ticket(ctx,old) and load_state(ctx)==old,'旧任务变化，未写入。')
                armed=True
            r.update(status='prompt_paste_intent',phase='prompt_paste',prompt_paste_intent=True,prompt_copied=True,prompt_source='saved_job_snapshot',copied_prompt_sha256=sha,copied_prompt_file=p.name,prompt_paste_status='intent_recorded',visual=visual)
            if isinstance(focus,dict):r['prompt_focus_proof']=focus
            direct=isinstance(a,AutoAdapter) and a.edge_input()
            r['prompt_input_method']='edge_insert_text' if direct else 'native_paste'
            r=publish(ctx,r);persist(ctx,r,True);a.verify_text(text,seq)
            if direct:a.editor_action('write',text)
            else:a.paste()
            r.update(status='draft_input_dispatched_unverified',phase='await_send',prompt_paste_dispatched=True,prompt_paste_status='prompt_paste_dispatched_unverified',finished_at=now())
            # Save the existing draft before the separate Send check. Never retry an
            # attempted click, even when its outcome cannot be verified.
            if auto_send:
                r=attempt_send(ctx,r,a,send_factory)

        except Exception as e:
            if adopt and not armed:r['paste_dispatched']=False
            r.update(status='auto_draft_outcome_unverified' if armed else 'stopped_before_paste',error=str(e)[:400],finished_at=now())
        if 'a' in locals():
            for key in ('fixed_idle_diagnostics','attachment_observations','attachment_focus_events','paste_events','focus_proofs'):
                value=getattr(a,key,None)
                if isinstance(value,list):r[key]=value
        if 'a' in locals() and 'error' in r and hasattr(a,'focus_probe'):
            try:
                a.focus_probe.save(ctx['root']/'data'/'paste_focus_preview.png');r['focus_diagnostic_preview']='paste_focus_preview.png'
            except Exception:pass
        if armed and not r.get('prompt_paste_intent') and 'a' in locals():
            # Save only input-box area from the last observed frame for diagnosis.
            try:
                from PIL import Image
                g=a.last_composer_geometry;f=a.last_composer_frame;x,y,w,h=g['toolbar_rect'];_,py,_,_=g['placeholder_rect'];scale=w/328
                crop=f[max(0,py-round(225*scale)):min(f.shape[0],y+h+4),max(0,x-round(20*scale)):min(f.shape[1],x+round(1050*scale))]
                Image.fromarray(crop).save(ctx['root']/'data'/'attachment_preview.png');r['diagnostic_preview']='attachment_preview.png'
            except Exception:pass
        if armed:
            r=publish(ctx,r);persist(ctx,r,True)
        else:write_json(ctx['root']/'data'/REPORT,r)
        return r

def attempt_send(ctx,r,a,send_factory=None):
    from auto_send import SendCheck
    checker=(send_factory or SendCheck)(a)
    checker.image_turn_token=ctx.get('image_turn_token')
    if not send_factory and ctx.get('fixed_chat_id') and ctx.get('prompt'):
        checker.expected_draft=ctx['prompt']
        a.dom_preview=(r.get('post_image_visual') or {}).get('attachment_source')=='edge_dom'
    r.update(phase='wait_send_ready',auto_send_requested=True,send_dispatched=False,send_intent=False)
    r.pop('send_error',None);r.pop('finished_at',None)
    for k in ('send_failed_gate','send_last_diagnostic','send_preview_file'):r.pop(k,None)
    r=publish(ctx,r);persist(ctx,r,True)
    try:
        ready=checker.wait_ready(ctx['count'])
        if ctx.get('fixed_chat_id') and send_factory is None:
            r['input_proof']=fixed_input_proof(ctx,r,ready[2])
    except Exception as e:
        r.update(status='draft_input_dispatched_unverified',phase='send_not_ready',send_error=str(e)[:400],finished_at=now())
    else:
        r.update(status='send_intent_recorded',phase='send',send_intent=True,send_visual_evidence=ready[2],send_intent_at=now())
        r=publish(ctx,r);persist(ctx,r,True)
        try:checker.dispatch(ctx['count'],ready)
        except Exception as e:
            r.update(status='send_outcome_unverified',phase='send_outcome_unverified',send_error=str(e)[:400],finished_at=now())
        else:
            r.update(status='send_dispatched_unverified',phase='await_generation',send_dispatched=True,send_dispatched_at=now(),finished_at=now())
    # Attach only a composer preview from the last trusted frame on an
    # unclicked failure. A stale file from another run is never referenced.
    if r.get('phase')=='send_not_ready':
        detail=getattr(checker,'last_diagnostic',None)
        if isinstance(detail,dict) and detail:r['send_failed_gate']=detail.get('gate');r['send_last_diagnostic']=detail
        preview=getattr(checker,'last_preview',None)
        try:
            import numpy as np
            from PIL import Image
            if isinstance(preview,np.ndarray) and preview.size and preview.ndim==3:
                name='send_preview_'+hashlib.sha256(str(r['run_id']).encode('utf-8')).hexdigest()[:16]+'.png'
                Image.fromarray(preview).save(ctx['root']/'data'/name);r['send_preview_file']=name
        except Exception:pass
    r['send_scroll_events']=getattr(checker,'scroll_events',[]) if isinstance(getattr(checker,'scroll_events',None),list) else []
    r['send_focus_events']=getattr(checker,'focus_events',[]) if isinstance(getattr(checker,'focus_events',None),list) else []
    r['send_observations']=getattr(checker,'observations',[]) if isinstance(getattr(checker,'observations',None),list) else []
    return r

def can_resume_send(r):
    return bool(r and r.get('status')=='draft_input_dispatched_unverified' and r.get('phase')=='send_not_ready' and r.get('prompt_paste_dispatched') is True and r.get('send_intent') is False and r.get('send_dispatched') is False and not any(r.get(k) for k in ('generation_submitted','generation_submitted_by_program','remote_submitted','return_authorized','manual_submission_confirmed')))

def resume_target(ctx,r):
    t=r.get('browser_target')
    if t is None:
        # V0.16 did not store its target in the draft. Require matching job in
        # the completed integrated report and its associated browser report.
        w=read(ctx['root']/'data'/'workflow_integrated_result.json')
        from pathlib import PureWindowsPath
        require(w.get('product_id')==ctx['product_id'] and w.get('count')==ctx['count'] and w.get('status')=='local_workflow_complete' and PureWindowsPath(w.get('steps',{}).get('prepare',{}).get('job_folder','')).name==ctx['job'].name,'旧报告与当前修图任务不一致。')
        b=read(ctx['root']/'data'/'task04b86_result.json')
        require(b.get('product_id')==ctx['product_id'] and b.get('count')==ctx['count'] and b.get('platform')=='豆包' and b.get('foreground_verified') is True and b.get('finished_at','')<=r.get('started_at','') and b.get('started_at','')>=w.get('started_at',''),'旧浏览器报告不是本次任务。')
        t=b.get('ads_target')
    require(isinstance(t,dict) and type(t.get('hwnd')) is int and t['hwnd']>0 and type(t.get('pid')) is int and t['pid']>0 and isinstance(t.get('browser_exe'),str) and bool(t['browser_exe']),'缺少原浏览器身份记录。')
    return {k:t[k] for k in ('hwnd','pid','browser_exe')}

def possible_external(old):
    ready=False
    for row in old.get('send_observations',[]):
        if row.get('visible_thumbnail_count')==old.get('count') and row.get('send_score',0)>.9:ready=True
        if ready and row.get('gate')=='send_button_not_matched':return True
    return False

def external_result(ctx,target,old):
    from generation_watch import Observer,exact_result_sample
    cid=ctx['fixed_chat_id']
    ob=Observer(ctx['root'],expected=target)
    ob.conversation_id=cid;ob.image_turn_token=ctx['image_turn_token']
    evidence=[]
    for i in range(2):
        actual,v=ob.observe(ctx['count'])
        require(actual==cid,'核验时修图对话改变')
        if not exact_result_sample(v):
            require(not evidence and not possible_external(old),
                    '发送按钮已消失，可能已手动发送。请保持本批图片和完整图号可见，再继续。未重新发送。')
            return None
        evidence.append(v['turn_proof'])
        if not i:time.sleep(.4)
    return evidence

def resume_send(root,job,uid,adapter_factory=AutoAdapter,send_factory=None):
    """Explicit recovery of a visible, operator-selected original draft only."""
    ctx=load_job(Path(root));require(ctx['job'].name==job,'当前商品任务已改变。')
    with JobLock(ctx):
        old=load_state(ctx);require(can_resume_send(old),'当前任务没有明确的未发送记录，禁止重发。')
        m=read(marker(ctx));identity(ctx,m);require(can_resume_send(m) and m.get('run_id')==old.get('run_id'),'发送记录不一致，禁止重发。')
        from draft_flow import snapshot
        text,sha=snapshot(ctx,m);require(sha==ctx['prompt_sha256'],'提示词快照与任务不一致。')
        target=resume_target(ctx,old)
        a=adapter_factory(ctx['root'],expected=target)
        if old.get('fixed_chat_id'):
            require(old.get('fixed_chat_id')==ctx.get('fixed_chat_id') and old.get('image_turn_token')==ctx.get('image_turn_token'),'固定修图恢复任务不一致')
            a.fixed_chat_id=old['fixed_chat_id']
            if not a.empty_address():
                from fixed_dialogs import select_image
                select_image(ctx['root'],target)
            require(a.empty_address(),'未核实原固定修图对话，不会新建对话或重复粘贴')
        r={**old,'version':'V0.28B','run_id':uid,'resume_from_run_id':old['run_id'],'browser_target':target,'operator_selected_original_draft':True,'resumed_at':now()}
        if old.get('fixed_chat_id') and send_factory is None:
            proofs=external_result(ctx,target,old)
            if proofs:
                r.update(status='send_dispatched_unverified',phase='await_generation',
                         send_dispatched=True,send_intent=False,send_origin='external_result_verified',
                         program_clicked_send=False,external_turn_checks=proofs,finished_at=now())
                r.pop('send_error',None)
                r=publish(ctx,r);persist(ctx,r,True);return r
        r=attempt_send(ctx,r,a,send_factory)
        r=publish(ctx,r);persist(ctx,r,True);return r

def authorize_return(ctx,automatic=False):
    """Batch selection or verified automatic download authorizes return, not evidence of Send."""
    with JobLock(ctx):
        r=load_state(ctx);require(r and r.get('status') in ('draft_input_dispatched_unverified','send_dispatched_unverified','send_outcome_unverified','send_intent_recorded') and r.get('prompt_paste_dispatched') is True,'没有本批自动草稿记录。')
        if automatic:
            # Re-check the persisted batch under the job lock before authorizing.
            from return_handoff import automatic_paths
            automatic_paths(ctx)
        r.update(return_authorized=True,return_authorized_at=now(),return_authorized_by='verified_automatic_download' if automatic else 'operator_selects_current_generated_batch')
        return publish(ctx,r)

def main():
    p=argparse.ArgumentParser();p.add_argument('--job',required=True);p.add_argument('--run-id',required=True);p.add_argument('--auto-send',action='store_true');p.add_argument('--resume-send',action='store_true');a=p.parse_args()
    try:r=resume_send(ROOT,a.job,a.run_id) if a.resume_send else execute(ROOT,a.job,a.run_id,auto_send=a.auto_send);return 0 if r['status'] in ('draft_input_dispatched_unverified','send_dispatched_unverified') else 2
    except Exception as e:
        write_json(ROOT/'data'/REPORT,{'version':'V0.28B','run_id':a.run_id,'job_id':a.job,'status':'worker_outcome_unverified','error':str(e)[:400],'generation_submitted':False,'finished_at':now()});return 2
if __name__=='__main__':sys.exit(main())
