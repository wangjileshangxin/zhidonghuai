"""Task 02B: select a verified category filter, never edit or save products."""
import json, os, sys, time, traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data'
REPORT = DATA / 'task02b_result.json'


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


import re
import unicodedata

def normalized(s):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC',str(s)))

def category_names(parent, child):
    parent,child=(str(x).strip() for x in (parent,child))
    if any(not x or len(x)>100 or '\n' in x or '\r' in x for x in (parent,child)):
        raise ValueError('请输入完整的左侧名称和右侧类目名称（各不超过100字符）')
    return parent,child

def label_points(rows,label,rect,*,parent=False):
    label=normalized(label)
    suffix=r'(?:\+)?(?:\(\d[\d,]*\))?' if parent else r'(?:\(\d[\d,]*\))?'

    matches=[]
    for row in rows:
        text=normalized(row['text'])
        if not re.fullmatch(re.escape(label)+suffix,text): continue
        if float(row['score'])<.90: continue
        box=row['box']; xs=[p[0] for p in box]; ys=[p[1] for p in box]
        w=rect[2]-rect[0]; h=rect[3]-rect[1]
        if not (0<=min(xs)<max(xs)<=w and 0<=min(ys)<max(ys)<=h): continue
        matches.append((rect[0]+int((min(xs)+max(xs))/2),rect[1]+int((min(ys)+max(ys))/2)))
    return matches

def locate(rows,label,rect,*,parent=True):
    matches=label_points(rows,label,rect,parent=parent)
    if len(matches)!=1: raise RuntimeError(f'未唯一高置信识别分类 {label}（匹配 {len(matches)} 项），未猜测位置')
    return matches[0]

def filter_verified(rows,parent='跟铺',child='开发'):
    path=normalized(parent)+'/'+normalized(child)
    return any(float(row['score'])>=.90 and re.fullmatch(re.escape(path)+r'(?:\(\d[\d,]*\))?',normalized(row['text'])) for row in rows)

def seek_label(read,scroll,label,*,parent=False,limit=90):
    """Search the actual two-column menu from current position, then up and down.
    No coordinate guessing; each scroll is confined to the requested column.
    """
    def scan():
        rect,img,rows=read()
        matches=label_points(rows,label,rect,parent=parent)
        if len(matches)>1:raise RuntimeError('发现多个同名类目：'+label)
        # Compare visible labels rather than hover color.
        sig=tuple((normalized(r['text']),round(min(p[1] for p in r['box'])/5))
                  for r in rows if len(r.get('box',[]))==4 and float(r.get('score',0))>=.75)
        return (rect,img,matches[0]) if matches else None,sig
    result,last=scan()
    if result:return result
    for direction in (1,-1):
        same=0
        for _ in range(limit):
            scroll(direction)
            result,sig=scan()
            if result:return result
            same=same+1 if sig==last else 0
            last=sig
            if same>=2:break
        else:raise RuntimeError('类目滚动搜索达到上限：'+label)
    raise RuntimeError('未找到完整匹配的类目：'+label+'，请检查名称；未猜测点击')


def parse_count(s):
    m=re.fullmatch(r'共找到\s*([0-9,]+)\s*个产品',str(s).strip())
    if not m: raise RuntimeError('产品数量标签格式不符：'+str(s))
    return int(m.group(1).replace(',',''))

def find_popup(snap,filt):
    candidates=[]
    fl,ft,fr,fb=filt['rect']
    for w in snap['windows']:
        nodes=w['nodes']
        roots=[n for n in nodes if n['hwnd']==w['hwnd'] and n['type']=='ZYing.UI.EWinDrop' and not w['title'] and n['visible']]
        if len(roots)!=1: continue
        p=roots[0]; l,t,r,b=p['rect']
        if abs(l-fl)>12 or min(abs(t-fb),abs(b-ft))>12: continue
        links=[n for n in nodes if n['type']=='ZYing.UI.ELinkageList' and n['parent']==p['hwnd'] and n['visible']]
        if len(links)!=1: continue
        lists=sorted([n for n in nodes if n['type']=='ZYing.UI.EList' and n['parent']==links[0]['hwnd'] and n['visible'] and n['enabled']],key=lambda n:n['rect'][0])
        if len(lists)!=2: continue
        a,c=lists
        if a['rect'][2]>c['rect'][0]+2 or abs(a['rect'][1]-c['rect'][1])>5: continue
        candidates.append((p['hwnd'],a['hwnd'],c['hwnd']))
    if len(candidates)>1: raise RuntimeError('存在多个候选分类菜单')
    return candidates[0] if candidates else None

