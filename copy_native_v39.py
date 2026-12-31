"""Foreground, ordinary native UI operations; never touch image records."""
import re,time,uuid,ctypes,os,json
from pathlib import Path
from amazon_content import canonical,check_content
from copy_stage import source_fields,require
from erp_field_language import ORDER

def plain(s):return str(s or '').replace('\r\n','\n').replace('\r','\n').strip()

def classify_save_text(text):
    clean=re.sub(r'\s+','',str(text or ''))
    if any(v in clean for v in ('提交失败','保存失败','修改失败','提交错误','保存错误','修改错误')):return 'error'
    if any(v in clean for v in ('提交产品数据','正在提交','正在保存','正在修改')):return 'loading'
    if any(v in clean for v in ('提交成功','保存成功','修改成功')):return 'success'
    return 'unknown'

def save_notice_bounds(button_rect, window_rect):
    # Success text is shown immediately to the right of btnBottom.
    l,t,r,b=button_rect;wl,wt,wr,wb=window_rect
    return (max(wl,r),max(wt,t-12),min(wr,r+360),min(wb,b+12))

def safe_value(w):
    try:return str(w.iface_value.CurrentValue or '')
    except Exception:pass
    try:return str(w.iface_text.DocumentRange.GetText(30001) or '')
    except Exception:return None

class NativeClipboard:
    def __init__(self,g,guard):
        import win32clipboard as cb,win32con as con,win32api as wa
        self.g=g;self.guard=guard;self.cb=cb;self.con=con;self.wa=wa
    def seq(self):return int(ctypes.windll.user32.GetClipboardSequenceNumber())
    def _close(self):
        try:self.cb.CloseClipboard()
        except Exception as exc:
            # Windows ERROR_CLIPBOARD_NOT_OPEN. The handle is already lost.
            code=getattr(exc,'winerror',None) or (exc.args[0] if exc.args else None)
            if code!=1418:raise
            return False
        return True
    def set(self,text):
        self.guard();h=self.g.CreateWindowEx(0,'STATIC','ZYing copy task clipboard',0,0,0,0,0,0,0,self.wa.GetModuleHandle(None),None)
        try:
            for n in range(30):
                try:self.cb.OpenClipboard(h);break
                except Exception:time.sleep(.1)
            else:raise RuntimeError('剪贴板被占用')
            try:
                self.cb.EmptyClipboard();self.cb.SetClipboardText(text,self.con.CF_UNICODETEXT)
                require(self.cb.GetClipboardData(self.con.CF_UNICODETEXT)==text,'剪贴板核验失败')
                seq=self.seq()
            finally:closed=self._close()
        finally:self.g.DestroyWindow(h)
        if not closed:
            self.guard()
            require(self.seq()==seq and self.get()==text and self.seq()==seq,'剪贴板关闭异常后内容已变化，未粘贴')
        return self.seq()
    def get(self):
        for attempt in range(2):
            for n in range(20):
                try:self.cb.OpenClipboard();break
                except Exception:time.sleep(.1)
            else:raise RuntimeError('剪贴板被占用')
            try:
                seq=self.seq()
                value=self.cb.GetClipboardData(self.con.CF_UNICODETEXT) if self.cb.IsClipboardFormatAvailable(self.con.CF_UNICODETEXT) else None
            finally:closed=self._close()
            if attempt:
                require(seq==original_seq and self.seq()==seq and value==original,'剪贴板重新读取不一致，已暂停')
            if closed:return value
            original_seq,original=seq,value
            self.guard()
        raise RuntimeError('剪贴板连续关闭异常，无法确认内容，已暂停')
    def capture(self,keyboard,focus_guard,attempts=30,preserve=False):
        # Require a newly written clipboard, never a stale prompt/file.
        marker=None if preserve else 'ZYING_READ_'+uuid.uuid4().hex
        seq=self.seq() if preserve else self.set(marker)
        focus_guard()
        if preserve:
            keyboard.send_keys('^a',pause=.08);focus_guard();keyboard.send_keys('^c',pause=.08)
        else:keyboard.send_keys('^a^c',pause=.06)
        for _ in range(attempts):
            focus_guard()
            if self.seq()!=seq:
                value=self.get()
                if value is not None and value!=marker:return str(value)
            time.sleep(.1)
        return None

class FieldPasteUnchanged(RuntimeError):
    """All bounded input attempts were independently verified unchanged."""

class NoCurrentProductDetail(ValueError):
    """No currently visible enabled detail; normal before selecting a product."""

