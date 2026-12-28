"""Task 02A: read-only product list probe and open category filter.
No category selection, product edit, save, upload or AI submission.
Copy beside task01/core.py and run task02.bat.
"""
import json, os, sys, time, traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data'
REPORT = DATA / 'task02_category.json'


def attr(info, key):
    try:
        return str(getattr(info, key, '') or '')
    except Exception:
        return ''


def filter_candidate(node):
    return (node.get('automation_id') == 'PKind'
            and node.get('type') == 'ZYing.UI.ELocalSearch'
            and node.get('visible') is True
            and node.get('enabled') is True)


def select_unique_filter(nodes):
    candidates = {n['hwnd']: n for n in nodes if filter_candidate(n)}
    if len(candidates) != 1:
        raise RuntimeError(f'可用分类筛选控件数量为 {len(candidates)}，为避免误操作已停止。')
    return next(iter(candidates.values()))


def main_candidate(node):
    return (node.get('title') == '分销系统'
            and node.get('automation_id') == 'MainForm'
            and node.get('type') == 'ZYing.MainForm'
            and node.get('exe_match') is True)


def redact_name(info):
    typ = attr(info, 'control_type').lower()
    cls = attr(info, 'class_name').lower()
    if any(s in typ+' '+cls for s in ('password','edit','etext','esearch','textbox','richtext','combobox')):
        return ''
    return attr(info,'name')[:200]


