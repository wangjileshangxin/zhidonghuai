"""Use one explicitly selected, already open SunBrowser window. No profile changes.
No direct kernel launch, no cookies, no credentials, no AI submission.
"""
import ntpath, time
from adaptive_wait import wait_responsive,wait_value,is_hung


def exe_matches(exe, cfg):
    if not isinstance(exe,str) or not exe: return False
    if cfg.get('browser')=='edge':
        from task04_browser import resolve_browser
        if ntpath.basename(exe).casefold()!='msedge.exe':return False
        return ntpath.normcase(ntpath.normpath(exe))==ntpath.normcase(ntpath.normpath(str(resolve_browser(cfg))))
    path=cfg.get('exe','')
    if path:
        return ntpath.normcase(ntpath.normpath(exe))==ntpath.normcase(ntpath.normpath(path))
    return ntpath.basename(exe).casefold()=='sunbrowser.exe'


def select_unique(windows,cfg):
    matches=[w for w in windows if w.get('class')=='Chrome_WidgetWin_1' and exe_matches(w.get('browser_exe'),cfg) and w.get('visible') and w.get('enabled') and w.get('hwnd') and w.get('pid')]
    if cfg.get('browser')=='edge':
        matches=list({w['hwnd']:w for w in matches if not w.get('auxiliary')}.values())
        if len(matches)>1:
            # Only use a unique normal Doubao window. Fixed chat IDs are still verified separately.
            candidates=[w for w in matches if w.get('doubao_title')]
            if len(candidates)==1:matches=candidates
    if len(matches)!=1 and cfg.get('browser')=='edge':
        raise RuntimeError(f'找到 {len(matches)} 个与设置路径匹配的 Microsoft Edge 窗口，请只保留一个 Edge 窗口，在里面打开修图和文案两个固定标签。')
    if len(matches)!=1:
        raise RuntimeError(f'找到 {len(matches)} 个匹配的 SunBrowser 窗口。请先在 AdsPower 打开唯一目标环境；如为 0，指定实际浏览器 EXE 路径；如有多个，请保留唯一目标窗口。未自动选择其他环境。')
    w=matches[0]
    return {'hwnd':w['hwnd'],'pid':w['pid'],'browser_exe':w['browser_exe']}


def running_windows():
    import win32gui as g, win32process as wp, psutil
    result=[]
    def visit(h,_):
        try:
            if g.GetClassName(h)!='Chrome_WidgetWin_1' or not g.IsWindowVisible(h): return True
            pid=wp.GetWindowThreadProcessId(h)[1]
            aux=False;doubao=False
            try:
                aux=bool(g.GetWindow(h,4) or g.GetWindowLong(h,-20)&0x80)
                title=g.GetWindowText(h)
                doubao='豆包' in title and 'Microsoft Edge' in title
            except Exception:pass
            result.append({'auxiliary':aux,'doubao_title':doubao,'hwnd':h,'pid':pid,'browser_exe':psutil.Process(pid).exe(),'class':g.GetClassName(h),'visible':True,'enabled':bool(g.IsWindowEnabled(h))})
        except Exception: pass
        return True
    g.EnumWindows(visit,None)
    return result


def select_running_window(cfg):
    return select_unique(running_windows(),cfg)


def choose_tab(current, wanted, tabs, fresh=False):
    """Pure navigation policy. An unreadable inventory never authorizes another tab."""
    if current==wanted:return ('navigate_current' if fresh else 'reuse_current',None)
    candidates=[i for i,name in enumerate(tabs) if (wanted=='豆包' and ('豆包' in name or 'doubao' in name.casefold())) or (wanted=='ChatGPT' and 'chatgpt' in name.casefold())]
    if len(candidates)==1:return ('select_existing',candidates[0])
    if candidates:raise RuntimeError('发现多个目标标签页，请选中其中一个；未新增或关闭标签页。')
    if fresh:raise RuntimeError('新对话只能复用已打开的目标网页；未新建标签页。')
    if not current and not tabs:raise RuntimeError('浏览器地址和标签列表暂不可读；未新增标签页。')
    if not tabs or any(not n.strip() for n in tabs):raise RuntimeError('标签列表无法完整识别，请先选中目标网页；未新增标签页。')
    return ('open_one',None)


