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
    if len(matches)!=1 and cfg.get('browser')=='edge':
        raise RuntimeError(f'找到 {len(matches)} 个与设置路径匹配的 Microsoft Edge 窗口，请只保留一个目标窗口，两个豆包对话放在同一窗口中。')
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
            result.append({'hwnd':h,'pid':pid,'browser_exe':psutil.Process(pid).exe(),'class':g.GetClassName(h),'visible':True,'enabled':bool(g.IsWindowEnabled(h))})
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