def run(parent='跟铺',child='开发'):
    parent,child=category_names(parent,child)
    if os.name != 'nt':
        raise RuntimeError('请在 Windows 中运行。')
    import ctypes
    try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception: pass
    import psutil
    import win32gui
    import win32process
    from pywinauto import Desktop
    from core import read_config, norm, write_json
    from PIL import ImageGrab, ImageChops
    from rapidocr_onnxruntime import RapidOCR
    import numpy as np
    engine=RapidOCR()
    cfg = read_config()
    exe = cfg.get('exe','').strip()
    if not exe:
        raise RuntimeError('请先在任务01中保存真实的智赢 EXE 路径。')
    DATA.mkdir(parents=True, exist_ok=True)
    # Clear stale diagnostic results before a new run.
    for p in (REPORT, DATA/'task02b_menu_left.png', DATA/'task02b_menu_right.png', DATA/'task02b_filter.png', DATA/'task02b_menu_initial.png'):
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
    report={'stage':'02B','status':'started','parent_category':parent,'child_category':child,'steps':[]}
    def capture(h, filename):
        r=tuple(win32gui.GetWindowRect(h))
        if r[2]<=r[0] or r[3]<=r[1]: raise RuntimeError('截图区域无效')
        image=ImageGrab.grab(bbox=r,all_screens=True).convert('RGB')
        if image.size!=(r[2]-r[0],r[3]-r[1]): raise RuntimeError('截图尺寸与控件位置不一致')
        image.save(DATA/filename)
        return r,image
    def recognize(image):
        # Enlarge small UI characters; engine takes BGR numpy input.
        arr=np.asarray(image.resize((image.width*2,image.height*2)))[:,:,::-1].copy()
        result,_=engine(arr)
        return [{'text':str(t),'score':float(s),'box':[[float(x)/2,float(y)/2] for x,y in b]} for b,t,s in (result or [])]
    def popup_lists(pid, filt):
        snap=snapshot(pid)
        return find_popup(snap, filt)
    def check_foreground(root,popup=0):
        fg=top(win32gui.GetForegroundWindow())
        if fg not in (root,popup): raise RuntimeError('前台窗口变化，停止点击')
    def checked_click(h, pt, root, popup=0, captured=None):
        from pywinauto import mouse
        check_foreground(root,popup)
        if not win32gui.IsWindow(h) or not win32gui.IsWindowVisible(h) or not win32gui.IsWindowEnabled(h): raise RuntimeError('目标控件不可操作')
        r=tuple(win32gui.GetWindowRect(h)); x,y=pt
        if not (r[0]<=x<r[2] and r[1]<=y<r[3]): raise RuntimeError('目标点在控件外')
        if captured:
            oldrect,oldimage=captured
            now=ImageGrab.grab(bbox=r,all_screens=True).convert('RGB')
            if r!=oldrect or now.size!=oldimage.size or ImageChops.difference(now,oldimage).getbbox(): raise RuntimeError('识别后菜单画面已变化，停止点击')
        hit=win32gui.WindowFromPoint(pt)
        if hit!=h and not win32gui.IsChild(h,hit): raise RuntimeError('目标被遮挡，停止点击')
        mouse.click(coords=pt)
    def read_list(h,filename,label):
        rect,img=capture(h,filename); rows=recognize(img)
        report[label+'_ocr']=rows
        return rect,img,rows
    try:
        matches=[]
        for h in top_windows():
            if win32gui.GetWindowText(h)!='分销系统': continue
            try:
                pid=get_pid(h); n=node(h)
                n.update(title='分销系统',exe_match=norm(psutil.Process(pid).exe())==norm(exe))
                if main_candidate(n): matches.append((h,pid))
            except Exception: continue
        if len(matches)!=1: raise RuntimeError('未唯一识别已登录智赢主窗口，请检查任务01的 EXE 路径')
        root,pid=matches[0]; report['root']=root
        win=wrapper(root)
        if win32gui.IsIconic(root): win.restore()
        win.set_focus(); time.sleep(.6)
        check_foreground(root)
        snap=snapshot(pid)
        nodes=next(w['nodes'] for w in snap['windows'] if w['hwnd']==root)
        if not {'Products','grid','PKind','lblTotal'}.issubset({n['automation_id'] for n in nodes}): raise RuntimeError('当前不是我的产品列表')
        filt=select_unique_filter(nodes); fh=filt['hwnd']; report['filter']=filt
        report['total_before']=next(n['name'] for n in nodes if n['automation_id']=='lblTotal')
        l,t,r,b=filt['rect']
        report['steps'].append('已定位分类筛选控件')
        # If the desired filter is already selected, do not open or change it.
        rect,img=capture(fh,'task02b_filter.png'); rows=recognize(img); report['filter_before_ocr']=rows
        if not filter_verified(rows,parent,child):
            existing=popup_lists(pid,filt)
            if existing is None:
                checked_click(fh,((l+r)//2,(t+b)//2),root)
                time.sleep(.7)
            pop=popup_lists(pid,filt)
            if pop is None: raise RuntimeError('未检测到与 PKind 相邻的双列菜单')
            ph,left,right=pop
            capture(ph,'task02b_menu_initial.png')
            report['steps'].append('已检测到双列分类菜单')
            def seek(column,label,is_parent):
                def guard_column():
                    check_foreground(root,ph)
                    if popup_lists(pid,filt)!=(ph,left,right):raise RuntimeError('分类菜单身份发生变化，停止滚动')
                    if not win32gui.IsWindowEnabled(column):raise RuntimeError('类目列不可操作')
                def read_col():
                    guard_column()
                    return read_list(column,'task02b_menu_left.png' if is_parent else 'task02b_menu_right.png','left' if is_parent else 'right')
                def scroll(direction):
                    from pywinauto import mouse
                    guard_column()
                    l,t,r,b=win32gui.GetWindowRect(column)
                    pt=((l+r)//2,(t+b)//2)
                    hit=win32gui.WindowFromPoint(pt)
                    if hit!=column and not win32gui.IsChild(column,hit):raise RuntimeError('分类列表被遮挡，停止滚动')
                    mouse.scroll(coords=pt,wheel_dist=direction)
                    report['scrolls']=report.get('scrolls',0)+1
                    time.sleep(.35)
                return seek_label(read_col,scroll,label,parent=is_parent)
            lr,li,pt=seek(left,parent,True)
            checked_click(left,pt,root,ph,(lr,li)); time.sleep(.65)
            report['steps'].append('已点击一级分类 '+parent)
            pop=popup_lists(pid,filt)
            if pop is None: raise RuntimeError('一级分类点击后双列菜单已关闭或变化，未继续选择')
            ph,left,right=pop
            rr,ri,pt=seek(right,child,False)
            checked_click(right,pt,root,ph,(rr,ri)); time.sleep(1.4)
            report['steps'].append('已点击二级分类 '+child)
        else: report['steps'].append('当前已显示目标分类，无需重复点击')
        check_foreground(root)
        rect,img=capture(fh,'task02b_filter.png'); rows=recognize(img); report['filter_after_ocr']=rows
        if not filter_verified(rows,parent,child): raise RuntimeError('未能核实筛选框显示所选完整类目，停止')
        report['steps'].append('筛选框文字已核实')
        # Count must be visible and stable across 3 reads; avoid stale labels immediately after click.
        counts=[]
        for i in range(3):
            time.sleep(1.0); check_foreground(root)
            snap=snapshot(pid); nodes=next(w['nodes'] for w in snap['windows'] if w['hwnd']==root)
            labels=[n['name'] for n in nodes if n['automation_id']=='lblTotal' and n['visible']]
            if len(labels)!=1: raise RuntimeError('未唯一识别产品数量标签')
            counts.append(parse_count(labels[0]))
        report['count_samples']=counts
        if len(set(counts))!=1: raise RuntimeError('产品数量仍在变化')
        report['count']=counts[-1]; report['status']='filter_verified_count_observed'
        print('筛选框识别为 '+parent+'/'+child+'；连续读取数量：',counts[-1],flush=True)
    except Exception as e:
        report['status']='stopped'; report['error']=str(e)
        raise
    finally:
        write_json(REPORT,report)
        print('报告：'+str(REPORT),flush=True)
        print('请检查报告及截图中的敏感信息再发送。',flush=True)

if __name__=='__main__':
    try: run(*sys.argv[1:])
    except Exception as e:
        print('停止：'+str(e),flush=True)
        sys.exit(1)