def open_in_running_window(url,cfg,expected=None,force_new=False):
    # Legacy force_new means a fresh conversation, NOT a new browser tab.
    from task04a import URLS
    if url not in URLS.values(): raise ValueError('仅允许打开配置中的 AI 网页')
    from task04_focus import bring_browser
    from task04b import address_name,platform_for_address
    import win32gui as g
    from pywinauto import Desktop, keyboard
    from pywinauto.uia_defines import IUIA
    target=select_running_window(cfg)
    if expected is not None and target!=expected: raise RuntimeError('本次目标浏览器 已变化，停止')
    def identity():
        if select_running_window(cfg)!=target:raise RuntimeError('本次目标浏览器 已变化，停止')
    if not wait_responsive(target['hwnd'],identity,timeout=45):raise RuntimeError('目标浏览器持续无响应，未打开新标签')
    if not bring_browser(target,{}): raise RuntimeError('目标浏览器前台切换失败')
    def guard():
        if select_running_window(cfg)!=target or g.GetForegroundWindow()!=target['hwnd']:
            raise RuntimeError('目标浏览器已变化或失去焦点，停止导航')
    wanted=platform_for_address(url)
    def chrome_owned(e):
        anc=e.parent()
        for _ in range(60):
            if anc is None or anc.element_info.control_type=='Document':return False
            if anc.element_info.handle==target['hwnd']:return True
            anc=anc.parent()
        return False
    def wrapper():return Desktop(backend='uia').window(handle=target['hwnd']).wrapper_object()
    def current_platform():
        guard();values=[]
        for e in wrapper().descendants(control_type='Edit'):
            try:
                if e.is_visible() and address_name(e.element_info.name) and chrome_owned(e):values.append(platform_for_address(e.get_value()))
            except Exception:continue
        guard();return values[0] if len(values)==1 else None
    def responsive_guard():
        guard()
        if not wait_responsive(target['hwnd'],guard,timeout=30):raise RuntimeError('目标浏览器持续无响应，停止导航')
    responsive_guard();current= current_platform()
    tabs=[];names=[]
    if current!=wanted:
        try:
            for e in wrapper().descendants(control_type='TabItem'):
                if chrome_owned(e):
                    tabs.append(e);names.append(str(e.element_info.name or ''))
        except Exception:
            tabs=[];names=[]
    action,index=choose_tab(current,wanted,names,fresh=force_new)
    if action=='reuse_current':return True
    if action=='select_existing':
        responsive_guard();e=tabs[index]
        if not chrome_owned(e) or str(e.element_info.name or '')!=names[index]:raise RuntimeError('标签身份发生变化；未切换。')
        # Select the existing browser tab through its normal UIA action. Never
        # close other tabs. The title alone is not proof of the target URL.
        e.select()
        if not wait_value(lambda: True if current_platform()==wanted else None,guard,timeout=20):raise RuntimeError('目标标签页地址未确认；未新增标签页。')
        if not force_new:return True
    elif action=='open_one':
        responsive_guard();keyboard.send_keys('^t');time.sleep(.15)
    else:
        # A fresh conversation uses the SAME, address-verified platform tab.
        responsive_guard()
        if current_platform()!=wanted:raise RuntimeError('目标标签页地址变化；未导航。')
    responsive_guard();keyboard.send_keys('^l')
    def read_address_focus():
        if is_hung(target['hwnd']):return None
        try:
            focused=IUIA().iuia.GetFocusedElement()
            if not focused or focused.CurrentControlType!=50004 or not address_name(focused.CurrentName):return None
            walker=IUIA().iuia.RawViewWalker; node=focused
            for _ in range(60):
                if node is None or node.CurrentControlType==50030:break
                if node.CurrentNativeWindowHandle==target['hwnd']:return focused
                node=walker.GetParentElement(node)
        except Exception:pass
        return None
    focused=wait_value(read_address_focus,guard,timeout=20)
    if focused is None:raise RuntimeError('无法验证目标标签地址栏焦点，停止；未重复打开标签')
    responsive_guard(); current=read_address_focus()
    if current is None or not IUIA().iuia.CompareElements(focused,current):raise RuntimeError('地址栏焦点变化，未输入网址')
    keyboard.send_keys(url,with_spaces=True,pause=.01)
    responsive_guard(); current=IUIA().iuia.GetFocusedElement()
    if not current or not IUIA().iuia.CompareElements(focused,current): raise RuntimeError('地址栏焦点变化，未执行跳转')
    keyboard.send_keys('{ENTER}'); return True

