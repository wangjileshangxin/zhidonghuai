"""Task 02D: read current development product grid; no product edits or queue writes."""
import os, sys, re, time, unicodedata
from pathlib import Path

ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data'
REPORT=DATA/'task02d_result.json'


def candidates(rows, size, threshold=.90):
    """9-digit IDs observed in examples; candidates only, not confirmed product IDs."""
    out=[]
    for row in rows:
        text=unicodedata.normalize('NFKC',str(row.get('text',''))).strip()
        match=re.fullmatch(r'(?:(?:产品编号|商品编号|产品ID|PID)\s*[:：]?\s*)?([0-9]{9})',text,re.I)
        if not match or float(row.get('score',0))<threshold: continue
        box=row.get('box',[])
        if len(box)!=4: continue
        xs=[p[0] for p in box]; ys=[p[1] for p in box]
        if not (0<=min(xs)<max(xs)<=size[0] and 0<=min(ys)<max(ys)<=size[1]): continue
        out.append({'candidate_id':match[1], 'text':text, 'score':row['score'], 'box':box})
    return sorted(out,key=lambda n:(min(p[1] for p in n['box']),min(p[0] for p in n['box'])))


def unique_control(nodes, aid, typ):
    found={n['hwnd']:n for n in nodes if n['automation_id']==aid and n['type']==typ and n['visible'] and n['enabled']}
    if len(found)!=1: raise RuntimeError(f'{aid}：可用控件数量 {len(found)}，停止。')
    return next(iter(found.values()))


def run():
    if os.name!='nt': raise RuntimeError('仅支持 Windows。')
    import ctypes
    try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception: pass
    import psutil, win32gui, win32process
    from pywinauto import Desktop
    from PIL import ImageGrab
    from rapidocr_onnxruntime import RapidOCR
    import numpy as np
    from core import read_config, norm, write_json
    from task02b import attr, filter_verified, parse_count
    DATA.mkdir(exist_ok=True)
    report={'stage':'02D','status':'started','notes':['只读取当前可见页面，不翻页、不打开商品、不写任务队列','9位数字仅为候选编号，可能是型号或其他数字，尚未通过商品详情核对']}
    for name in ('task02d_grid.png','task02d_paging.png','task02d_filter.png'):
        (DATA/name).unlink(missing_ok=True)
    try:
        exe=read_config().get('exe','').strip()
        if not exe: raise RuntimeError('请在任务01保存智赢 EXE 路径')
        desk=Desktop(backend='win32')
        def wrap(h): return desk.window(handle=h).wrapper_object()
        def info(h):
            w=wrap(h); i=w.element_info
            return {'hwnd':h,'automation_id':attr(i,'automation_id'),'type':attr(i,'control_type'),'visible':bool(win32gui.IsWindowVisible(h)), 'enabled':bool(win32gui.IsWindowEnabled(h)),'rect':list(win32gui.GetWindowRect(h))}
        roots=[]
        def enum(h,_):
            if win32gui.IsWindowVisible(h) and win32gui.GetWindowText(h)=='分销系统':
                try:
                    pid=win32process.GetWindowThreadProcessId(h)[1]
                    if norm(psutil.Process(pid).exe())==norm(exe): roots.append(h)
                except Exception: pass
            return True
        win32gui.EnumWindows(enum,None)
        if len(roots)!=1: raise RuntimeError('未唯一识别智赢主窗口')
        root=roots[0]; win=wrap(root)
        if win32gui.IsIconic(root): win.restore()
        win.set_focus(); time.sleep(.6)
        def foreground():
            if win32gui.GetForegroundWindow()!=root: raise RuntimeError('主窗口未处于前台或有弹窗，请关闭弹窗')
        def scan():
            children=[]
            win32gui.EnumChildWindows(root,lambda h,_: children.append(h) or True,None)
            result=[]
            for h in dict.fromkeys(children):
                if not win32gui.IsWindowVisible(h): continue
                try: result.append(info(h))
                except Exception: continue
            return result
        foreground(); nodes=scan()
        filt=unique_control(nodes,'PKind','ZYing.UI.ELocalSearch')
        grid=unique_control(nodes,'grid','ZYing.UI.EGallery')
        paging=unique_control(nodes,'PTurn','ZYing.UI.ETurn')
        total=unique_control(nodes,'lblTotal','ZYing.UI.ELoader')
        report['controls']={k:v for k,v in [('filter',filt),('grid',grid),('paging',paging),('total',total)]}
        def capture(node, name):
            foreground(); h=node['hwnd']; rect=tuple(win32gui.GetWindowRect(h)); l,t,r,b=rect
            if list(rect)!=node['rect'] or r<=l or b<=t: raise RuntimeError('控件位置变化')
            for x in (l+2,(l+r)//2,r-3):
                for y in (t+2,(t+b)//2,b-3):
                    hit=win32gui.WindowFromPoint((x,y))
                    if hit!=h and not win32gui.IsChild(h,hit): raise RuntimeError(f'{node["automation_id"]} 被遮挡')
            img=ImageGrab.grab(bbox=rect,all_screens=True).convert('RGB')
            if img.size!=(r-l,b-t): raise RuntimeError('截图尺寸异常')
            img.save(DATA/name); return img
        engine=RapidOCR()
        def recognize(img,scale=1):
            arr=np.asarray(img.resize((img.width*scale,img.height*scale)))[:,:,::-1].copy()
            res,_=engine(arr)
            return [{'text':str(t),'score':float(s),'box':[[float(x)/scale,float(y)/scale] for x,y in b]} for b,t,s in (res or [])]
        fimg=capture(filt,'task02d_filter.png'); frows=recognize(fimg,2)
        report['filter_ocr']=frows
        if not filter_verified(frows): raise RuntimeError('当前不是跟铺/开发，请先在智赢产品列表选择跟铺/开发分类')
        def count(): return parse_count(attr(wrap(total['hwnd']).element_info,'name'))
        before=count(); report['count_before']=before
        # Try UIA access within the gallery before resorting to image recognition.
        uia=[]
        try:
            w=Desktop(backend='uia').window(handle=grid['hwnd']).wrapper_object()
            for child in w.descendants()[:500]:
                i=child.element_info; text=attr(i,'name')
                if re.fullmatch(r'(?:(?:产品编号|商品编号|PID)\s*[:：]?\s*)?[0-9]{9}',text,re.I):
                    r=child.rectangle(); uia.append({'text':text,'type':attr(i,'control_type'),'rect':[r.left,r.top,r.right,r.bottom]})
        except Exception as e: report['uia_error']=str(e)[:300]
        report['uia_candidates']=uia
        img=capture(grid,'task02d_grid.png'); capture(paging,'task02d_paging.png')
        if not uia:
            # Small UI characters: enlarge if the grid is not already very large.
            scale=2 if max(img.size)<=2000 else 1
            rows=recognize(img,scale)
            report['grid_ocr']=rows
            report['ocr_candidates']=candidates(rows,img.size)
        foreground(); after=count(); report['count_after']=after
        if before!=after: raise RuntimeError('读取过程中商品总数发生变化')
        report['status']='page_captured_candidates_unverified'
        print(f'当前分类商品总数：{after}；本页候选编号：{len(uia) or len(report.get("ocr_candidates",[]))}（尚未核对）')
    except Exception as e:
        report['status']='stopped'; report['error']=str(e); raise
    finally:
        write_json(REPORT,report)
        print('报告：',REPORT,flush=True)

if __name__=='__main__':
    try: run()
    except Exception as e:
        print('停止：',e,flush=True); sys.exit(1)
