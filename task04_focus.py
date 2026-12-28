"""Browser foreground activation; no clicks, submissions or coordinate calibration."""
import time


def choose_page(pages, primary):
    eligible = [p for p in pages if p.get('platform') == primary
                and p.get('address_verified') is True
                and type(p.get('hwnd')) is int and p['hwnd'] > 0
                and type(p.get('pid')) is int and p['pid'] > 0]
    # Prefer a verified foreground window, otherwise the first enumerated one.
    return next((p for p in eligible if p.get('foreground')), eligible[0] if eligible else None)


def activate_browser(page, report, g, get_pid, restore, focus, delay=time.sleep):
    h, pid = page['hwnd'], page['pid']
    report.update(target_hwnd=h, target_pid=pid, attempts=[])
    def valid():
        return (g.IsWindow(h) and g.IsWindowVisible(h) and g.IsWindowEnabled(h)
                and get_pid(h) == pid and g.GetClassName(h) in ('Chrome_WidgetWin_1','MozillaWindowClass'))
    def check():
        report['foreground_after'] = g.GetForegroundWindow()
        return valid() and not g.IsIconic(h) and report['foreground_after'] == h
    report['foreground_before'] = g.GetForegroundWindow()
    if not valid(): raise RuntimeError('浏览器目标已变化或不可操作')
    if g.IsIconic(h):
        report['attempts'].append({'method':'SW_RESTORE'})
        restore(h); delay(.3)
    if check(): return True
    for name, fn in [('SetForegroundWindow',g.SetForegroundWindow),('pywinauto.set_focus',focus)]:
        if not valid(): raise RuntimeError('浏览器目标已变化，停止')
        entry={'method':name}; report['attempts'].append(entry)
        try: fn(h)
        except Exception as e: entry['error']=str(e)
        for _ in range(8):
            delay(.15)
            if check(): return True
    return False


def bring_browser(page, report):
    import win32gui as g, win32process as wp, win32con
    from pywinauto import Desktop
    return activate_browser(page,report,g,lambda h:wp.GetWindowThreadProcessId(h)[1],
                            lambda h:g.ShowWindow(h,win32con.SW_RESTORE),
                            lambda h:Desktop(backend='win32').window(handle=h).wrapper_object().set_focus())
