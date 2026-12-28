"""Identify and dismiss ONLY ZYing's native successful image-copy message."""
import re, time


def success_count(title, texts):
    if title.strip() != '信息':
        return None
    matches = []
    for text in texts:
        m = re.fullmatch(r'成功复制([1-9][0-9]{0,2})张图片到剪贴板[!！。]?', re.sub(r'\s+', '', text))
        if m and int(m.group(1)) <= 200:
            matches.append(int(m.group(1)))
    nonempty = [t for t in texts if t.strip()]
    return matches[0] if len(matches) == 1 and len(nonempty) == 1 else None


def select_dialog(records, expected=None):
    # Never dismiss a generic confirmation, warning, or another process's dialog.
    if not records:
        return None
    if len(records) != 1:
        raise RuntimeError('智赢存在多个弹窗，停止，未点击')
    d = records[0]
    count = success_count(d['title'], d['texts'])
    buttons = d['buttons']
    if d['class'] != '#32770' or count is None or not (len(buttons) == 1 or (not buttons and d.get('idok_fallback') is True)):
        raise RuntimeError('存在未识别的智赢弹窗，停止，未点击')
    if expected is not None and count != expected:
        raise RuntimeError('复制提示数量与预期不符，未点击')
    return d['hwnd'], buttons[0] if buttons else None, count


def button_policy(children, owned, root_disabled):
    """Accept a single known acknowledgement button on an owned blocking modal.

    ZYing's actual native success dialog uses control ID 2 with caption 确定.
    ID 2 alone is NOT an acknowledgement; require the affirmative caption.
    The caller independently verifies the exact dialog title and copy-success text.
    """
    all_buttons = [c for c in children if c['cls'].casefold() == 'button']
    if not (owned and root_disabled):
        return [], False
    if len(all_buttons) == 1:
        c = all_buttons[0]
        label = c['text'].replace('&','').strip().casefold()
        cid = c['control_id']
        if c['visible'] and c['enabled'] and (
                (cid == 1 and label in ('','确定','ok')) or
                (cid == 2 and label in ('确定','ok'))):
            return [c['hwnd']], False
    # A detected non-OK, hidden or disabled button blocks the fallback, too.
    return [], bool(not all_buttons and owned and root_disabled)