def _edge_dialog_id(hwnd):
    """Read only the native omnibox or the unique top-level document URL."""
    from pywinauto import Desktop
    from fixed_dialogs import chat_id
    from copy_browser_address import is_address_control, unique_address, wrapper_values
    top=Desktop(backend='uia').window(handle=hwnd).wrapper_object()
    def owned(control):
        parent=control.parent()
        for _ in range(60):
            if parent is None or parent.element_info.control_type=='Document':return False
            if parent.element_info.handle==hwnd:return True
            parent=parent.parent()
        return False
    values=[]
    for edit in top.descendants(control_type='Edit'):
        info=edit.element_info
        aid=str(getattr(info,'automation_id','') or '')
        if not (is_address_control(info.name,aid,getattr(info,'class_name','')) or aid.casefold()=='addresseditbox'):continue
        if edit.is_visible() and owned(edit):values.extend(wrapper_values(edit))
    value=unique_address(values)
    if not value:
        docs=[d for d in top.descendants(control_type='Document') if d.is_visible() and owned(d)]
        if len(docs)==1:
            # Never read the document body as an address.
            for get in (lambda:docs[0].iface_value.CurrentValue,lambda:docs[0].legacy_properties().get('Value')):
                try:values.append(get())
                except Exception:pass
            value=unique_address(values)
    return chat_id(value)