class ERP:
    def __init__(self,root,*,bind_product=True):
        import psutil, win32gui as g, win32process as wp
        from pywinauto import Desktop,keyboard,mouse
        from task02b import attr
        from core import read_config,norm
        from task03_focus import activate
        self.root=Path(root);self.g=g;self.wp=wp;self.keyboard=keyboard;self.mouse=mouse;self.desk=Desktop(backend='win32');self.uia=Desktop(backend='uia');self.attr=attr;self.norm=norm
        self.exe=read_config(Path(root)/'data'/'config.json')['exe'];require(self.exe.strip(),'先配置智赢 EXE')
        self.proc=lambda p:psutil.Process(p).exe();self.get_pid=lambda h:wp.GetWindowThreadProcessId(h)[1];self.activate_fn=activate
        hs=[];g.EnumWindows(lambda h,_:hs.append(h) or True,None)
        matches=[]
        for h in hs:
            if g.IsWindowVisible(h) and g.GetWindowText(h)=='分销系统':
                try:
                    if norm(self.proc(self.get_pid(h)))==norm(self.exe):matches.append(h)
                except Exception:pass
        require(len(matches)==1,'没有唯一智赢窗口')
        self.h=matches[0];self.pid=self.get_pid(self.h);self.clip=NativeClipboard(g,self.guard);self.product_id=None;self.sale_hwnd=None;self.field_progress=None;self.field_diagnostics={};self.submit_progress=None
        from erp_hover import HoverParking
        self.hover_parking=HoverParking(g,self.h,self.guard);self.hover_progress=None
        self.activate()
        if bind_product:
            s,_,_=self.nodes();self.product_id=s['aid'];self.sale_hwnd=s['hwnd']
    def wrap(self,h):return self.desk.window(handle=h).wrapper_object()
    def guard(self,foreground=True,enabled=True):
        g=self.g;require(g.IsWindow(self.h) and self.get_pid(self.h)==self.pid and g.GetWindowText(self.h)=='分销系统' and self.norm(self.proc(self.pid))==self.norm(self.exe),'原智赢窗口身份改变')
        if foreground:require(g.GetForegroundWindow()==self.h and (not enabled or g.IsWindowEnabled(self.h)),'智赢失焦或有弹窗')
    def park_pointer(self,reason):
        parking=getattr(self,'hover_parking',None)
        if parking is not None:
            before=parking.snapshot()
            try:return parking.park(reason)
            finally:
                cb=getattr(self,'hover_progress',None)
                after=parking.snapshot()
                if cb and after!=before:cb(after)
    def activate(self):
        self.guard(False);self.activate_fn(self.h,self.g,lambda h:self.wrap(h).restore(),lambda h:self.wrap(h).set_focus(),{});self.guard()
        self.park_pointer('activate_erp')
    def nodes(self):
        self.guard();g=self.g;hs=[];g.EnumChildWindows(self.h,lambda h,_:hs.append(h) or True,None);out=[]
        for h in dict.fromkeys(hs):
            if not g.IsWindowVisible(h):continue
            try:
                inf=self.wrap(h).element_info
                out.append({'hwnd':h,'aid':self.attr(inf,'automation_id'),'type':self.attr(inf,'control_type'),'visible':True,'enabled':bool(g.IsWindowEnabled(h)),'rect':list(g.GetWindowRect(h))})
            except Exception:pass
        sales=[n for n in out if n['type']=='ZYing.Detail.Sale' and n['enabled']]
        if not sales:raise NoCurrentProductDetail('尚未打开商品详情')
        require(len(sales)==1 and re.fullmatch(r'\d{9}',sales[0]['aid']),'请先打开唯一当前商品详情')
        sale=sales[0]
        if self.product_id is not None:require(sale['aid']==self.product_id and sale['hwnd']==self.sale_hwnd,'当前商品编号或详情已改变')
        related=[{**n,'sale_child':True} for n in out if g.IsChild(sale['hwnd'],n['hwnd'])]
        sc=[n for n in out if n['type']=='ZYing.UI.ELayerScroll' and g.IsChild(n['hwnd'],sale['hwnd'])]
        require(len(sc)==1,'找不到唯一右侧商品滚动区')
        return sale,related,sc[0]
    def specific(self,aid,typ):
        s,rows,scroll=self.nodes();matches=[n for n in rows if n['aid']==aid and n['type']==typ and n['enabled']]
        require(len(matches)==1,'控件无法唯一确认：'+aid);return matches[0],scroll
    def ensure_visible(self,aid,typ):
        self.park_pointer('locate_'+aid)
        for _ in range(32):
            n,sc=self.specific(aid,typ);l,t,r,b=sc['rect'];x,y,x2,y2=n['rect']
            if l<=x<x2<=r and t+1<=y<y2<=b-1:return n
            # The visibility gate uses a one-pixel inset. A control exactly
            # on an edge is not yet safely visible, but is still scrollable.
            # Do not guess how to fix horizontal clipping or oversize fields.
            geometry='控件='+str(n['rect'])+'，滚动区='+str(sc['rect'])
            require(l<r and t<b and x<x2 and y<y2 and l<=x and x2<=r,
                    '商品控件横向位置异常；'+geometry)
            require(y2-y<=b-t-2,'商品控件高度超过滚动区；'+geometry)
            if y<t+1:wheel=3
            elif y2>b-1:wheel=-3
            else:raise ValueError('商品控件位置异常；'+geometry)
            point=(r-8,(t+b)//2);hit=self.g.WindowFromPoint(point)
            if not (hit and (hit==sc['hwnd'] or self.g.IsChild(sc['hwnd'],hit))):
                self.park_pointer('scroll_obstructed')
                time.sleep(.35)
                actual,updated=self.specific(aid,typ)
                require(actual==n and updated==sc,'滚动前商品控件位置已变化')
                hit=self.g.WindowFromPoint(point)
            require(hit and (hit==sc['hwnd'] or self.g.IsChild(sc['hwnd'],hit)),'右侧滚动区被覆盖；已尝试移开鼠标，请检查悬浮大图')
            self.guard();self.mouse.scroll(coords=point,wheel_dist=wheel);time.sleep(.28)
            self.park_pointer('after_scroll')
        raise RuntimeError('无法滚动显示 '+aid)
    def uia_value(self,n):
        try:
            w=self.uia.window(handle=n['hwnd']).wrapper_object()
            try:return str(w.iface_value.CurrentValue or '')
            except Exception:pass
            if w.element_info.control_type=='Edit':
                value=safe_value(w)
                if value is not None:return value
            edits=[e for e in w.descendants(control_type='Edit') if e.is_enabled()]
            if len(edits)==1:return safe_value(edits[0])
        except Exception:pass
        return None
    def focused(self,n):
        from native_paste import GUI
        self.guard();g=self.g;info=GUI();info.cbSize=ctypes.sizeof(info)
        require(ctypes.windll.user32.GetGUIThreadInfo(self.wp.GetWindowThreadProcessId(self.h)[0],ctypes.byref(info)),'无法核对智赢键盘焦点')
        h=info.hwndFocus;require(h and (h==n['hwnd'] or g.IsChild(n['hwnd'],h)),'键盘焦点不在目标文案框')
        return h
    def focus_field(self,n):
        l,t,r,b=n['rect']
        # Actual ETextArea rectangle includes its label and editor; click in
        # lower interior only, then prove native focus belongs to the field.
        p=(l+min(36,max(10,(r-l)//4)),t+max((b-t)*2//3,10))
        self.park_pointer('focus_'+n['aid'])
        self.guard();actual,_=self.specific(n['aid'],n['type'])
        require(actual==n,'聚焦前目标文案框位置变化')
        hit=self.g.WindowFromPoint(p)
        require(hit and (hit==n['hwnd'] or self.g.IsChild(n['hwnd'],hit)),'文案框被覆盖')
        self.mouse.click(coords=p);time.sleep(.12);self.focused(n)
        self.park_pointer('after_field_focus');self.focused(n)
    def field_event(self,aid,state,**evidence):
        # Diagnose the exact field without recording its private contents.
        if not hasattr(self,'field_diagnostics'):self.field_diagnostics={}
        previous=self.field_diagnostics.get(aid,{})
        if state=='locating_for_write':prior={}
        elif state=='locating':prior={k:v for k,v in previous.items() if k in ('paste_attempts','paste_attempt','paste_mode','verified_chars','expected_chars','actual_chars')}
        else:prior=previous
        self.field_diagnostics[aid]={**prior,'state':state,**evidence}
        callback=getattr(self,'field_progress',None)
        if callback:callback(aid,state,{k:dict(v) for k,v in self.field_diagnostics.items()})
    def read_field(self,n,allow_blank=False,keep_focus=False,preserve_clipboard=False):
        aid=n['aid'];self.field_event(aid,'reading')
        v=self.uia_value(n)
        if v is not None:
            value=plain(v);self.field_event(aid,'verified',method='uia',chars=len(value));return value
        # These WinForms custom-drawn controls often expose no UIA text
        # pattern. An empty field also does not update the clipboard on Ctrl+C.
        # Check the full small character counter, with exact field focus and
        # geometry, on both sides of the freshly attempted copy.
        if keep_focus:self.focused(n)
        else:self.focus_field(n)
        self.park_pointer('read_'+aid);self.focused(n)
        before_zero=allow_blank and self.zero_counter(n)
        options={'attempts':12 if before_zero else 30}
        if preserve_clipboard:options['preserve']=True
        text=self.clip.capture(self.keyboard,lambda:self.focused(n),**options)
        if text is not None:
            value=plain(text);self.field_event(aid,'verified',method='fresh_clipboard_preserved' if preserve_clipboard else 'fresh_clipboard',chars=len(value));return value
        if allow_blank and (before_zero or self.zero_counter(n)):
            time.sleep(.12)
            if self.zero_counter(n):
                self.field_event(aid,'verified',method='isolated_zero_counter_twice',chars=0)
                return ''
        self.field_event(aid,'unreadable',method='no_verified_text_or_zero',zero_before_copy=bool(before_zero))
        if allow_blank:raise RuntimeError('文字框 '+aid+' 无法可靠读取；未确认原有内容或空白计数，未覆盖')
        raise RuntimeError('文本控件复制失败：'+aid)
    def zero_counter(self,n):
        from PIL import ImageGrab
        from task03_capture import checked_grab
        from erp_empty_counter import counter_area,zero_shape
        try:
            aid=n['aid'];actual,_=self.specific(aid,'ZYing.UI.ETextAreaMulti')
            if actual!=n:return False
            area=counter_area(n['rect'])
            self.park_pointer('counter_'+aid)
            im=checked_grab(self.g,n,area,lambda:self.focused(n),lambda box:ImageGrab.grab(bbox=box,all_screens=True),{},aid+'_empty_count',attempts=3,on_obstructed=lambda:self.park_pointer('counter_obstructed'))
            return zero_shape(im)
        except Exception:return False
    def source(self):
        n,_=self.specific('txtSource','ZYing.UI.ETextArea')
        vals=[]
        try:vals.append(self.uia_value(n))
        except Exception:pass
        try:vals.append(self.wrap(n['hwnd']).window_text())
        except Exception:pass
        urls=set()
        for value in vals:
            try:urls.add(canonical(value))
            except (ValueError,TypeError):pass
        if len(urls)==1:return urls.pop()
        require(not urls,'采集网址读取结果冲突')
        n=self.ensure_visible('txtSource','ZYing.UI.ETextArea');self.focus_field(n);v=self.clip.capture(self.keyboard,lambda:self.focused(n));return canonical(v)
    def label_evidence(self,n,aid,*,alternate=True):
        """Read only the header of the exact native field. Bounded OCR retries."""
        from PIL import ImageGrab
        from task03_capture import checked_grab
        from adaptive_wait import get_ocr_engine
        from erp_field_language import classify_label,label_regions,crop_variants
        import numpy as np
        attempts=[];last_image=None
        for i,area in enumerate(label_regions(n['rect'])):
            if i and not alternate:break
            try:
                self.park_pointer('label_'+aid)
                im=checked_grab(self.g,n,area,self.guard,lambda box:ImageGrab.grab(bbox=box,all_screens=True),{},aid,attempts=3,on_obstructed=lambda:self.park_pointer('label_obstructed'))
                last_image=im
                result,_=get_ocr_engine()(np.asarray(crop_variants(im,i))[:,:,::-1].copy())
                text=''.join(str(s) for _,s,c in (result or []) if c>=.65)
                state=classify_label(aid,text)
                attempts.append({'crop':list(area),'text':text[:200],'state':state})
                if state!='unreadable':return state,attempts,last_image
            except Exception as e:
                # Geometry/focus/obstruction failures must not allow a fallback
                # to infer that a hidden target is safe to click.
                attempts.append({'crop':list(area),'error':str(e)[:200],'state':'capture_failed'})
                return 'capture_failed',attempts,last_image
        return 'unreadable',attempts,last_image
    def language_group(self):
        from erp_field_language import ORDER,strictly_grouped
        _,rows,scroll=self.nodes()
        groups=[n for n in rows if n['aid']=='lans' and n['type']=='ZYing.UI.ETabMulti' and n['enabled']]
        require(len(groups)==1,'无法核实唯一文案语言区域 lans')
        fields={}
        for key in ORDER:
            v=[n for n in rows if n['aid']==key and n['type']=='ZYing.UI.ETextAreaMulti' and n['enabled']]
            require(len(v)==1,'语言区域控件不唯一：'+key);fields[key]=v[0]
        require(strictly_grouped(groups[0],fields,self.g.IsChild),'五个文案框不属于同一原生语言区域')
        return groups[0],fields,scroll
    def english(self,n,aid):
        from erp_field_language import LABELS,visible
        state,attempts,image=self.label_evidence(n,aid)
        evidence={'label_attempts':attempts,'label_method':'target_label','label_state':state}
        if state=='verified':
            self.field_event(aid,'label_verified',**evidence);return
        if state=='unreadable':
            # A missing OCR label is not a wrong-language label. Verify the
            # native parent + exact identities, then use TWO other *live*
            # English headers in this very same selected language group.
            # Never cache a previous product/language or ignore a conflict.
            try:
                group,fields,scroll=self.language_group()
                require(fields[aid]==n and visible(n['rect'],scroll['rect']),'待填框位置或语言区域变化')
                anchors={}
                for key in ('txtBullet','txtKeys','txtBrief','txtTitle','txtIntro'):
                    if key==aid or not visible(fields[key]['rect'],scroll['rect']):continue
                    st,observations,_=self.label_evidence(fields[key],key)
                    anchors[key]={'state':st,'attempts':observations}
                    if st=='conflict':break
                    if sum(v['state']=='verified' for v in anchors.values())>=2:break
                evidence.update(group_id=group['hwnd'],group_anchors=anchors)
                require(not any(v['state']=='conflict' for v in anchors.values()),'同一语言区出现非英语或不一致标签')
                require(sum(v['state']=='verified' for v in anchors.values())>=2,'同一语言区缺少两个可核实的英语标签')
                require(self.language_group()==(group,fields,scroll),'核对语言过程中控件位置改变')
                # Recheck target geometry/visibility again before using anchors.
                self.guard()
                evidence.update(label_method='native_group_two_english_headers',label_state='verified')
                self.field_event(aid,'label_verified',**evidence);return
            except Exception as e:evidence['group_error']=str(e)[:300]
        if image is not None and hasattr(self,'root'):
            try:
                path=self.root/'data'/'erp_copy_diagnostics'/str(self.product_id)/(aid+'_label.png')
                path.parent.mkdir(parents=True,exist_ok=True);image.save(path)
                evidence['label_image']=str(path.relative_to(self.root))
            except Exception:pass
        self.field_event(aid,'label_unverified',**evidence)
        raise RuntimeError('无法确认 '+LABELS[aid]+' 为英语输入框；已尝试局部识别及同语言区核对，请检查智赢右侧英语标签与输入框是否完整可见。')
    def inspect_all(self):
        out={}
        for aid in ORDER:
            self.field_event(aid,'locating');n=self.ensure_visible(aid,'ZYing.UI.ETextAreaMulti');self.english(n,aid);out[aid]=self.read_field(n,allow_blank=True)
        return out
    def field_binding(self,n):
        # Compare the original HWND, parent product, geometry and role after
        # each wait. Never retry a changed or newly opened editor.
        actual,_=self.specific(n['aid'],'ZYing.UI.ETextAreaMulti')
        if actual!=n:
            # Pasting multiple lines can resize the same native textarea.
            # Accept only a stable geometry change on the identical live HWND,
            # while native focus remains inside it and the Sale is unchanged.
            require(all(actual.get(k)==n.get(k) for k in ('hwnd','aid','type','visible','enabled','sale_child')),
                    '待填文案框身份已变化：'+n['aid'])
            focus=self.focused(n);time.sleep(.25)
            again,_=self.specific(n['aid'],'ZYing.UI.ETextAreaMulti')
            require(again==actual and self.focused(n)==focus,'待填文案框位置未稳定：'+n['aid'])
            n.update(actual)
            self.field_event(n['aid'],'stable_reflow_verified',reflow_rect=actual['rect'])
        return self.focused(n)
    def guarded_wait(self,n,seconds,expected=None):
        # Do not replace the paste clipboard with a read marker while the
        # custom editor might still be consuming it.
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            self.focused(n);time.sleep(min(.15,max(0,end-time.monotonic())))
            if expected:
                try:value=self.uia_value(n)
                except Exception:value=None
                if value is None:expected=None
                elif plain(value)==expected:break
        self.park_pointer('paste_settle');self.field_binding(n)
    def type_literal(self,n,value):
        # Last-resort input only for a previously proven unchanged, single-line
        # native text field. Unicode packets avoid interpreting +, %, ^, braces
        # as keyboard shortcuts. No Enter, Tab, commands or multi-line typing.
        from native_paste import INPUT,KEYBDINPUT
        require(0<len(value)<=500 and all(ord(ch)>=32 and ord(ch)!=127 for ch in value),'文字包含控制字符，不使用逐字输入备用方案')
        user=ctypes.windll.user32
        user.SendInput.argtypes=[ctypes.c_uint32,ctypes.POINTER(INPUT),ctypes.c_int]
        user.SendInput.restype=ctypes.c_uint32
        units=value.encode('utf-16-le');h=self.field_binding(n)
        require(not any(user.GetAsyncKeyState(k)&0x8000 for k in (0x10,0x11,0x12,0x5b,0x5c)),'检测到修饰键仍按下，停止备用输入')
        for i in range(0,len(units),2):
            require(self.focused(n)==h,'逐字输入时焦点变化，停止')
            code=int.from_bytes(units[i:i+2],'little')
            events=(INPUT*2)()
            for j,flags in enumerate((4,6)):
                events[j].type=1;events[j].event.ki=KEYBDINPUT(0,code,flags,0,0)
            require(user.SendInput(2,events,ctypes.sizeof(INPUT))==2,'逐字输入未被系统完整接受，停止')
        self.field_binding(n)
    def dispatch_field(self,n,value,mode):
        self.focus_field(n);h=self.field_binding(n)
        if mode!='unicode_literal':
            seq=self.clip.set(value)
        self.keyboard.send_keys('^a',pause=.1)
        self.guarded_wait(n,.20)
        require(self.field_binding(n)==h,'全选后焦点变化')
        if mode=='unicode_literal':
            self.type_literal(n,value)
            return
        # Recheck after Ctrl+A, immediately BEFORE paste, not merely before
        # selection. Clipboard tools can otherwise replace the payload.
        require(self.clip.seq()==seq and self.clip.get()==value,'文案剪贴板已变化')
        self.focused(n)
        self.keyboard.send_keys('+{INSERT}' if mode=='shift_insert' else '^v',pause=.14 if mode=='ctrl_v_slow' else .07)
        self.focused(n)
    def apply_one(self,aid,value,old):
        self.field_event(aid,'locating_for_write');n=self.ensure_visible(aid,'ZYing.UI.ETextAreaMulti');self.english(n,aid)
        expected=plain(value);original=plain(old)
        require(expected,'禁止写入空生成文案：'+aid)
        require(self.read_field(n,allow_blank=True)==original,'填写前原文发生变化：'+aid)
        attempts=[]
        modes=['ctrl_v','ctrl_v_slow','shift_insert']
        if aid in ('txtTitle','txtBrief','txtKeys') and len(value)<=500 and all(ord(ch)>=32 and ord(ch)!=127 for ch in value):
            modes.append('unicode_literal')
        for i,mode in enumerate(modes,1):
            # The only retry eligibility is two fresh exact reads of the old
            # content after a settled attempt. Different/partial text or an
            # unproven read is a hard stop, not an overwrite authorization.
            current=self.read_field(n,allow_blank=True)
            if current==expected:
                self.field_event(aid,'paste_verified',paste_attempts=attempts,verified_chars=len(expected));return
            require(current==original,'重试前文字框内容已经变化：'+aid)
            self.field_event(aid,'pasting',paste_attempt=i,paste_mode=mode,paste_attempts=list(attempts))
            self.dispatch_field(n,value,mode)
            # Give asynchronous clipboard consumption and repaint time before
            # the first readback. Keep the same exact focus; no second click.
            self.field_event(aid,'paste_wait',paste_attempt=i,paste_mode=mode)
            self.guarded_wait(n,1.20 if i==1 else 1.70,expected)
            actual=self.read_field(n,allow_blank=True,keep_focus=True,preserve_clipboard=True)
            if actual!=expected:
                # A slow control may still be displaying the old text. Read
                # once more after a separate settle window, without re-pasting.
                self.guarded_wait(n,.65)
                again=self.read_field(n,allow_blank=True,keep_focus=True,preserve_clipboard=True)
            else:again=actual
            evidence={'attempt':i,'mode':mode,'first_read_chars':len(actual),'second_read_chars':len(again),
                      'result':'verified' if again==expected else 'unchanged' if actual==again==original else 'unexpected'}
            attempts.append(evidence)
            if again==expected:
                # Clipboard has now produced the requested content. Confirm
                # with an independent fresh-marker read before leaving the field.
                confirm=self.read_field(n,allow_blank=True,keep_focus=True)
                attempts[-1]['marker_confirmation_chars']=len(confirm)
                if confirm!=expected:
                    attempts[-1]['result']='confirmation_mismatch'
                    self.field_event(aid,'paste_mismatch',paste_attempts=list(attempts),expected_chars=len(expected),actual_chars=len(confirm))
                    raise RuntimeError('文案二次读回核验失败：'+aid)
                self.field_event(aid,'paste_verified',paste_attempts=list(attempts),verified_chars=len(expected));return
            if actual!=original or again!=original:
                self.field_event(aid,'paste_mismatch',paste_attempts=list(attempts),expected_chars=len(expected),actual_chars=len(again))
                raise RuntimeError('文案粘贴后出现非预期内容，停止避免覆盖：'+aid)
            self.field_event(aid,'paste_retry' if i<len(modes) else 'paste_failed',paste_attempts=list(attempts),expected_chars=len(expected),actual_chars=len(again))
        raise FieldPasteUnchanged('文字框 '+aid+' 多种输入方式均未生效（已确认仍是原内容）')
    def submit_button(self):
        n=self.ensure_visible('btnBottom','ZYing.UI.EButton')
        from task03_capture import checked_grab
        from PIL import ImageGrab
        from adaptive_wait import get_ocr_engine
        import numpy as np
        self.park_pointer('submit_button')
        im=checked_grab(self.g,n,n['rect'],self.guard,lambda box:ImageGrab.grab(bbox=box,all_screens=True),{},'copy_submit',attempts=3,on_obstructed=lambda:self.park_pointer('submit_obstructed'))
        result,_=get_ocr_engine()(np.asarray(im.resize((im.width*2,im.height*2)))[:,:,::-1].copy())
        label=''.join(str(s) for _,s,c in (result or []) if c>=.7)
        require('确认提交' in label,'未确认底部文案提交按钮')
        return n
    def editor_identity(self):
        import psutil
        try:created=psutil.Process(self.pid).create_time()
        except (OSError,psutil.Error):return None
        return {'pid':self.pid,'created':created,
                'main':self.h,'detail':self.sale_hwnd,'product_id':self.product_id}
    def detail_reopened(self,pid,old):
        """A new worker alone cannot prove the previously open detail was closed."""
        if not isinstance(old,dict) or old.get('product_id')!=pid or self.product_id!=pid:return False
        if any(type(old.get(k)) is not int or old[k]<=0 for k in ('pid','main','detail')):return False
        if type(old.get('created')) not in (float,int) or old['created']<=0:return False
        self.nodes()
        now=self.editor_identity()
        if not now:return False
        if now['created']>old['created']:return True
        return (now['pid']==old['pid'] and now['created']==old['created'] and now['main']==old['main']
                and now['detail']!=old['detail'] and not self.g.IsWindow(old['detail']))
    def receipt(self):
        # Cache the verified locator, never the receipt text. No second full
        # traversal of the controls while a short loading message is visible.
        try:
            n=self.submit_loader;h=n['hwnd'];g=self.g
            if not (g.IsWindow(h) and g.IsWindowVisible(h) and g.IsChild(self.sale_hwnd,h)
                    and tuple(g.GetWindowRect(h))==tuple(n['rect'])):return ''
            return plain(g.GetWindowText(h) or self.uia_value(n) or self.wrap(h).window_text())
        except Exception:return ''
    def _save_crop(self,crop):
        from task03_capture import checked_grab
        from PIL import ImageGrab
        window=tuple(self.g.GetWindowRect(self.h))
        require(window==self.submit_window_rect,'智赢窗口位置已变化')
        return checked_grab(self.g,{'hwnd':self.h,'rect':list(window)},crop,self.guard,
                            lambda box:ImageGrab.grab(bbox=box,all_screens=True),{},'copy_save_state',attempts=1)
    @staticmethod
    def _save_ocr(im):
        from adaptive_wait import get_ocr_engine
        import numpy as np
        rgb=im.resize((im.width*2,im.height*2))
        result,_=get_ocr_engine()(np.asarray(rgb)[:,:,::-1].copy())
        return classify_save_text(''.join(str(v) for _,v,c in (result or []) if c>=.75))
    def save_signal(self):
        """Sample both regions. A prior bottom success must not mask a new save."""
        self.guard()
        clicked=getattr(self,'submit_pointer',None)
        if clicked is not None and tuple(self.g.GetCursorPos())!=clicked:
            self.park_pointer('observe_save_pointer_moved')
        l,t,r,b=self.submit_pane_rect;cx,cy=(l+r)//2,(t+b)//2
        center=(max(l,cx-240),max(t,cy-120),min(r,cx+240),min(b,cy+120))
        notice=save_notice_bounds(self.submit_button_rect,self.submit_window_rect)
        # Freeze the short-lived center message before native text reads or OCR.
        try:frame=self._save_crop(center)
        except Exception:frame=None
        native=classify_save_text(self.receipt())
        try:middle=self._save_ocr(frame) if frame is not None else 'unreadable'
        except Exception:middle='unreadable'
        bottom=native
        if native=='unknown':
            try:bottom=self._save_ocr(self._save_crop(notice))
            except Exception:bottom='unreadable'
        self.last_save_regions={'native':native,'notice':bottom,'center':middle}
        for state in ('error','loading','unreadable','success'):
            if state in (bottom,middle):return state
        return 'unknown'
    def submit(self,n):
        cur=self.submit_button();require(cur==n,'底部提交按钮位置变化')
        sale,rows,scroll=self.nodes()
        self.submit_window_rect=tuple(self.g.GetWindowRect(self.h))
        self.submit_pane_rect=tuple(scroll['rect'])
        self.submit_button_rect=tuple(cur['rect'])
        a,c,d,e=self.submit_pane_rect
        loaders=[x for x in rows if x['aid']=='loaderOK' and x['type']=='ZYing.UI.ELoader'
                 and x['enabled'] and a<=x['rect'][0]<x['rect'][2]<=d and c<=x['rect'][1]<x['rect'][3]<=e]
        self.submit_loader=loaders[0] if len(loaders)==1 else None
        self.before_save_signal=self.save_signal()
        require(self.before_save_signal!='loading','当前商品仍在提交，不能再次点击')
        require(self.before_save_signal!='error','当前商品存在保存失败提示，未再次点击')
        self.save_diagnostics={'before_signal':self.before_save_signal,'before_regions':self.last_save_regions,
              'editor':self.editor_identity(),'loading_observed':False,'foreground_wait_count':0,
              'verification_method':None,'backend_receipt_verified':False}
        # Recheck the exact native target and associated product after sampling.
        button,viewport=self.specific('btnBottom','ZYing.UI.EButton')
        require(button==cur and viewport==scroll,'底部提交按钮或商品区域变化')
        l,t,r,b=cur['rect'];p=((l+r)//2,(t+b)//2);self.guard()
        require(self.g.WindowFromPoint(p)==cur['hwnd'],'底部提交按钮被遮挡')
        self.submit_pointer=p
        self.mouse.click(coords=p)
        # Observe before disk writes. A failed capture MUST NOT cause a second click.
        try:self.first_save_signal=self.save_signal()
        except Exception:self.first_save_signal=None
    def observe_saved(self,expected):
        # A new explicit receipt, or observed real save-loading transition
        # followed by same-product exact readback, verifies UI completion only.
        # Merely finding our just-pasted values is not a receipt.
        deadline=time.monotonic()+45
        diag=self.save_diagnostics
        def record(**kwargs):
            diag.update(kwargs)
            callback=getattr(self,'submit_progress',None)
            if callback:callback(dict(diag))
        last=None;stable=0
        first=getattr(self,'first_save_signal',None)
        self.first_save_signal=None
        started=time.monotonic()
        while time.monotonic()<deadline:
            self.guard(False)
            if self.g.GetForegroundWindow()!=self.h or not self.g.IsWindowEnabled(self.h):
                stable=0;diag['foreground_wait_count']+=1
                if last!='foreground_wait':record(state='foreground_wait')
                last='foreground_wait';time.sleep(.35);continue
            try:
                signal=first or self.save_signal()
                first=None
                if signal!=last:
                    record(state=signal,regions=getattr(self,'last_save_regions',{}));last=signal
                if signal=='error':
                    record(state='save_error');return False
                if signal=='loading':
                    stable=0
                    if not diag['loading_observed']:record(loading_observed=True)
                    time.sleep(.15);continue
                fresh=(signal=='success' and (self.before_save_signal=='unknown' or diag['loading_observed']))
                if signal=='success' and not fresh:
                    before=diag.get('before_regions') or {}
                    after=getattr(self,'last_save_regions',{}) or {}
                    # An unchanged success label from the last product is not proof.
                    fresh=any(before.get(k)=='unknown' and after.get(k)=='success'
                              for k in ('native','center'))
                if fresh or diag['loading_observed']:
                    sale,_,_=self.nodes()
                    if sale['aid']!=self.product_id:
                        record(state='identity_changed');return False
                    if fresh:
                        record(state='ui_completed',verification_method='new_success_receipt')
                        return True
                    # The legacy fallback requires observed loading followed by two
                    # complete readbacks. Restore the bottom viewport between reads.
                    if signal=='unknown':
                        match=self.inspect_all()==expected
                        self.submit_button()
                        if not match:
                            record(state='readback_mismatch')
                            return False
                        stable+=1;record(exact_field_readbacks=stable)
                        if stable>=2:
                            record(state='ui_completed',verification_method='save_loading_then_same_product_readback')
                            return True
                    else:stable=0
            except Exception as e:
                stable=0
                record(last_check_error=str(e)[:240])
            time.sleep(.15 if time.monotonic()-started<3 else .5)
        record(state='timeout_unverified')
        return False

class BrowserIdentityChanged(RuntimeError):
    pass

class BrowserFocusLost(RuntimeError):
    pass

class Browser:
    def __init__(self,root,platform,*,role='copy'):
        import win32gui as g
        from pywinauto import Desktop,keyboard,mouse
        from task04_browser import load_browser
        from task04_ads import role_selector
        from task04_focus import bring_browser
        self.g=g;self.keyboard=keyboard;self.mouse=mouse;self.desk=Desktop(backend='uia');self.cfg=load_browser(root);self.select=role_selector(root,self.cfg,role);self.platform=platform;self.root=Path(root)
        require(self.cfg['browser'] in ('adspower','edge'),'自动文案请选择 Edge 或 SunBrowser')
        self.target=self.select(self.cfg);self.h=self.target['hwnd'];require(bring_browser(self.target,{}),'无法切换到文案浏览器')
        self.clip=NativeClipboard(g,self.guard)
        # Source extraction must work from any selected browser tab. AI identity
        # is bound later, after the requested Amazon product has been read.
        self.initial_id=None if self.cfg['browser']=='edge' else self.selected_id();self.copy_id=None
        import psutil
        self.session={**self.target,'process_created':psutil.Process(self.target['pid']).create_time()}
        self.copy_tab_file=self.root/'data'/'copy_ai_tabs.json'
        self.source_diagnostics={}
    def browser_identity(self):
        # Separate a genuinely changed browser from a temporary loss of
        # foreground. Never recover from ambiguous or changed window identity.
        try:current=self.select(self.cfg)
        except Exception as e:raise BrowserIdentityChanged('目标浏览器 窗口无法唯一核实：'+str(e)[:200]) from e
        if current!=self.target:raise BrowserIdentityChanged('目标浏览器 HWND/PID/EXE 已变化，停止')
    def guard(self):
        self.browser_identity()
        if self.g.GetForegroundWindow()!=self.h or self.g.IsIconic(self.h):
            raise BrowserFocusLost('目标浏览器 暂时失去前台')
    def source_guard(self,rid):
        # Only at read-only Amazon stage boundaries, never inside a key
        # sequence, AI composition, or ERP writing. A changed tab is fatal.
        diag=getattr(self,'source_diagnostics',{});self.source_diagnostics=diag
        try:self.guard()
        except BrowserFocusLost:
            previous=self.g.GetForegroundWindow()
            event={'foreground_hwnd':previous,'target_hwnd':self.h,'minimized':bool(self.g.IsIconic(self.h))}
            events=diag.setdefault('source_foreground_events',[]);events.append(event)
            # First allow a brief transient switch to settle, without input.
            for _ in range(8):
                time.sleep(.25)
                try:self.guard();event['outcome']='returned_without_activation';break
                except BrowserFocusLost:continue
            else:
                self.browser_identity()
                # Recover only the original, unambiguous window; never use
                # coordinates, new browsers, task switching, or arbitrary keys.
                if diag.get('source_reactivation_count',0)>=2:
                    event['outcome']='recovery_limit';raise BrowserFocusLost('Amazon 读取期间浏览器反复失焦，已达到恢复上限')
                diag['source_reactivation_count']=diag.get('source_reactivation_count',0)+1
                from task04_focus import bring_browser
                detail={};event['activation']=detail
                if not bring_browser(self.target,detail):
                    event['outcome']='activation_failed';raise BrowserFocusLost('Amazon 读取期间无法恢复原浏览器前台')
                self.guard();event['outcome']='reactivated'
        require(self.selected_id()==rid,'Amazon 当前标签已变化，停止，不切换其他标签')
    def wrap(self):return self.desk.window(handle=self.h).wrapper_object()
    def chrome_owned(self,e):
        try:
            p=e.parent()
            for _ in range(60):
                if p is None or p.element_info.control_type=='Document':return False
                if p.element_info.handle==self.h:return True
                p=p.parent()
        except Exception:pass
        return False
    def address(self,background=False):
        if getattr(self,'cfg',{}).get('browser')=='edge':
            from task04_ads import edge_current
            guard=self.browser_identity if background else self.guard
            guard();value=edge_current(self.root,self.h);guard()
            return value
        # Non-invasive: safe during composition. Never steal focus here.
        from copy_browser_address import is_address_control,wrapper_values,unique_address
        guard=self.browser_identity if background else self.guard
        guard();out=[];counts={'edits':0,'named':0,'chrome':0,'readable':0}
        for e in self.wrap().descendants(control_type='Edit'):
            counts['edits']+=1
            try:
                i=e.element_info
                if not e.is_visible() or not is_address_control(i.name,getattr(i,'automation_id',''),getattr(i,'class_name','')):continue
                counts['named']+=1
                if not self.chrome_owned(e):continue
                counts['chrome']+=1
                val=unique_address(wrapper_values(e))
                if val:counts['readable']+=1;out.append(val)
            except ValueError:
                self.source_diagnostics['address_control_counts']=counts;raise
            except Exception:continue
        guard();self.source_diagnostics['address_control_counts']=counts
        value=unique_address(out)
        require(value is not None,'浏览器地址栏未识别到可信URL')
        return value
    def focused_address(self,rid):
        # Raw UIA focus can expose the omnibox when wrapper enumeration cannot.
        from copy_browser_address import is_address_control
        from pywinauto.uia_defines import IUIA
        self.guard();require(self.selected_id()==rid,'当前标签变化，未读取或输入地址')
        uia=IUIA().iuia;focused=uia.GetFocusedElement()
        require(focused is not None,'地址栏焦点不可读')
        require(focused.CurrentControlType==50004 and not focused.CurrentIsPassword and
                is_address_control(focused.CurrentName,focused.CurrentAutomationId,focused.CurrentClassName),'地址栏焦点不是可信的浏览器地址栏')
        node=focused;walker=uia.RawViewWalker;owned=False
        for _ in range(60):
            if node is None or node.CurrentControlType==50030:break
            if node.CurrentNativeWindowHandle==self.h:owned=True;break
            node=walker.GetParentElement(node)
        require(owned,'地址栏不属于浏览器顶层')
        return uia,focused
    def focus_omnibox(self,rid):
        self.guard();require(self.selected_id()==rid,'目标浏览器标签发生变化')
        self.keyboard.send_keys('^l');end=time.monotonic()+6;last=''
        while time.monotonic()<end:
            self.guard();require(self.selected_id()==rid,'地址栏定位时标签发生变化')
            try:return self.focused_address(rid)
            except Exception as e:last=str(e)[:180]
            time.sleep(.2)
        raise RuntimeError('Ctrl+L 后未核实浏览器地址栏焦点：'+last)
    def copy_omnibox(self,rid):
        # Clipboard sentinel + fresh copy; ensure exact focus remains via raw UIA.
        from copy_browser_address import normalized_address
        uia,focused=self.focus_omnibox(rid)
        def focus():
            current_uia,current=self.focused_address(rid)
            require(uia.CompareElements(focused,current),'地址栏焦点发生变化')
        val=self.clip.capture(self.keyboard,focus)
        focus();self.keyboard.send_keys('{ESC}')
        self.guard();require(self.selected_id()==rid,'读取地址后标签改变')
        value=normalized_address(val)
        require(value is not None,'地址栏复制未返回可信网址')
        return value
    def source_address(self,rid):
        self.guard();require(self.selected_id()==rid,'Amazon 标签变化')
        self.source_diagnostics=getattr(self,'source_diagnostics',{})
        try:
            v=self.address();self.source_diagnostics['source_address_method']='native_read';return v
        except Exception as e:
            self.source_diagnostics['passive_address_error']=str(e)[:200]
        self.guard();require(self.selected_id()==rid,'Amazon 标签变化')
        v=self.copy_omnibox(rid);self.source_diagnostics['source_address_method']='verified_omnibox_copy';return v
    def tabs(self):
        out=[]
        for e in self.wrap().descendants(control_type='TabItem'):
            if not self.chrome_owned(e):continue
            try:out.append((tuple(e.element_info.element.GetRuntimeId()),e,bool(e.is_selected())))
            except Exception:pass
        require(out and len({x[0] for x in out})==len(out),'浏览器标签无法唯一识别');return out
    def selected_id(self,background=False):
        guard=self.browser_identity if background else self.guard
        guard()
        if getattr(self,'cfg',{}).get('browser')=='edge':
            from task04_ads import _edge_extension
            if not getattr(self,'edge_tab_probe',False):
                try:
                    ids=[rid for rid,_,selected in self.tabs() if selected]
                    if len(ids)==1:return ids[0]
                except Exception:pass
            tab=_edge_extension(self.root,self.h,return_tab=True)
            guard();self.edge_tab_probe=True
            return tab
        ids=[rid for rid,_,selected in self.tabs() if selected];require(len(ids)==1,'无法核实当前选中浏览器标签');return ids[0]
    def check_copy(self,fresh=False,background=False):
        if background:
            self.browser_identity();require(self.selected_id(background=True)==self.copy_id,'当前标签不是本次专用文案标签')
            a=self.address(background=True)
        else:
            self.guard();require(self.selected_id()==self.copy_id,'当前标签不是本次专用文案标签')
            a=self.address()
        fixed=getattr(self,'fixed_chat_id',None)
        if fixed:
            from fixed_dialogs import chat_id
            require(chat_id(a)==fixed,'已离开固定文案对话')
            self.chat_id=fixed
            return
        if fresh:require(self.is_fresh(a),'不是空白文案页')
        else:
            from task04b86_engine import platform_for_address
            require(platform_for_address(a)==self.platform,'文案 AI 网页已变化')
            from urllib.parse import urlsplit
            p=urlsplit(a if '://' in a else 'https://'+a).path
            formal=(re.fullmatch(r'/chat/([0-9]+)',p) if self.platform=='豆包' else re.fullmatch(r'/c/([0-9a-fA-F-]+)',p))
            if formal:
                ident=formal.group(1)
                require(not getattr(self,'chat_id',None) or self.chat_id==ident,'AI正式对话发生变化')
                self.chat_id=ident
            elif getattr(self,'chat_id',None):raise ValueError('AI已离开本次正式对话')
    def is_fresh(self,a):
        from urllib.parse import urlsplit
        from batch_paste import fresh_url
        if self.platform=='豆包':return fresh_url(a)
        u=urlsplit(a if '://' in a else 'https://'+a)
        return self.platform=='ChatGPT' and u.scheme=='https' and u.hostname in ('chatgpt.com','www.chatgpt.com') and not u.username and not u.password and u.port in (None,443) and u.path in ('','/') and not u.query and not u.fragment
    def select_tab(self,rid):
        self.guard()
        if self.selected_id()==rid:return
        found=[e for ident,e,_ in self.tabs() if ident==rid]
        require(len(found)==1,'原浏览器标签已不存在')
        found[0].select()
        end=time.monotonic()+8
        while time.monotonic()<end:
            self.guard()
            if self.selected_id()==rid:return
            time.sleep(.2)
        raise RuntimeError('浏览器标签切换未核实')
    def new_tab(self):
        self.guard();before={x[0] for x in self.tabs()}
        self.keyboard.send_keys('^t',pause=.06)
        end=time.monotonic()+12
        while time.monotonic()<end:
            self.guard();tabs=self.tabs();new={x[0] for x in tabs}-before
            if len(new)==1 and len(tabs)==len(before)+1 and self.selected_id() in new:return new.pop()
            time.sleep(.25)
        raise RuntimeError('新建临时/文案标签未核实；不再开第二个')
    def open_amazon(self,url):
        self.guard();self.source_return_id=self.selected_id()
        self.source_diagnostics=getattr(self,'source_diagnostics',{});self.source_diagnostics['source_phase']='open_amazon'
        try:current=canonical(self.source_address(self.source_return_id))
        except (BrowserIdentityChanged,BrowserFocusLost):raise
        except Exception as e:
            # A read error on the *old* page must not block a new verified tab.
            # Never navigate or type into the old tab if its URL is unknown.
            self.guard();require(self.selected_id()==self.source_return_id,'原浏览器标签变化')
            self.source_diagnostics=getattr(self,'source_diagnostics',{})
            self.source_diagnostics['initial_address_error']=str(e)[:200];current=None
        if current==url:
            self.amazon_id=self.source_return_id;self.amazon_owned=False
        else:
            self.amazon_id=self.new_tab();self.amazon_owned=True
            self.source_diagnostics['source_tab_created']=True;self.source_diagnostics['source_phase']='navigate_amazon'
            self.navigate_amazon(url)
        self.amazon_url=url
    def navigate_amazon(self,url,source_view=False):
        desired=('view-source:' if source_view else '')+canonical(url)
        self.navigate_tab(self.amazon_id,desired)
    def navigate_tab(self,rid,desired):
        from copy_browser_address import normalized_address
        require(normalized_address(desired)==desired,'目标网址格式不受支持')
        uia,focused=self.focus_omnibox(rid)
        def focus():
            _,current=self.focused_address(rid)
            require(uia.CompareElements(focused,current),'地址栏焦点变化，未执行跳转')
        seq=self.clip.set(desired);focus()
        require(self.clip.seq()==seq and self.clip.get()==desired,'网址剪贴板变化')
        self.keyboard.send_keys('^v',pause=.05);time.sleep(.15);focus()
        # Read back the exact typed URL before pressing Enter.
        copied=self.clip.capture(self.keyboard,focus)
        require(normalized_address(copied)==desired,'输入网址回读不一致；未跳转')
        focus();self.keyboard.send_keys('{ENTER}')
    def copy_records(self):
        if not self.copy_tab_file.exists():return {}
        records=json.loads(self.copy_tab_file.read_text(encoding='utf-8'))
        require(isinstance(records,dict),'文案专用标签记录损坏；停止，不再开新标签')
        return records
    def remember_copy(self,state,url=''):
        from core import write_json
        records=self.copy_records()
        records[self.platform]={'session':self.session,'tab_id':list(self.copy_id),'state':state,'url':url}
        write_json(self.copy_tab_file,records)
    def await_fresh_copy(self):
        end=time.monotonic()+60
        while time.monotonic()<end:
            self.guard();require(self.selected_id()==self.copy_id,'文案专用标签改变')
            try:
                if self.is_fresh(self.address()):
                    # A unique editable blank composer means navigation has loaded.
                    try:self.composer()
                    except Exception:
                        if self.platform!='豆包':raise
                        from auto_draft import AutoAdapter
                        a=AutoAdapter(self.root,expected=self.target,role='copy');a.preflight(timeout=5);a.require_empty()
                    return
            except Exception:pass
            time.sleep(.6)
        raise RuntimeError('文案专用'+self.platform+'空白页未就绪（登录、加载或草稿未清空）；未发送，不再打开新标签。')
    def prepare_copy(self):
        from core import URLS,read_config
        from task04b import platform_for_address
        require(self.platform in URLS,'文案平台配置错误')
        self.guard();self.chat_id=None
        from fixed_dialogs import role_id,select_existing
        fixed=role_id(self.root,'copy')
        if fixed:
            require(self.platform=='豆包','固定豆包模式下文案平台必须选择豆包')
            self.fixed_chat_id=fixed
            self.copy_id=select_existing(self,'copy',fixed,restore=True);self.check_copy(False)
            require(self.copy_editor_idle(),'固定文案对话仍在生成，请等完成后再发送新商品')
            self.reveal_copy_latest()
            # A text-only UIA composer could still have an old attachment.
            # The same visual empty-draft gate as the image path is necessary.
            from auto_draft import AutoAdapter
            a=AutoAdapter(self.root,expected=self.target,role='copy');a.fixed_chat_id=fixed;a.require_fixed_idle()
            self.check_copy(False)
            self.remember_copy('active',self.address())
            return 'reuse_fixed_conversation'
        records=self.copy_records()
        rec=records.get(self.platform,{})
        require(isinstance(rec,dict),'文案专用标签记录损坏')
        ids={rid for rid,_,_ in self.tabs()}
        owned=tuple(rec.get('tab_id') or ())
        if rec.get('session')==self.session and owned in ids:
            self.copy_id=owned;self.select_tab(owned)
            a=self.address()
            if self.is_fresh(a):
                self.await_fresh_copy();self.remember_copy('active');return 'reuse_owned_blank'
            require(rec.get('state')=='complete' and a==rec.get('url') and platform_for_address(a)==self.platform,
                    '已有文案专用标签，但上次结果未核实或网页已改变；请在该标签打开空白新对话后重试，不新增标签。')
            # Only a previously completed, unchanged, program-owned conversation
            # may be navigated to a new chat. Never reset an unrelated AI/image tab.
            self.check_copy(False)
            require(self.idle(),'上次文案对话尚未结束；未重置')
            self.find_composer();self.check_copy(False);require(self.address()==a,'上次文案网址改变；未重置')
            self.remember_copy('opening')
            self.navigate_tab(owned,URLS[self.platform]);self.chat_id=None
            self.await_fresh_copy();self.remember_copy('active');return 'reuse_owned_completed'
        # With different AI platforms a visible blank page of the configured
        # platform cannot be the configured image page. With the same platform
        # reserve a separate tab instead of guessing which one is for images.
        from task04a import load_ai_settings,MODES
        image_platforms=set(MODES[load_ai_settings(self.root)['mode']])
        image_platforms.add(read_config(self.root/'data'/'config.json')['image_ai'])
        if self.platform not in image_platforms:
            original=self.selected_id()
            candidates=[original]
            for rid,e,_ in self.tabs():
                name=str(e.element_info.name or '').casefold()
                if rid!=original and any(x in name for x in (('豆包','doubao') if self.platform=='豆包' else ('chatgpt',))):candidates.append(rid)
            for rid in candidates:
                self.select_tab(rid)
                if not self.is_fresh(self.address()):continue
                self.copy_id=rid
                # Do not open another tab on a login wall or unverified draft.
                self.await_fresh_copy()
                self.remember_copy('active');return 'reuse_existing_blank'
            self.select_tab(original)
        # Create only one dedicated AI tab and remember it before navigation.
        self.copy_id=self.new_tab();self.remember_copy('opening')
        self.navigate_tab(self.copy_id,URLS[self.platform])
        self.await_fresh_copy();self.remember_copy('active');return 'created_dedicated'
    def record_copy_complete(self):
        try:self.check_copy(False);address=self.address()
        except BrowserFocusLost:
            self.check_copy(False,background=True);address=self.address(background=True)
        require(bool(self.chat_id),'正式文案会话未核实')
        self.remember_copy('complete',address)

    def document(self,background=False):
        (self.browser_identity if background else self.guard)();docs=[e for e in self.wrap().descendants(control_type='Document') if e.is_visible()]
        # Ignore nested iframe documents only if their outer document is unique.
        outer=[]
        for e in docs:
            p=e.parent();nested=False
            while p is not None:
                if p.element_info.control_type=='Document':nested=True;break
                if p.element_info.handle==self.h:break
                p=p.parent()
            if not nested:outer.append(e)
        require(len(outer)==1,'网页主文档不可读或不唯一');return outer[0]
    def read_amazon(self,url):
        deadline=time.monotonic()+45;last=None;confirmed=False
        self.source_diagnostics=getattr(self,'source_diagnostics',{});self.source_diagnostics['source_phase']='read_product_page'
        while time.monotonic()<deadline:
            # Recover focus only between read attempts; never continue a
            # partially performed clipboard/keyboard operation.
            self.source_guard(self.amazon_id)
            try:
                if not confirmed:
                    require(canonical(self.source_address(self.amazon_id))==url,'尚未到达目标 Amazon ASIN')
                    confirmed=True
                doc=self.document();nodes=doc.descendants()
                def find(aid):return [n for n in nodes if str(n.element_info.automation_id)==aid]
                def content(w):
                    v=safe_value(w)
                    if v and v.strip():return v
                    names=[str(n.element_info.name or '') for n in w.descendants(control_type='Text')]
                    if names:return '\n'.join(dict.fromkeys(x for x in names if x))
                    return str(w.element_info.name or '')
                titles=find('productTitle');bullets=find('feature-bullets');desc=find('productDescription')
                self.source_diagnostics['product_field_counts']={'title':len(titles),'bullets':len(bullets),'description':len(desc)}
                require(len(titles)==1 and len(bullets)<=1 and len(desc)<=1,'Amazon 商品字段尚未唯一识别')
                b=[content(n) for n in bullets[0].descendants(control_type='ListItem')] if bullets else []
                require(b or desc,'仅标题可见；等待详情加载')
                now=check_content(content(titles[0]),b,content(desc[0]) if desc else '')
                self.guard();require(self.selected_id()==self.amazon_id,'Amazon 标签变化')
                if last==now:
                    # Two stable reads + freshly verified exact ASIN, instead
                    # of Ctrl+L/Ctrl+C/Esc for every poll.
                    require(canonical(self.source_address(self.amazon_id))==url,'采集结束时 Amazon ASIN 不符')
                    self.source_diagnostics['extraction_method']='amazon_browser_accessibility';return now
                last=now
            except BrowserIdentityChanged:raise
            except BrowserFocusLost as e:
                last=None;confirmed=False;self.source_diagnostics['last_product_read_error']=str(e)[:200]
            except Exception as e:
                last=None;self.source_diagnostics['last_product_read_error']=str(e)[:200]
                # Recheck after a failed final URL verification, but an
                # unavailable DOM alone is not a reason to refocus the bar.
                if 'ASIN' in str(e):confirmed=False
            time.sleep(.6)
        # Confirm the same product again at the source-view boundary.
        self.source_guard(self.amazon_id)
        require(canonical(self.source_address(self.amazon_id))==url,'Amazon 商品页地址未核实，停止')
        return self.read_source_view(url)
    def read_source_view(self,url):
        from amazon_content import parse_html
        self.source_diagnostics['source_phase']='read_browser_source'
        self.source_guard(self.amazon_id);self.navigate_amazon(url,source_view=True);end=time.monotonic()+30
        def tab_guard():
            self.guard();require(self.selected_id()==self.amazon_id,'源码视图不是原 Amazon 临时标签')
        def verified_url():
            tab_guard();a=self.source_address(self.amazon_id)
            require(a.startswith('view-source:') and canonical(a[len('view-source:'):])==url,'源码视图网址不符')
        stable=0
        while time.monotonic()<end:
            try:
                self.source_guard(self.amazon_id);verified_url();stable+=1
                if stable>=2:break
            except BrowserIdentityChanged:raise
            except Exception as e:stable=0;self.source_diagnostics['last_source_view_error']=str(e)[:200]
            time.sleep(.5)
        else:raise RuntimeError('Amazon 源码视图无法核实')
        # Read only the visible page source, never invoke an interactive URL
        # fallback while text is selected for the clipboard copy.
        from native_paste import focused_control,GUI,U32
        import win32process as wp
        from pywinauto.uia_defines import IUIA
        self.wp=wp
        self.source_guard(self.amazon_id);verified_url();l,t,r,b=self.g.GetClientRect(self.h);l,t=self.g.ClientToScreen(self.h,(l,t));r,b=self.g.ClientToScreen(self.h,(r,b))
        p=(l+(r-l)//2,t+(b-t)//2)
        require(self.g.GetAncestor(self.g.WindowFromPoint(p),2)==self.h,'源码页面被遮挡')
        self.mouse.click(coords=p);time.sleep(.2)
        def focus():
            tab_guard();native=focused_control(self,ctypes.windll.user32)
            # Chromium renderer focus plus document ownership, not address bar.
            uia=IUIA().iuia;node=uia.GetFocusedElement();walker=uia.RawViewWalker;in_page=False
            for _ in range(60):
                if node is None:break
                if node.CurrentControlType==50030:in_page=True
                if node.CurrentNativeWindowHandle==self.h:break
                node=walker.GetParentElement(node)
            require(in_page or native.get('focused_class')=='Chrome_RenderWidgetHostHWND','源码文本区域焦点未核实')
        ctypes.windll.user32.GetGUIThreadInfo.argtypes=[U32,ctypes.POINTER(GUI)]
        ctypes.windll.user32.GetGUIThreadInfo.restype=ctypes.c_int
        raw=self.clip.capture(self.keyboard,focus);require(raw is not None,'未复制到 Amazon 页面源码')
        verified_url();result=parse_html(raw)
        self.source_diagnostics['extraction_method']='amazon_browser_source_view'
        return result

    def close_amazon(self,url):
        self.guard();a=self.source_address(self.amazon_id);require(self.selected_id()==self.amazon_id and canonical(a.removeprefix('view-source:'))==url,'不关闭其他标签')
        if not self.amazon_owned:
            if a.startswith('view-source:'):self.navigate_amazon(url)
            return
        self.keyboard.send_keys('^w',pause=.05)
        time.sleep(.3);self.guard()
        self.select_tab(self.source_return_id)
    def find_composer(self):
        from task04b import address_name
        doc=self.document();c=[]
        for e in doc.descendants(control_type='Edit'):
            try:
                name=str(e.element_info.name or '')+' '+str(e.element_info.automation_id or '')
                if e.is_visible() and e.is_enabled() and not address_name(name) and any(x in name.casefold() for x in ('发送消息','发消息','message','prompt-textarea','ask anything','问任何问题','输入消息')):
                    c.append(e)
            except Exception:pass
        require(len(c)==1,'无法核实 AI 文案输入框');require(safe_value(c[0]) is not None and not plain(safe_value(c[0])),'文案输入框非空或内容未知')
        return c[0]
    def composer(self):
        self.check_copy(True);return self.find_composer()
    def verify_doubao_draft(self,phase,expected):
        from doubao_draft_bridge import verify_draft
        self.check_copy(True)
        from doubao_draft_bridge import CopyProbe
        diag=CopyProbe()
        self.draft_diagnostics[phase]=diag
        if getattr(self,'draft_progress',None):self.draft_progress(phase)
        verify_draft(self.root,self.address(),expected,diag,require_reply=bool(getattr(self,'fixed_chat_id',None)))
        self.check_copy(True)
        require(diag.get('verified') is True,'豆包输入框未核实，不发送')

    def verify_copy_paste(self,phase,prompt):
        from doubao_draft_bridge import normalized,fingerprint
        from image_dom import check_batch_abort
        from doubao_draft_bridge import copy_plain
        d=self.draft_diagnostics
        for attempt in range(3):
            try:
                self.verify_doubao_draft(phase,prompt)
                return
            except RuntimeError:
                proof=d.get(phase,{})
                d.setdefault('paste_events',[]).append({**dict(proof),'index':attempt+1})
                actual=getattr(proof,'observed',None)
                if not (getattr(self,'fixed_chat_id',None) and actual and proof.get('state')=='text_mismatch'
                        and proof.get('actual_sha256')==fingerprint(normalized(actual))
                        and proof.get('expected_sha256')==fingerprint(normalized(prompt))
                        and not d.get('send_action_started')):raise
                end=re.search(r'文案结束：(\d{9} [a-f0-9]{32})\s*$',prompt)
                if not end:raise
                identity=end.group(1)
                start='文案开始：'+identity
                if (prompt.count(start)!=1 or actual.count(start)!=1 or actual.count('文案开始：')!=1
                        or actual.count('文案结束：')!=1 or not actual.rstrip().endswith('文案结束：'+identity)
                        or normalized(actual).split(start)[1]!=normalized(prompt).split(start)[1]
                        or not normalized(actual).startswith(normalized(prompt)[:48])):raise
            check_batch_abort()
            # Re-read the exact damaged editor before each replacement or cleanup.
            self.verify_doubao_draft('repair_guard',normalized(actual))
            if attempt==2:
                self.check_copy(True);check_batch_abort()
                self.keyboard.send_keys('^a',pause=.05)
                self.keyboard.send_keys('{BACKSPACE}',pause=.05)
                self.verify_doubao_draft('repair_empty','')
                d['mismatch_cleared']=True
                raise RuntimeError('本次文案粘贴两次修复仍未通过，已核实输入框清空，未发送。')
            # Plain paste avoids editor Markdown transformations. Last attempt
            # folds body line breaks only, leaving the reply template intact.
            value=copy_plain(prompt)
            if attempt:
                head,sep,tail=value.partition('文案开始：')
                value=normalized(head)+'\n'+sep+tail
            seq=self.clip.set(value)
            self.verify_doubao_draft('repair_dispatch',normalized(actual))
            require(self.clip.seq()==seq and self.clip.get()==value,'文案剪贴板已变化')
            self.check_copy(True);check_batch_abort()
            d['repair_attempts']=attempt+1
            self.keyboard.send_keys('^a',pause=.05)
            self.keyboard.send_keys('^+v',pause=.05)

    def recover_verified_draft(self, prompt, pid, url, source, prior=None, checkpoint=lambda **kw:None):
        from fixed_dialogs import role_id,select_existing
        from doubao_draft_bridge import verify_draft,normalized,fingerprint
        from copy_draft_recovery import candidates
        require(self.platform=='豆包','仅支持固定豆包文案对话草稿恢复')
        fixed=role_id(self.root,'copy');require(fixed,'没有固定文案对话')
        self.fixed_chat_id=fixed
        self.copy_id=select_existing(self,'copy',fixed,restore=True);self.check_copy(True)
        # Focus only a unique native editor when one is exposed. Otherwise the
        # read-only extension must confirm that the existing editor has focus.
        try:
            from task04b import address_name
            edits=[]
            for e in self.document().descendants(control_type='Edit'):
                name=str(e.element_info.name or '')+' '+str(e.element_info.automation_id or '')
                if e.is_visible() and e.is_enabled() and not address_name(name) and any(x in name.casefold() for x in ('发送消息','发消息','message','prompt-textarea','ask anything','问任何问题','输入消息')):edits.append(e)
            if len(edits)==1:edits[0].set_focus();time.sleep(.12)
        except Exception:pass
        self.draft_diagnostics={'method':'recover_existing_text_draft','send_action_started':False}
        from doubao_draft_bridge import CopyProbe
        diag=CopyProbe()
        self.draft_diagnostics['existing_draft']=diag
        try:verify_draft(self.root,self.address(),prompt,diag,timeout=4,require_reply=True)
        except Exception:
            if diag.get('state')!='text_mismatch':raise
        self.check_copy(True)
        if not diag.get('verified'):
            if diag.get('state')=='text_mismatch' and diag.get('actual_normalized_chars')==0:
                # An empty editor is not a conflicting draft. It is safe to
                # use the normal paste path only after a fresh, independent
                # empty-editor and idle/no-attachments proof for this exact tab.
                if prior is not None:
                    from copy_task_router import classify
                    from amazon_content import canonical
                    require(prior.get('product_id')==pid and canonical(prior.get('amazon_url',''))==canonical(url)
                            and classify(prior)=='unsent','旧文案任务并非当前商品的已确认未发送任务')
                idle=False
                for attempt in range(4):
                    self.check_copy(True)
                    if self.copy_editor_idle():idle=True;break
                    if attempt<3:time.sleep(.5)
                require(idle,'固定文案对话尚未确认空闲；未粘贴、未发送。')
                self.reveal_copy_latest()
                from auto_draft import AutoAdapter
                a=AutoAdapter(self.root,expected=self.target,role='copy');a.fixed_chat_id=fixed
                a.require_fixed_idle()
                self.check_copy(True)
                empty_diag={}
                verify_draft(self.root,self.address(),'',empty_diag,require_reply=True)
                require(empty_diag.get('verified') is True,'豆包输入框未核实为空；未粘贴。')
                require(self.copy_editor_idle(),'豆包文案对话状态已变化，未粘贴。')
                proof={'original_mismatch':dict(diag),'empty_editor':empty_diag,'idle_verified':True}
                checkpoint(empty_draft_recovery=True,doubao_draft_diagnostics={**self.draft_diagnostics,'empty_recovery':proof})
                try:
                    self.paste_prompt(prompt)
                finally:
                    self.draft_diagnostics=getattr(self,'draft_diagnostics',{})
                    self.draft_diagnostics.setdefault('send_action_started',False)
                    self.draft_diagnostics['empty_recovery']=proof
                self.check_copy(True)
                return 'verified_empty_draft_pasted'
            options=candidates(self.root,pid,url,source,fixed,prior)
            old=options.get(diag.get('actual_sha256'))
            # A prior unsent editor must still match its archived damaged readback.
            if old is None and prior and getattr(diag,'observed',None):
                previous=(prior.get('doubao_draft_diagnostics') or {}).get('after_paste') or {}
                original=prior.get('prompt') or ''
                token=prior.get('task_token') or ''
                text=diag.observed
                if (previous.get('state')=='text_mismatch' and previous.get('expected_sha256') in options
                    and previous['expected_sha256']==fingerprint(normalized(original))
                    and previous.get('actual_sha256')==fingerprint(normalized(text))
                    and prior.get('fixed_chat_id')==fixed and re.fullmatch('[a-f0-9]{32}',token)
                    and text.count('文案开始：'+pid+' '+token)==1 and text.rstrip().endswith('文案结束：'+pid+' '+token)):
                    old=normalized(text)
            require(old is not None and diag.get('actual_normalized_chars',0)>0,
                    '豆包已有草稿，但与本商品未发送记录不一致；未覆盖、未发送。')
            # Repeat exact editor proof immediately before replacing text. An
            # old test task contributes no production authorization.
            self.verify_doubao_draft('before_replace',old)
            checkpoint(draft_replacement_intent=True,doubao_draft_diagnostics=self.draft_diagnostics)
            seq=self.clip.set(prompt);self.check_copy(True)
            require(self.clip.seq()==seq and self.clip.get()==prompt,'文案剪贴板发生变化')
            self.verify_doubao_draft('before_replace_dispatch',old)
            self.keyboard.send_keys('^a',pause=.05);self.keyboard.send_keys('^v',pause=.05)
            self.verify_copy_paste('after_replace',prompt)
            checkpoint(draft_replaced_verified=True,doubao_draft_diagnostics=self.draft_diagnostics)
        self.expected_prompt=prompt;self.visual_draft=True
        self.reply_focus_recovered=False;self.reply_copy_attempted=False
        self.check_copy(True)
        return 'verified_existing_draft'

    def paste_doubao_prompt(self,prompt):
        # Preserve the established native Ctrl+V path; the extension only
        # reads the currently focused input, never pastes or sends.
        self.draft_diagnostics={'method':'doubao_focused_editor_dom','paste_dispatched':False}
        try:edit=self.composer()
        except Exception:edit=None
        if edit is not None:
            edit.set_focus();time.sleep(.12)
            require(bool(edit.element_info.element.CurrentHasKeyboardFocus),'AI 输入框没有键盘焦点')
            self.verify_doubao_draft('before_paste','')
            seq=self.clip.set(prompt);self.check_copy(True)
            require(bool(edit.element_info.element.CurrentHasKeyboardFocus) and self.clip.seq()==seq and self.clip.get()==prompt,'AI 剪贴板或焦点变化')
            self.draft_diagnostics['paste_intent']=True
            self.keyboard.send_keys('^v',pause=.05)
        else:
            from auto_draft import AutoAdapter
            a=AutoAdapter(self.root,expected=self.target,role='copy');a.fixed_chat_id=getattr(self,'fixed_chat_id',None)
            pt,_=a.preflight(timeout=8);a.require_empty();a.focus_for_paste(pt)
            self.verify_doubao_draft('before_paste','')
            seq=a.set_text(prompt);a.verify_text(prompt,seq);self.check_copy(True)
            self.draft_diagnostics['paste_intent']=True
            a.paste()
        self.draft_diagnostics['paste_dispatched']=True
        self.verify_copy_paste('after_paste',prompt)
        self.visual_draft=True

    def paste_prompt(self,prompt):
        self.check_copy(True);self.expected_prompt=prompt
        self.reply_focus_recovered=False;self.reply_copy_attempted=False
        if self.platform=='豆包':
            self.paste_doubao_prompt(prompt);return
        edit=self.composer()
        edit.set_focus();time.sleep(.12)
        require(bool(edit.element_info.element.CurrentHasKeyboardFocus),'AI 输入框没有键盘焦点')
        seq=self.clip.set(prompt);self.check_copy(True);require(bool(edit.element_info.element.CurrentHasKeyboardFocus) and self.clip.seq()==seq and self.clip.get()==prompt,'AI 剪贴板或焦点变化')
        self.keyboard.send_keys('^v',pause=.05)
        deadline=time.monotonic()+12
        while time.monotonic()<deadline:
            self.check_copy(True)
            try:
                if plain(safe_value(edit))==plain(prompt):self.verified_edit=edit;return
            except Exception:pass
            time.sleep(.25)
        raise RuntimeError('文案提示词粘贴后未能逐字核验；不发送')
    def send(self):
        if self.platform=='豆包':self.draft_diagnostics=getattr(self,'draft_diagnostics',{});self.draft_diagnostics['send_action_started']=False
        self.check_copy(True)
        try:
            doc=self.document();buttons=[e for e in doc.descendants(control_type='Button') if e.is_visible() and e.is_enabled() and str(e.element_info.name or '').strip().casefold() in ('发送','发送消息','send','send message')]
        except Exception:buttons=[]
        if len(buttons)==1:
            self.check_copy(True)
            if self.platform=='豆包':self.verify_doubao_draft('before_send',self.expected_prompt)
            elif hasattr(self,'verified_edit'):require(plain(safe_value(self.verified_edit))==plain(self.expected_prompt),'发送前文案草稿发生变化')
            if self.platform=='豆包':self.draft_diagnostics['send_action_started']=True
            buttons[0].invoke();return
        require(self.platform=='豆包' and getattr(self,'visual_draft',False),'发送按钮未唯一识别')
        from task04_diagnostics import local_screenshot
        from auto_send import _match
        from PIL import Image
        import numpy as np, tempfile,cv2
        def locate():
            self.check_copy(True)
            with tempfile.TemporaryDirectory() as td:
                snap=local_screenshot({**self.target,'address_verified':True},Path(td))
                require(snap.get('status')=='saved_local_only','未核实文案发送按钮截图')
                rgb=np.asarray(Image.open(Path(td)/snap['filename']).convert('RGB'));gray=cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
            H,W=gray.shape;oy=int(H*.55);candidates=[]
            refs={key:np.asarray(Image.open(self.root/'send_templates'/(key+'.png')).convert('L')) for key in ('toolbar','send')}
            for scale in (.75,.85,.9,1.,1.1,1.25,1.4,1.5):
                a=_match(gray[oy:,:],refs['toolbar'],scale)
                if not a or a[0]<.95:continue
                score,(x,y,w,h)=a;y+=oy;t=max(0,y-round(18*scale));b=min(H,y+h+round(18*scale));l=x+w
                z=_match(gray[t:b,l:],refs['send'],scale)
                if not z or z[0]<.95:continue
                _,(sx,sy,sw,sh)=z;sx+=l;sy+=t
                if abs(sy+sh/2-y-h/2)>9*scale or not 550*scale<=sx-x<=1600*scale:continue
                v=rgb[sy:sy+sh,sx:sx+sw].astype('int16');rr,gg,bb=v.transpose(2,0,1)
                if ((bb>170)&(bb-rr>85)&(bb-gg>35)).mean()<.3:continue
                ox,oy2=snap['screen_origin'];candidates.append((ox+sx+sw//2,oy2+sy+sh//2))
            require(candidates and all(abs(p[0]-candidates[0][0])<=8 and abs(p[1]-candidates[0][1])<=8 for p in candidates),'文案发送蓝箭头未唯一识别')
            return candidates[0]
        p=locate();time.sleep(.3);require(p==locate(),'发送位置变化')
        self.verify_doubao_draft('before_send',self.expected_prompt)
        require(p==locate(),'文案核验后发送按钮位置变化')
        self.check_copy(True);hit=self.g.WindowFromPoint(p);require(hit and self.g.GetAncestor(hit,2)==self.h,'发送按钮被遮挡')
        self.draft_diagnostics['send_action_started']=True
        self.mouse.click(coords=p)
    def reveal_copy_latest(self):
        # Navigate only the selected, configured copy chat in the verified
        # foreground window. Two fresh matching frames guard the click.
        from task04_diagnostics import local_screenshot
        from copy_viewport import find_cue
        from reply_viewport import stable_cue
        from PIL import Image
        import tempfile,numpy as np
        require(self.platform=='豆包' and getattr(self,'fixed_chat_id',None),'未绑定固定豆包文案对话')
        def capture():
            self.check_copy(False)
            with tempfile.TemporaryDirectory() as td:
                snap=local_screenshot({**self.target,'address_verified':True},Path(td))
                if snap.get('status')!='saved_local_only':return None,None
                rgb=np.asarray(Image.open(Path(td)/snap['filename']).convert('RGB'))
            self.check_copy(False)
            cue=find_cue(rgb,self.root/'generation_templates')
            return snap, ({**cue,'state':'result_below_view'} if cue else None)
        first,a=capture()
        if not a:return {'dispatched':False,'reason':'arrow_not_detected'}
        time.sleep(.25)
        second,b=capture()
        if not b or first.get('screen_origin')!=second.get('screen_origin') or (first.get('width'),first.get('height'))!=(second.get('width'),second.get('height')) or not stable_cue(a,b):
            return {'dispatched':False,'reason':'arrow_changed'}
        origin=second['screen_origin'];pt=(origin[0]+b['scroll_point'][0],origin[1]+b['scroll_point'][1])
        self.check_copy(False)
        l,t,r,bot=self.g.GetClientRect(self.h)
        require(self.g.ClientToScreen(self.h,(l,t))==tuple(origin) and (r-l,bot-t)==(second['width'],second['height']),'下滑前浏览器窗口位置或大小已变化')
        hit=self.g.WindowFromPoint(pt)
        require(hit and self.g.GetAncestor(hit,2)==self.h,'下滑按钮被遮挡或不属于目标浏览器')
        self.mouse.click(coords=pt)
        self.check_copy(False)
        return {'dispatched':True,'method':b['scroll_method'],'score':b['scroll_score']}

    def read_bound_reply(self,pid,token,diag,timeout,progress):
        from doubao_reply_bridge import read_reply
        from fixed_dialogs import role_id
        cid=getattr(self,'fixed_chat_id',None)
        require(self.platform=='豆包' and cid and role_id(self.root,'copy')==cid,'固定文案对话绑定已变化')
        self.browser_identity()
        result=read_reply(self.root,'https://doubao.com/chat/'+cid,pid,token,diag,timeout=timeout,progress=progress)
        require(role_id(self.root,'copy')==cid,'回复核验期间固定文案对话配置发生变化')
        # Reading the task-bound reply stays background-capable. Scroll only
        # when this same copy tab is already foreground; never steal focus.
        if self.g.GetForegroundWindow()==self.h and self.selected_id()==self.copy_id:
            diag['viewport_navigation']=self.reveal_copy_latest()
        else:
            diag['viewport_navigation']={'dispatched':False,'reason':'copy_tab_not_foreground'}
        return result

    def reply_read_guard(self):
        # No input and no foreground changes: only the currently selected
        # dedicated tab in the original window and its bound conversation.
        self.check_copy(False,background=True)

    def read_document_text(self,doc):
        parts=[];v=safe_value(doc)
        if v:parts.append(v[-250000:] if getattr(self,'fixed_chat_id',None) else v[:250000])
        for n in doc.descendants(control_type='Text'):
            txt=str(n.element_info.name or '')
            if txt:parts.append(txt)
        value='\n'.join(parts)
        return value[-500000:] if getattr(self,'fixed_chat_id',None) else value[:500000]

    def response_text(self):
        try:
            self.reply_read_guard();doc=self.document(background=True)
            value=self.read_document_text(doc)
            self.reply_read_guard()
            return value
        except BrowserIdentityChanged:raise
        except Exception:
            # A background accessibility tree can be unavailable when the
            # browser is obscured. Recover at most once, only if the original
            # dedicated selected tab is independently identified.
            if self.g.GetForegroundWindow()==self.h:raise
            self.ensure_reply_foreground()
            self.check_copy(False);value=self.read_document_text(self.document())
            self.check_copy(False);return value

    def ensure_reply_foreground(self):
        # Only a bounded, exact-tab recovery for a reply-specific clipboard
        # fallback needing foreground. Never reset a page, resend, or switch tab.
        self.browser_identity()
        require(self.selected_id(background=True)==self.copy_id,'当前标签不是本次专用文案标签；不恢复前台')
        try:self.guard();self.check_copy(False);return
        except BrowserFocusLost:pass
        require(not getattr(self,'reply_focus_recovered',False),'文案回复读取已恢复过一次前台，请保持原文案标签打开')
        self.reply_focus_recovered=True
        from task04_focus import bring_browser
        require(bring_browser(self.target,{}),'无法恢复本次文案窗口前台')
        self.check_copy(False)

    def copy_current_reply(self,pid,token):
        """Fallback only to the uniquely associated response Copy control.
        Never Ctrl+A/C the whole chat; never click an unverified generic icon.
        """
        from copy_contract_v39 import reply_markers,extract_reply
        start,end=reply_markers(pid,token)
        self.reply_read_guard()
        doc=self.document(background=True)
        matches=[]
        for button in doc.descendants(control_type='Button'):
            try:
                label=str(button.element_info.name or '').strip().casefold()
                if label not in ('复制','复制回复','复制文本','copy','copy response','copy text') or not button.is_visible() or not button.is_enabled():continue
                node=button.parent()
                for _ in range(9):
                    if node is None or node.element_info.control_type=='Document':break
                    candidate=self.read_document_text(node)
                    # A response-only ancestor must contain the current markers
                    # and all four labels, not the original prompt or skeleton.
                    if start in candidate and end in candidate and '只处理以上本批商品资料' not in candidate and all(x in candidate.casefold() for x in ('short title','long title','five bullet points','product description')):
                        # Prefer an ancestor that already has a valid block;
                        # otherwise allow the copy button to repair UIA splits
                        # but only when there is nonempty assistant text.
                        try:extract_reply(candidate,pid,token,allow_json=False);matches.append(button)
                        except ValueError:
                            if re.search(r'(?im)^\s*(?:[1-5][.)、])\s*[^:\n]+:',candidate):matches.append(button)
                        break
                    node=node.parent()
            except Exception:continue
        require(len(matches)==1,'未核实当前回复的唯一复制按钮；不点击其他回复')
        require(self.idle(),'当前文案尚未核实生成完成')
        # Retry only once per identical finished reply, so a missing or
        # stale clipboard never causes repeated clicks.
        require(not getattr(self,'reply_copy_attempted',False),'本次回复复制已尝试，请保留聊天并查看报告')
        self.ensure_reply_foreground()
        self.check_copy(False)
        # Re-find the UIA button by exact runtime identity after any activation.
        button=matches[0];rid=tuple(button.element_info.element.GetRuntimeId())
        current=[b for b in self.document().descendants(control_type='Button') if tuple(b.element_info.element.GetRuntimeId())==rid]
        require(len(current)==1 and current[0].is_visible() and current[0].is_enabled(),'文案复制按钮已改变')
        marker='ZYING_REPLY_'+uuid.uuid4().hex
        seq=self.clip.set(marker);self.check_copy(False)
        require(self.clip.seq()==seq and self.clip.get()==marker,'文案复制前剪贴板变化')
        self.reply_copy_attempted=True
        current[0].invoke()
        for _ in range(35):
            self.check_copy(False)
            if self.clip.seq()!=seq:
                value=self.clip.get()
                if value and value!=marker:
                    extract_reply(value,pid,token,allow_json=False)
                    self.check_copy(False);return value
            time.sleep(.12)
        raise RuntimeError('回复复制按钮未产生本次可靠文本')

    def copy_editor_idle(self):
        # Only for pre-paste, never infer reply completion from an empty editor.
        cid=getattr(self,'fixed_chat_id',None)
        if not (cid and self.platform=='豆包' and getattr(self,'cfg',{}).get('browser')=='edge'):
            return self.idle()
        return self.idle(allow_editor=True)

    def _empty_copy_control(self):
        from task04_ads import _edge_extension
        self.check_copy(True)
        try:
            values=_edge_extension(self.root,self.h,editor_cid=self.fixed_chat_id)
        except RuntimeError:
            return False
        self.check_copy(True)
        # An extra ninth field represents an attachment or pending upload.
        ok=isinstance(values,list) and len(values)==8 and values[7] in ('voice','chat_ready')
        self.copy_idle_evidence='editor_ready' if ok else 'editor_unconfirmed'
        return ok

    def idle(self,allow_editor=False):
        self.reply_read_guard()
        if not getattr(self,'chat_id',None):return False
        try:
            doc=self.document(background=True)
            labels=[str(e.element_info.name or '').strip().casefold() for e in doc.descendants(control_type='Button') if e.is_visible() and e.is_enabled()]
            stop=any(x in s for s in labels for x in ('停止生成','停止回复','停止响应','stop generating','stop responding','stop response'))
            self.reply_read_guard()
            if stop:return False
            if any(s in ('发送','发送消息','send','send message','语音输入','语音','语音模式','voice mode','start voice mode','dictate') for s in labels):return True
        except BrowserIdentityChanged:raise
        except Exception:pass
        if self.platform!='豆包':return False
        # Existing verified mic/stop templates; only take a foreground image
        # when the same original AI tab is still selected.
        try:self.ensure_reply_foreground()
        except BrowserFocusLost:return False
        from task04_diagnostics import local_screenshot
        from generation_watch import inspect_frame
        from PIL import Image
        import tempfile,numpy as np
        with tempfile.TemporaryDirectory() as td:
            snap=local_screenshot({**self.target,'address_verified':True},Path(td))
            if snap.get('status')!='saved_local_only':return self._empty_copy_control() if allow_editor else False
            rgb=np.asarray(Image.open(Path(td)/snap['filename']).convert('RGB'))
        self.check_copy(False)
        ev=inspect_frame(rgb,0,self.root/'generation_templates')
        # The jump-to-latest arrow only means the viewport is scrolled up;
        # it does not mean the model is still generating. Keep the same
        # microphone confidence and explicit stop-icon separation.
        if ev.get('state')=='generating' or (ev.get('stop_score') or 0)>=.86:return False
        if allow_editor:return self._empty_copy_control()
        return ev.get('state') in ('idle_unconfirmed','result_below_view') and ev.get('mic_score',0)>=.90 and ev.get('mic_score',0)-ev.get('stop_score',0)>=.10