def run():
    if os.name != 'nt':
        raise RuntimeError('请在 Windows 中运行。')
    import ctypes
    import psutil
    import win32gui
    import win32process
    from pywinauto import Desktop
    from core import read_config, norm, write_json
    cfg = read_config()
    exe = cfg.get('exe','').strip()
    if not exe:
        raise RuntimeError('请先在任务01中保存真实的智赢 EXE 路径。')
    DATA.mkdir(parents=True, exist_ok=True)
    # Clear stale diagnostic results before a new run.
    for p in (REPORT, DATA/'task02_category.png'):
        if p.exists(): p.unlink()
    desk = Desktop(backend='win32')
    u32 = ctypes.windll.user32
    # Set up pointer-sized return type on 64-bit Windows.
    u32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    u32.GetAncestor.restype = ctypes.c_void_p
    def top(h): return int(u32.GetAncestor(h, 2) or 0)
    def wrapper(h): return desk.window(handle=h).wrapper_object()
    def top_windows():
        result=[]
        def cb(h, _):
            if win32gui.IsWindowVisible(h): result.append(h)
            return True
        win32gui.EnumWindows(cb,None)
        return result
    def get_pid(h): return win32process.GetWindowThreadProcessId(h)[1]
    def node(h):
        w=wrapper(h); i=w.element_info; r=w.rectangle()
        return {'hwnd':int(h),'parent':int(win32gui.GetParent(h) or 0),
            'automation_id':attr(i,'automation_id'),'type':attr(i,'control_type'),
            'class':attr(i,'class_name'),'control_id':attr(i,'control_id'),
            'name':redact_name(i),'visible':bool(win32gui.IsWindowVisible(h)),
            'enabled':bool(win32gui.IsWindowEnabled(h)),
            'rect':[r.left,r.top,r.right,r.bottom]}
    def child_handles(h):
        found=[]
        def cb(ch,_): found.append(ch); return True
        try: win32gui.EnumChildWindows(h,cb,None)
        except Exception: pass
        return list(dict.fromkeys(found))
    def snapshot(pid):
        out=[]; errors=[]
        for h in top_windows():
            try:
                if get_pid(h)!=pid: continue
                item={'title':win32gui.GetWindowText(h),'hwnd':h,'nodes':[]}
                for ch in [h]+child_handles(h):
                    try:
                        if win32gui.IsWindowVisible(ch): item['nodes'].append(node(ch))
                    except Exception as e: errors.append({'hwnd':ch,'error':str(e)[:160]})
                out.append(item)
            except Exception as e: errors.append({'hwnd':h,'error':str(e)[:160]})
        return {'windows':out,'errors':errors}
    report={'stage':'02A','status':'started','before':None,'after':None}
    try:
        matches=[]
        for h in top_windows():
            if win32gui.GetWindowText(h) != '分销系统': continue
            try:
                pid=get_pid(h); n=node(h)
                n.update(title='分销系统',exe_match=norm(psutil.Process(pid).exe())==norm(exe))
                if main_candidate(n): matches.append((h,pid))
            except Exception: continue
        if len(matches)!=1:
            raise RuntimeError(f'已登录主窗口匹配数量为 {len(matches)}。请确保智赢已登录且任务01 EXE 路径为真实进程路径。')
        hwnd,pid=matches[0]; report['root']=hwnd
        win=wrapper(hwnd)
        if win32gui.IsIconic(hwnd): win.restore()
        win.set_focus(); time.sleep(.6)
        if top(win32gui.GetForegroundWindow())!=hwnd:
            raise RuntimeError('无法激活智赢主窗口，已停止，未点击任何控件。')
        before=snapshot(pid); report['before']=before
        root_nodes=next((w['nodes'] for w in before['windows'] if w['hwnd']==hwnd),[])
        ids={n['automation_id'] for n in root_nodes}
        if not {'Products','grid','PKind'}.issubset(ids):
            raise RuntimeError('当前可见界面未发现完整的我的产品列表，请打开我的产品页面再运行。')
        filt=select_unique_filter(root_nodes); report['filter']=filt
        # Re-read target and foreground immediately before clicking.
        target=filt['hwnd']; n=node(target)
        if not filter_candidate(n) or top(target)!=hwnd:
            raise RuntimeError('筛选控件状态已变化。')
        l,t,r,b=n['rect']; x=(l+r)//2; y=(t+b)//2
        if r<=l or b<=t: raise RuntimeError('筛选控件不可点击。')
        hit=win32gui.WindowFromPoint((x,y))
        if top(win32gui.GetForegroundWindow())!=hwnd or not (hit==target or win32gui.IsChild(target,hit)):
            raise RuntimeError('分类筛选控件被遮挡或前台窗口变化，已停止。')
        print('已定位 PKind 分类筛选控件，正在打开菜单（不选择分类）。',flush=True)
        wrapper(target).click_input()
        report['status']='filter_click_sent'; time.sleep(1.2)
        # Capture foreground state before the operator switches windows.
        after=snapshot(pid); report['after']=after
        report['new_handles'] = sorted({n['hwnd'] for w in after['windows'] for n in w['nodes']} - {n['hwnd'] for w in before['windows'] for n in w['nodes']})
        report['visible_develop_candidates']=[n for w in after['windows'] for n in w['nodes'] if '开发' in n.get('name','')]
        report['status']='menu_probe_complete_not_verified'
        try:
            from PIL import ImageGrab
            rects=[win32gui.GetWindowRect(w['hwnd']) for w in after['windows']]
            if rects:
                bounds=(min(r[0] for r in rects),min(r[1] for r in rects),max(r[2] for r in rects),max(r[3] for r in rects))
                ImageGrab.grab(bbox=bounds,all_screens=True).save(DATA/'task02_category.png')
                report['screenshot']='task02_category.png'
        except Exception as e:
            report['screenshot_note']='未自动截图（Pillow 可选或截图失败）：'+str(e)[:160]
        print('已执行菜单探测，是否展开请以实际界面为准。没有选择分类或修改商品。',flush=True)
    except Exception as e:
        report['status']='stopped'; report['error']=str(e)
        raise
    finally:
        write_json(REPORT,report)
        print('诊断报告：'+str(REPORT),flush=True)
        print('请检查报告及截图中的敏感信息再发送。',flush=True)

if __name__=='__main__':
    try: run()
    except Exception as e:
        print('停止：'+str(e),flush=True)
        sys.exit(1)
