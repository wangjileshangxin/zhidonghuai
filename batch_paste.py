"""V0.12: explicitly requested local multi-file paste; never clicks Send.
Attachment acceptance is checked by the operator, not inferred from Ctrl+V.
"""
import argparse, ctypes, json, struct, sys, tempfile, time
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlsplit
from image_stage import load_job, JobLock, StageError, require
from core import write_json
from task04_browser import load_browser
ROOT=Path(__file__).resolve().parent
REPORT='batch_paste_result.json'

def now(): return datetime.now(timezone.utc).isoformat()
def read(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def fresh_url(s):
    try:
        s=str(s).strip()
        if not s or any(c.isspace() for c in s): return False
        u=urlsplit(s if '://' in s else 'https://'+s)
        return u.scheme=='https' and u.hostname in ('www.doubao.com','doubao.com') and u.port in (None,443) and not u.username and not u.password and u.path in ('/chat','/chat/') and not u.query and not u.fragment
    except (ValueError,TypeError): return False

def drop_payload(paths):
    names=[str(p) for p in paths]
    require(bool(names) and all(n and '\x00' not in n for n in names),'图片文件列表无效')
    return struct.pack('<IiiII',20,0,0,0,1)+ ('\0'.join(names)+'\0\0').encode('utf-16-le')

def point_for(v,origin,size):
    require(v.get('status') in ('visual_composer_detected','visual_and_uia_candidate_aligned') and v.get('placeholder_score',0)>=.85 and v.get('toolbar_score',0)>=.95,'输入框视觉定位未通过，请先打开空白新对话')
    x,y,w,h=v['placeholder_rect']; tx,ty,tw,th=v['toolbar_rect']; W,H=size
    require(0<=x<x+w<=W and H*.55<=y<y+h<=H and 0<=tx<tx+tw<=W and y+h<=ty<ty+th<=H,'输入框位置不安全')
    return (origin[0]+x+w//2,origin[1]+y+h//2)

def edge_geometry(values,s):
    import math
    require(isinstance(values,list) and len(values)==7 and all(type(n) in (int,float) and math.isfinite(n) for n in values),'网页坐标无效')
    w,h,k,x,y,r,b=values
    W,H=s['width'],s['height']
    require(.6<=k<=2.1 and abs(W-w*k)<=10 and -2<=H-h*k<=300*k and
            0<=x<x+328<=r<=w and h*.55<=y<y+12<b<=h and y+65<=h,'Edge 页面布局不匹配，请最大化、关闭侧栏并按 Ctrl+0')
    # Project the editor's first line into the existing attachment scan regions.
    px,py=round(x*k),round(H-(h-y)*k)
    ox,oy=s['screen_origin']
    return (ox+round((x+90)*k),oy+round(H-(h-y-12)*k)),dict(
        placeholder_rect=[px,py,round(180*k),round(24*k)],
        toolbar_rect=[px,py+round(42*k),round(328*k),round(23*k)])

def editor_attachments(values,width,height):
    """Convert only live, fully visible, non-overlapping composer cards to client pixels."""
    import math
    if not isinstance(values,list) or len(values)!=9:return None
    w,h,k,x,y,right,bottom,control,info=values
    if not isinstance(info,dict) or info.get('state')!='loaded' or control=='busy':return []
    number=lambda v:type(v) in (int,float) and math.isfinite(v)
    if not all(number(t) for t in values[:7]) or not (.6<=k<=2.1 and abs(width-w*k)<=10
            and -2<=height-h*k<=300*k and 0<=x<right<=w and 0<=y<bottom<=h):return []
    rects=info.get('rects')
    if not isinstance(rects,list) or not 1<=len(rects)<=20:return []
    cards=[]
    for rect in rects:
        if not isinstance(rect,list) or len(rect)!=4 or not all(map(number,rect)):return []
        a,t,r,s=rect
        if not (x-40<=a and a+r<=right+40 and 0<=t<t+s<=y+15 and
                36<=r<=120 and 36<=s<=120 and .85<=r/s<=1.15):return []
        a,t,r,s=round(a*k),round(height-(h-t)*k),round(r*k),round(s*k)
        if not (0<=a<a+r<=width and 0<=t<t+s<=height and 30<=min(r,s)<=max(r,s)<=160):return []
        if any(a<u+i and u<a+r and t<v+j and v<t+s for u,v,i,j in cards):return []
        cards.append((a,t,r,s))
    return cards

def matching_paths(actual,expected):
    # Windows path comparison, order retained.
    import ntpath
    norm=lambda x:ntpath.normcase(ntpath.normpath(str(x)))
    return isinstance(actual,(tuple,list)) and [norm(p) for p in actual]==[norm(p) for p in expected]

def marker(ctx):return ctx['job']/'batch_paste_attempt.json'
def report_base(ctx,run_id):
    return {'version':'V0.12','stage':'batch_paste','run_id':run_id,'started_at':now(),'product_id':ctx['product_id'],'job_id':ctx['job'].name,'count':ctx['count'],'platform':ctx['platform'],'status':'checking','paste_dispatched':False,'attachment_count_verified':False,'prompt_copied':False,'generation_submitted':False,'remote_submitted':False,'image_upload_possible':False,'erp_modified':False}

def persist(ctx,out,attempt=False):
    if attempt: write_json(marker(ctx),out)
    write_json(ctx['root']/'data'/REPORT,out)

class WindowsAdapter:
    def __init__(self,root,expected=None,*,role='image'):
        import win32gui,win32process,win32clipboard,win32con,win32api
        from task04_ads import role_selector
        from task04_focus import bring_browser
        self.g=win32gui;self.wp=win32process;self.cb=win32clipboard;self.con=win32con;self.wa=win32api;self.root=root
        self.cfg=load_browser(root);require(self.cfg['browser'] in ('adspower','edge'),'自动粘贴请选择 Edge 或 SunBrowser')
        self.select=role_selector(root,self.cfg,role);self.target=self.select(self.cfg);self.h=self.target['hwnd']
        require(expected is None or self.target==expected,'原任务浏览器窗口或进程已变化，未激活其他环境。')
        require(bring_browser(self.target,{}),'无法切换到指定浏览器')
    def identity_guard(self):
        require(self.select(self.cfg)==self.target and self.g.GetForegroundWindow()==self.h and not self.g.IsIconic(self.h),'目标浏览器变化或失焦；未重复操作')
    def guard(self):
        from adaptive_wait import is_hung
        self.identity_guard();require(not is_hung(self.h),'目标浏览器无响应；未重复操作')
    def empty_address(self):
        if getattr(self,'cfg',{}).get('browser')=='edge' and getattr(self,'fixed_chat_id',None):
            from task04_ads import edge_current
            from fixed_dialogs import chat_id
            self.guard();value=edge_current(self.root,self.h);self.guard()
            return chat_id(value)==self.fixed_chat_id
        from pywinauto import Desktop
        from task04b86_engine import address_name
        self.guard(); w=Desktop(backend='uia').window(handle=self.h).wrapper_object(); values=[]
        for e in w.descendants(control_type='Edit'):
            try:
                if not e.is_visible() or not address_name(e.element_info.name):continue
                p=e.parent()
                for _ in range(30):
                    if p is None or p.element_info.control_type=='Document':break
                    if p.element_info.handle==self.h:
                        values.append(e.get_value());break
                    p=p.parent()
            except Exception:continue
        self.guard()
        fixed=getattr(self,'fixed_chat_id',None)
        if fixed:
            from fixed_dialogs import chat_id
            return len(values)==1 and chat_id(values[0])==fixed
        return len(values)==1 and fresh_url(values[0])
    def preflight(self,timeout=35):
        from task04_diagnostics import local_screenshot
        from task04_visual import visual_check
        from adaptive_wait import delay_for,is_hung
        deadline=time.monotonic()+timeout; i=0
        while time.monotonic()<deadline:
            self.identity_guard()
            diag=self.last_preflight_diagnostic={'attempt':i+1,'stage':'address_or_hung'}
            if not is_hung(self.h) and self.empty_address():
                with tempfile.TemporaryDirectory() as td:
                    page={**self.target,'address_verified':True}
                    s=local_screenshot(page,Path(td))
                    diag.update(stage='capture',capture=s.get('status'))
                    if s.get('status')=='saved_local_only':
                        use_dom=getattr(self,'cfg',{}).get('browser')=='edge' and bool(getattr(self,'fixed_chat_id',None))
                        v={'status':'edge_dom_first'} if use_dom else visual_check(Path(td)/s['filename'],[],s['screen_origin'],templates=self.root/'sunbrowser_templates')
                        try:pt=point_for(v,s['screen_origin'],(s['width'],s['height']))
                        except StageError:pt=None
                        diag.update(stage='visual',locator='template',visual_status=v.get('status'),placeholder_score=v.get('placeholder_score'),toolbar_score=v.get('toolbar_score'))
                        if pt is None and getattr(self,'cfg',{}).get('browser')=='edge' and getattr(self,'fixed_chat_id',None):
                            from task04_ads import _edge_extension
                            diag.update(stage='editor',locator='edge_dom')
                            try:
                                values=_edge_extension(self.root,self.h,editor_cid=self.fixed_chat_id)
                                self.guard()
                                fresh=local_screenshot(page,Path(td))
                                require(fresh.get('status')=='saved_local_only' and all(s[key]==fresh[key] for key in ('width','height','screen_origin')),'浏览器位置发生变化')
                                s=fresh
                                self.editor_cards=editor_attachments(values,s['width'],s['height'])
                                if self.editor_cards is not None:
                                    values=values[:8]
                                    diag.update(editor_attachment_state='loaded' if self.editor_cards else 'unresolved')
                                control='unknown'
                                if isinstance(values,list) and len(values)==8 and values[-1] in ('voice','busy','unknown','image_ready','chat_ready'):
                                    values,control=values[:7],values[-1]
                                pt,v=edge_geometry(values,s)
                                diag.update(editor_right=round(values[5]*values[2]),editor_scale=values[2],editor_control=control)
                            except Exception as exc:
                                diag['reason']=str(exc)[:180]
                                if i>=2 or '草稿' in str(exc):raise StageError('Edge 输入框检查失败，'+diag['reason']) from exc
                                pt=None
                        if pt is not None:
                            diag['stage']='hit_test'
                            self.guard();self.hit(pt)
                            # Same captured frame as the verified composer geometry.
                            # Keep local memory only for the attachment gate; never log image content.
                            from PIL import Image
                            import numpy as np
                            self.last_composer_frame=np.array(Image.open(Path(td)/s['filename']).convert('RGB'))
                            self.last_composer_geometry={'placeholder_rect':v['placeholder_rect'],'toolbar_rect':v['toolbar_rect'],'screen_origin':s['screen_origin']}
                            diag['stage']='located'
                            return pt,dict(diag)
            time.sleep(min(delay_for(i),max(0,deadline-time.monotonic())));i+=1
        raise StageError('无法验证豆包固定对话及输入框；请打开原固定对话并确认已生成结束、输入框无草稿' if getattr(self,'fixed_chat_id',None) else '无法验证豆包空白新对话和输入框；请先手动新建对话，不要停留在旧聊天')
    def hit(self,pt):
        self.guard();h=self.g.WindowFromPoint(pt)
        require(h and self.g.GetAncestor(h,2)==self.h,'输入框位置被其他窗口遮挡')
    def set_clipboard(self,paths):
        # Open clipboard with a real, locally owned hidden window. No clipboard
        # contents are logged. CF_HDROP contains Unicode file paths, not text.
        self.guard();g,cb,con=self.g,self.cb,self.con
        h=g.CreateWindowEx(0,'STATIC','ZYing local clipboard',0,0,0,0,0,0,0,self.wa.GetModuleHandle(None),None)
        try:
            deadline=time.monotonic()+5
            while True:
                self.guard()
                try:cb.OpenClipboard(h);break
                except Exception:
                    if time.monotonic()>=deadline:raise StageError('剪贴板被占用，未粘贴') from None
                    time.sleep(.1)
            try:
                cb.EmptyClipboard();cb.SetClipboardData(con.CF_HDROP,drop_payload(paths))
                # Explorer-style copy intent accompanying the file list.
                cb.SetClipboardData(cb.RegisterClipboardFormat('Preferred DropEffect'),struct.pack('<I',1))
                require(matching_paths(cb.GetClipboardData(con.CF_HDROP),paths),'剪贴板文件列表核对失败')
            finally:cb.CloseClipboard()
            return self.sequence()
        finally:g.DestroyWindow(h)
    def sequence(self):return int(ctypes.windll.user32.GetClipboardSequenceNumber())
    def open_checked_clipboard(self,seq):
        # Caller closes the clipboard in finally. Never retry the paste itself.
        deadline=time.monotonic()+8
        while True:
            self.guard()
            require(self.sequence()==seq,'等待期间剪贴板已改变，停止粘贴。')
            try:
                self.cb.OpenClipboard()
                return
            except Exception as exc:
                code=getattr(exc,'winerror',None) or (exc.args[0] if exc.args else None)
                if code!=5:
                    raise
                if time.monotonic()>=deadline:
                    raise StageError('剪贴板持续占用8秒，本次核对未通过，未执行此次粘贴。') from exc
                time.sleep(.1)
    def verify_clipboard(self,paths,seq):
        self.guard();require(self.sequence()==seq,'剪贴板已被其他内容覆盖')
        cb=self.cb;self.open_checked_clipboard(seq)
        try:require(matching_paths(cb.GetClipboardData(self.con.CF_HDROP),paths),'剪贴板图片列表不一致')
        finally:cb.CloseClipboard()
        require(self.sequence()==seq,'剪贴板已变化')
    def click(self,pt):
        from pywinauto import mouse
        self.hit(pt);mouse.click(coords=pt);self.guard()
    def paste(self):
        from pywinauto import keyboard
        self.guard();keyboard.send_keys('^v',pause=.02)

def execute(root,run_id,expected_job,adapter_factory=WindowsAdapter):
    root=Path(root);ctx=load_job(root);out=report_base(ctx,run_id)
    require(ctx['job'].name==expected_job,'当前任务已变化，请重新选择')
    with JobLock(ctx):
        if marker(ctx).exists():
            out.update(status='already_attempted',error='此批次已有粘贴尝试记录，请检查附件，不自动重复粘贴',finished_at=now());persist(ctx,out);return out
        persist(ctx,out);armed=False
        try:
            require(ctx['platform']=='豆包','本轮仅支持豆包批量粘贴验证')
            paths=[ctx['job']/'input'/f['filename'] for f in ctx['files']]
            a=adapter_factory(root);pt,visual=a.preflight();out.update(phase='clipboard',visual=visual,clipboard_format='CF_HDROP');persist(ctx,out)
            seq=a.set_clipboard(paths);a.verify_clipboard(paths,seq);pt,visual=a.preflight();a.verify_clipboard(paths,seq);out.update(clipboard_count=len(paths),phase='focus_composer',visual=visual);persist(ctx,out)
            # Persist intent before the click/paste. An interruption never results
            # in an automatic second attempt, even if key dispatch is uncertain.
            out.update(status='paste_intent_recorded',phase='paste');persist(ctx,out,True);armed=True
            a.click(pt);a.verify_clipboard(paths,seq);out['image_upload_possible']=True;persist(ctx,out,True);a.paste()
            out.update(status='paste_dispatched_unverified',paste_dispatched=True,phase='await_operator_count')
        except Exception as e:
            out.update(status='paste_outcome_unverified' if armed else 'stopped_before_paste',error=str(e) if isinstance(e,(StageError,ValueError,RuntimeError)) else type(e).__name__)
        out['finished_at']=now();persist(ctx,out,armed);return out

def confirm_count(ctx,n):
    with JobLock(ctx):
        require(marker(ctx).is_file(),'没有粘贴尝试记录')
        out=read(marker(ctx));require(out.get('job_id')==ctx['job'].name and out.get('product_id')==ctx['product_id'] and out.get('count')==ctx['count'],'粘贴记录与任务不匹配')
        require(type(n) is int and 0<=n<=200,'附件数量无效')
        out.update(operator_attachment_count=n,attachment_count_verified=(n==ctx['count']),count_verified_by='operator_visual_confirmation',status='attachments_confirmed_by_operator' if n==ctx['count'] else 'attachment_count_mismatch',reviewed_at=now())
        persist(ctx,out,True);return out

def main():
    p=argparse.ArgumentParser();p.add_argument('--run-id',required=True);p.add_argument('--job',required=True);a=p.parse_args()
    try:
        out=execute(ROOT,a.run_id,a.job)
        return 0 if out['status']=='paste_dispatched_unverified' else 2
    except Exception as e:
        write_json(ROOT/'data'/REPORT,{'version':'V0.12','run_id':a.run_id,'status':'stopped_before_paste','error':str(e),'generation_submitted':False,'finished_at':now()});return 2
if __name__=='__main__':sys.exit(main())
