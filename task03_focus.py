"""Bounded foreground activation with verified target, no coordinate fallback."""
import time

def activate(hwnd, g, restore, focus, report, delay=time.sleep):
    attempts=report.setdefault('attempts',[])
    def active():
        h=g.GetForegroundWindow()
        return {'hwnd':h,'title':g.GetWindowText(h) if h else ''}
    report['target']={'hwnd':hwnd,'title':g.GetWindowText(hwnd)}
    report['before']=active()
    def check():
        report['after']=active()
        return report['after']['hwnd']==hwnd and g.IsWindow(hwnd) and g.IsWindowVisible(hwnd) and not g.IsIconic(hwnd)
    if not g.IsWindow(hwnd) or not g.IsWindowEnabled(hwnd): raise RuntimeError('目标窗口不存在或被禁用')
    if g.IsIconic(hwnd):
        restore(hwnd); delay(.3)
    if check(): return
    for name,fn in [('SetForegroundWindow',g.SetForegroundWindow),('pywinauto.set_focus',focus)]:
        if not g.IsWindow(hwnd) or not g.IsWindowEnabled(hwnd): raise RuntimeError('目标窗口已变化')
        entry={'method':name}; attempts.append(entry)
        try: fn(hwnd)
        except Exception as e: entry['error']=str(e)
        for _ in range(8):
            delay(.15)
            if check(): return
    raise RuntimeError('无法激活智赢目标窗口；已记录当前前台标题和尝试方式，请检查窗口或权限')