def _edge_extension(root,hwnd,role=None,*,return_tab=False,editor_cid=None,action='inspect',prompt=''):
    import json,secrets,win32gui as g
    from http.server import HTTPServer
    from amazon_dom_bridge import handler,PORT,ID_RE
    from task04_browser import check_edge_pair,extension_pin
    from fixed_dialogs import chat_id
    check_edge_pair(root)
    client=json.loads(extension_pin(root).read_text(encoding='utf-8'))['client_id']
    from fixed_dialogs import load
    ids=load(root) if role else None
    if role and (not ids or role not in ids):raise ValueError('请配置固定修图和文案对话')
    job=secrets.token_hex(16)
    class Probe:
        result=None;failed=False
        problem='未收到已配对 Edge 扩展响应，请重新加载扩展并刷新两个对话'
        def route(self,path,b):
            if not isinstance(b,dict) or b.get('client_id')!=client:
                self.problem='收到其他浏览器的扩展响应，请核对 Edge 配对'
                return 409,{}
            if path=='/job':
                if b.get('window_protocol')!=1 or (role and b.get('tabs_protocol')!=1):
                    self.problem='Edge 扩展未更新，请重新加载扩展并刷新两个对话'
                    return 200,{}
                if editor_cid:
                    if b.get('editor_protocol')!=1 or (action!='inspect' and b.get('focus_protocol')!=1):
                        self.problem='请在 edge://extensions 重新加载扩展，并刷新两个豆包标签'
                        self.failed=True
                        return 200,{}
                    if action=='write' and getattr(self,'issued',False):return 200,{}
                    self.issued=True
                    return 200,dict(job_id=job,kind='edge_editor',action=action,prompt=prompt,url='https://doubao.com/chat/'+editor_cid)
                if role:return 200,dict(job_id=job,kind='edge_tabs',dialogs=ids,role=role)
                return 200,dict(job_id=job,kind='edge_window')
            if path!='/result' or b.get('job_id')!=job:return 409,{}
            self.tab_id=b.get('tab_id')
            self.result=chat_id(b.get('url')) if b.get('status')=='ok' else None
            self.problem='扩展未读到当前窗口的正式豆包对话，请检查选中的标签和网址'
            if editor_cid:
                self.result=b.get('geometry') if self.result==editor_cid and type(self.tab_id) is int else None
                self.failed=not self.result
                self.problem={'write_uncertain':'提示词写入未核实，保留当前草稿，未重试','blocked':'对话状态改变或正在生成，未继续','not_focused':'未核实网页编辑焦点，未继续','draft':'输入框存在草稿，已保留','waiting_editor':'网页未找到可编辑输入框','ambiguous_editor':'检测到多个输入框','covered':'输入框被遮挡或页面缩放异常','changed':'前台标签或网址发生变化'}.get(b.get('status'),'扩展无法读取输入框，请检查网页权限并刷新')
            if role:
                if self.result!=ids[role] or b.get('pair_verified') is not True:
                    self.result=None
                    self.problem={'missing_image':'本窗口缺少固定修图标签，请核对修图网址',
                        'missing_copy':'本窗口缺少固定文案标签，请核对文案网址',
                        'duplicate_image':'固定修图对话重复打开，请只保留一个',
                        'duplicate_copy':'固定文案对话重复打开，请只保留一个',
                        'focus':'请让目标 Edge 窗口保持前台',
                        'changed':'切换期间标签或网址变化，未继续'}.get(b.get('status'),'未核实同一窗口内的两个固定标签，请刷新页面后再试')
                    self.failed=True
            return 200,dict(accepted=bool(self.result))
    p=Probe()
    with HTTPServer(('127.0.0.1',PORT),handler(p,PORT)) as server:
        server.timeout=.25;end=time.monotonic()+9
        while not p.result and not p.failed and time.monotonic()<end:
            if g.GetForegroundWindow()!=hwnd:raise RuntimeError('核对扩展时前台窗口已改变')
            server.handle_request()
    if g.GetForegroundWindow()!=hwnd:raise RuntimeError('扩展返回时前台窗口已改变')
    if not p.result:raise RuntimeError(p.problem)
    if return_tab:
        if type(p.tab_id) is not int or p.tab_id<0:raise RuntimeError('扩展无法核实当前标签编号，请重新加载扩展')
        return ('edge',p.tab_id)
    return p.result

def edge_current(root,hwnd):
    try:cid=_edge_dialog_id(hwnd)
    except ValueError:raise
    except Exception:cid=None
    if not cid:cid=_edge_extension(root,hwnd)
    return 'https://doubao.com/chat/'+cid


def role_selector(root,cfg,role,diagnostics=None):
    if role not in ('image','copy'):raise ValueError('未知窗口用途')
    if cfg['browser']!='edge':return select_running_window
    target=select_running_window(cfg)
    if diagnostics is not None:diagnostics.append(dict(hwnd=target['hwnd'],mode='single_window',role=role))
    def bound(current):
        if current!=cfg or select_running_window(current)!=target:
            raise RuntimeError('Edge 窗口或进程已变化，请重新核对。')
        return dict(target)
    return bound

def check_edge_tabs(root):
    from task04_browser import load_browser
    from fixed_dialogs import load,select_existing
    from copy_native_v39 import Browser
    if load_browser(root)['browser']!='edge':raise ValueError('请先选择 Edge')
    ids=load(root)
    if not ids:raise ValueError('请先设置两个固定豆包对话')
    browser=Browser(root,'豆包')
    for role in ('copy','image'):
        select_existing(browser,role,ids[role])
    from auto_draft import AutoAdapter
    a=AutoAdapter(root,expected=browser.target)
    a.fixed_chat_id=ids['image']
    a.require_fixed_idle()
    return '已核实同一 Edge 窗口的文案、修图两个标签及修图空闲输入框。未发送或提交。'

if __name__=='__main__':
    from pathlib import Path
    try:print(check_edge_tabs(Path(__file__).resolve().parent))
    except Exception as exc:
        print('Edge 检测停止，'+str(exc)[:400])
        raise SystemExit(1)