def close_copy_dialog(expected=None, report=None):
    import ctypes
    try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception: pass
    import win32gui as g, win32process as wp, win32con, psutil
    from pywinauto import Desktop, mouse
    from core import read_config, norm
    from task03_focus import activate
    report = report if report is not None else {}
    exe = read_config()['exe']
    if not exe: raise RuntimeError('任务01未配置真实智赢EXE')
    def pid(h): return wp.GetWindowThreadProcessId(h)[1] if h else 0
    def tops():
        hs=[]; g.EnumWindows(lambda h,_: hs.append(h) or True,None)
        return [h for h in hs if g.IsWindowVisible(h)]
    roots=[]
    for h in tops():
        if g.GetWindowText(h)!='分销系统': continue
        try:
            if norm(psutil.Process(pid(h)).exe())==norm(exe): roots.append(h)
        except Exception: pass
    if len(roots)!=1: raise RuntimeError('无法唯一识别智赢主窗口')
    root=roots[0]; proc=pid(root)
    report['root']={'hwnd':root,'title':g.GetWindowText(root),'minimized':bool(g.IsIconic(root)),'enabled':bool(g.IsWindowEnabled(root))}
    def bring(h, key):
        if pid(h)!=proc: raise RuntimeError('目标进程已变化')
        report[key]={}
        activate(h,g,lambda x:g.ShowWindow(x,win32con.SW_RESTORE),
                 lambda x:Desktop(backend='win32').window(handle=x).wrapper_object().set_focus(),report[key])
    # Restore the parent if minimized, even if a known modal disables it.
    if g.IsIconic(root):
        g.ShowWindow(root,win32con.SW_RESTORE); time.sleep(.35)

    def owner_is_root(h):
        seen=set()
        while h and h not in seen:
            seen.add(h)
            if h==root: return True
            h=g.GetWindow(h,win32con.GW_OWNER)
        return False
    def inspect():
        records=[]
        for h in tops():
            if h==root or pid(h)!=proc: continue
            cls=g.GetClassName(h); title=g.GetWindowText(h)
            # Nonmodal tooltip/menu shadows have no title; don't treat them as dialogs.
            if cls!='#32770' and title not in ('信息','提示','警告','错误','确认'): continue
            hs=[]; g.EnumChildWindows(h,lambda c,_:hs.append(c) or True,None)
            texts=[g.GetWindowText(c) for c in hs if g.GetClassName(c)=='Static']
            # Inspect both IDs, but do not infer the button action from ID 2 alone.
            def direct_button(cid):
                try: return g.GetDlgItem(h, cid)
                except Exception: return 0
            direct, direct2 = direct_button(1), direct_button(2)
            children = []
            for c in dict.fromkeys(hs + [x for x in (direct, direct2) if x]):
                if not g.IsWindow(c) or not g.IsChild(h,c): continue
                try: cid = g.GetDlgCtrlID(c)
                except Exception: cid = None
                children.append(dict(hwnd=c, cls=g.GetClassName(c), text=g.GetWindowText(c),
                    control_id=cid, visible=bool(g.IsWindowVisible(c)), enabled=bool(g.IsWindowEnabled(c))))
            buttons, fallback = button_policy(children, owner_is_root(h), not g.IsWindowEnabled(root))
            records.append(dict(hwnd=h,title=title,**{'class':cls},texts=texts,buttons=buttons,
                                children=children, direct_idok=direct, direct_id2=direct2, idok_fallback=fallback,
                                owner_is_root=owner_is_root(h), root_disabled=not g.IsWindowEnabled(root)))
        return records
    records=inspect(); report['dialogs']=records
    selection=select_dialog(records,expected)
    if selection is None:
        if not g.IsWindowEnabled(root): raise RuntimeError('智赢主窗口被未知弹窗禁用，未点击')
        bring(root,'root_focus')
        return 'no_dialog'
    h,b,count=selection; report['copy_message_count']=count
    def gone(): return not g.IsWindow(h) or not g.IsWindowVisible(h)
    def wait_closed(seconds):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if gone(): return True
            time.sleep(.1)
        return gone()
    button_id = g.GetDlgCtrlID(b) if b is not None else None
    report['selected_button_id'] = button_id
    def assert_same():
        if select_dialog(inspect(),expected)!=selection or (b is not None and (
                not g.IsChild(h,b) or pid(b)!=proc or g.GetDlgCtrlID(b)!=button_id)):
            raise RuntimeError('弹窗已变化，未点击')
    # A disabled parent cannot receive focus. Target the verified modal instead.
    # A foreground restriction should not prevent addressing its known native button.
    try: bring(h,'dialog_focus')
    except RuntimeError as e:
        if b is None: raise
        report['dialog_focus_error']=str(e)
    assert_same()
    report['attempts']=[]
    if b is not None:
        g.PostMessage(b,win32con.BM_CLICK,0,0)
        report['attempts'].append(f'BM_CLICK_id_{button_id}')
        closed=wait_closed(2)
        if not closed:
            assert_same()
            # Notify the verified dialog of its actual button ID (BN_CLICKED = 0).
            g.PostMessage(h,win32con.WM_COMMAND,button_id,b)
            report['attempts'].append(f'WM_COMMAND_id_{button_id}')
            closed=wait_closed(2)
        if not closed:
            assert_same()
            Desktop(backend='win32').window(handle=h).wrapper_object().set_focus()
            time.sleep(.2)
            assert_same()
            if g.GetForegroundWindow()!=h: raise RuntimeError('无法安全激活复制提示框')
            l,t,r,bt=g.GetWindowRect(b); point=((l+r)//2,(t+bt)//2)
            if g.WindowFromPoint(point)!=b: raise RuntimeError('确定按钮被遮挡，未点击')
            report['attempts'].append('verified_button_click')
            mouse.click(coords=point)
            closed=wait_closed(4)
    else:
        # Missing button: only an exact, owned, blocking native copy-success modal is eligible.
        # Do not send Enter or click arbitrary screen coordinates.
        g.PostMessage(h,win32con.WM_COMMAND,1,0)
        report['attempts'].append('WM_COMMAND_IDOK_no_button')
        closed=wait_closed(4)
    if not closed: raise RuntimeError('复制成功提示框未关闭；已记录子控件和尝试方式')
    if inspect() or not g.IsWindowEnabled(root): raise RuntimeError('关闭后仍存在其他智赢弹窗，停止')
    bring(root,'root_focus')
    return 'closed'
