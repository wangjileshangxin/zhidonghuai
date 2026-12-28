"""02F: open one visually anchored card; never edit, save or publish."""
import os, re, sys, time, json, statistics, unicodedata
from pathlib import Path
ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data'


def first_card(rows,size):
    """Use leading USD prices (with or without a separate cost suffix).
    Keep the original alignment and geometry checks; never use a cost-only OCR box.
    """
    prices=[]
    for item in rows:
        text=unicodedata.normalize('NFKC',str(item.get('text',''))).strip()
        if float(item.get('score',0))<.90 or not re.fullmatch(r'\$\s*\d[\d,]*\.\d{2}(?:\s*\+\s*\d[\d,]*\.\d{2})?',text): continue
        b=item.get('box',[])
        if len(b)!=4: continue
        x=min(p[0] for p in b); y=min(p[1] for p in b)
        if 0<=x<size[0] and 0<=y<size[1]: prices.append((x,y))
    bands=[]
    for x,y in sorted(prices,key=lambda p:p[1]):
        if not bands or abs(y-statistics.median(p[1] for p in bands[-1]))>10: bands.append([])
        bands[-1].append((x,y))
    if len(bands)<2: raise RuntimeError('不足两行可信价格锚点，停止，不猜测卡片位置')
    a,b=sorted(bands[0]),sorted(bands[1]); ys=[statistics.median(p[1] for p in z) for z in bands]
    if len(a)<3 or len(b)<3 or abs(a[0][0]-b[0][0])>8: raise RuntimeError('商品行对齐无法确认')
    pitch=statistics.median(a[i+1][0]-a[i][0] for i in range(len(a)-1)); dy=ys[1]-ys[0]
    if not (60<=pitch<=size[0]/2 and 80<=dy<=size[1]/2 and a[0][0]<pitch*.18 and .4*dy<ys[0]<.95*dy): raise RuntimeError('卡片几何不符合已验证布局')
    if any(abs(a[i+1][0]-a[i][0]-pitch)>pitch*.12 for i in range(len(a)-1)): raise RuntimeError('首行锚点不等距')
    x=round(a[0][0]+pitch*.45); y=round(ys[0]-dy*.33)
    if not (0<x<size[0] and 0<y<size[1]): raise RuntimeError('卡片点击点超出区域')
    return {'point':[x,y],'row_counts':[len(z) for z in bands],'pitch':[pitch,dy]}


def id_candidates(rows):
    """Accept only a labelled ID, including overlapping adjacent OCR boxes."""
    def clean(row):
        return re.sub(r'\s+', '', unicodedata.normalize('NFKC', str(row.get('text',''))))
    def bounds(row):
        box=row.get('box',[])
        if len(box)!=4: return None
        xs=[float(p[0]) for p in box]; ys=[float(p[1]) for p in box]
        l,t,r,b=min(xs),min(ys),max(xs),max(ys)
        return (l,t,r,b) if r>l and b>t else None
    out=set()
    for row in rows:
        if float(row.get('score',0))<.85: continue
        s=clean(row)
        m=re.fullmatch(r'(?:产品编号|商品编号):?([0-9]{9})',s)
        if m: out.add(m[1]); continue
        if not re.fullmatch(r'(?:产品编号|商品编号):?',s): continue
        a=bounds(row)
        if a is None: continue
        l,t,r,b=a; height=b-t
        for other in rows:
            value=clean(other)
            if float(other.get('score',0))<.90 or not re.fullmatch(r'[0-9]{9}',value): continue
            ob=bounds(other)
            if ob is None: continue
            ol,ot,orr,obottom=ob
            gap=ol-r
            vertical_overlap=min(b,obottom)-max(t,ot)
            # OCR quadrilaterals can overlap slightly at the label boundary.
            if (ol>(l+r)/2 and orr>r and
                -min(height*.55,(r-l)*.2)<=gap<=max(35,height*6) and
                abs((ot+obottom-t-b)/2)<=max(5,height*.6) and
                vertical_overlap>=.5*min(height,obottom-ot)):
                out.add(value)
    return sorted(out)


def run(double=False):
    if os.name!='nt': raise RuntimeError('仅支持 Windows')
    import ctypes
    try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception: pass
    import psutil, win32gui, win32process
    from pywinauto import Desktop, mouse
    from PIL import ImageGrab, ImageChops, ImageDraw
    import numpy as np
    from rapidocr_onnxruntime import RapidOCR
    from core import read_config,norm,write_json
    from task02b import attr,filter_verified,parse_count
    from task02d import unique_control
    DATA.mkdir(exist_ok=True)
    report={'stage':'02F-probe','status':'started','click_mode':'double' if double else 'single','notes':['仅打开第一个可见商品，不保存、不修改、不写队列','详情编号仅为带标签候选，需核对截图']}
    for name in ('task02f_target.png','task02f_detail.png','task02f_header.png'):
        (DATA/name).unlink(missing_ok=True)
    try:
        exe=read_config()['exe']; desk=Desktop(backend='win32')
        def wrap(h): return desk.window(handle=h).wrapper_object()
        def pid(h): return win32process.GetWindowThreadProcessId(h)[1]
        def windows():
            hs=[]; win32gui.EnumWindows(lambda h,_: hs.append(h) or True,None)
            return [h for h in hs if win32gui.IsWindowVisible(h)]
        roots=[]
        for h in windows():
            if win32gui.GetWindowText(h)!='分销系统': continue
            try:
                if exe and norm(psutil.Process(pid(h)).exe())==norm(exe): roots.append(h)
            except Exception: pass
        if len(roots)!=1: raise RuntimeError('未唯一识别分销系统，请检查任务01 EXE 配置')
        root=roots[0]; process=pid(root); w=wrap(root)
        if win32gui.IsIconic(root): w.restore()
        w.set_focus(); time.sleep(.6)
        def scan(h):
            handles=[]; win32gui.EnumChildWindows(h,lambda c,_: handles.append(c) or True,None)
            result=[]
            for c in dict.fromkeys(handles):
                if not win32gui.IsWindowVisible(c): continue
                try:
                    i=wrap(c).element_info
                    result.append({'hwnd':c,'automation_id':attr(i,'automation_id'),'type':attr(i,'control_type'),'visible':True,'enabled':bool(win32gui.IsWindowEnabled(c)),'rect':list(win32gui.GetWindowRect(c))})
                except Exception: pass
            return result
        def foreground():
            if win32gui.GetForegroundWindow()!=root: raise RuntimeError('分销系统不是前台，停止')
        def capture(node):
            foreground(); h=node['hwnd']; l,t,r,b=win32gui.GetWindowRect(h)
            if [l,t,r,b]!=node['rect'] or not win32gui.IsWindowEnabled(h): raise RuntimeError('控件已变化')
            for x in (l+2,(l+r)//2,r-3):
                for y in (t+2,(t+b)//2,b-3):
                    hit=win32gui.WindowFromPoint((x,y))
                    if hit!=h and not win32gui.IsChild(h,hit): raise RuntimeError('控件被遮挡')
            return ImageGrab.grab(bbox=(l,t,r,b),all_screens=True).convert('RGB')
        engine=RapidOCR()
        def recognize(img,scale=2):
            a=np.asarray(img.resize((img.width*scale,img.height*scale)))[:,:,::-1].copy(); res,_=engine(a)
            return [{'text':str(t),'score':float(s),'box':[[float(x)/scale,float(y)/scale] for x,y in b]} for b,t,s in (res or [])]
        foreground(); nodes=scan(root)
        filt=unique_control(nodes,'PKind','ZYing.UI.ELocalSearch'); grid=unique_control(nodes,'grid','ZYing.UI.EGallery'); total=unique_control(nodes,'lblTotal','ZYing.UI.ELoader')
        if not filter_verified(recognize(capture(filt))): raise RuntimeError('当前不是跟铺/开发')
        count=parse_count(attr(wrap(total['hwnd']).element_info,'name')); report['count']=count
        if count<1: raise RuntimeError('无商品')
        img=capture(grid); rows=recognize(img,2 if max(img.size)<=2000 else 1)
        anchor=first_card(rows,img.size); report['anchor']=anchor
        x,y=anchor['point']; l,t,r,b=grid['rect']; point=(l+x,t+y)
        mark=img.copy(); draw=ImageDraw.Draw(mark); draw.ellipse((x-12,y-12,x+12,y+12),outline='red',width=4); mark.save(DATA/'task02f_target.png')
        before_hwnds={n['hwnd'] for n in nodes}; before_windows=set(windows())
        # Verify the same thumbnail pixels immediately before the single permitted click.
        fresh=capture(grid); patch=(x-20,y-20,x+20,y+20)
        if ImageChops.difference(img.crop(patch),fresh.crop(patch)).getbbox(): raise RuntimeError('目标图片发生变化，请重试')
        if parse_count(attr(wrap(total['hwnd']).element_info,'name'))!=count: raise RuntimeError('商品数量变化')
        foreground(); hit=win32gui.WindowFromPoint(point)
        if hit!=grid['hwnd'] and not win32gui.IsChild(grid['hwnd'],hit): raise RuntimeError('目标点不属于商品列表')
        if double: mouse.double_click(coords=point)
        else: mouse.click(coords=point)
        report['clicked']=True
        time.sleep(2)
        fg=win32gui.GetForegroundWindow()
        if not fg or pid(fg)!=process: raise RuntimeError('点击后前台不属于智赢进程')
        after=scan(fg); new=[n for n in after if n['hwnd'] not in before_hwnds]; report['new_controls']=new
        report['foreground_title']=win32gui.GetWindowText(fg)
        # Capture the application only; user reviews before sharing.
        rect=tuple(win32gui.GetWindowRect(fg)); screen=ImageGrab.grab(bbox=rect,all_screens=True).convert('RGB'); screen.save(DATA/'task02f_detail.png')
        header=screen.crop((0,0,screen.width,min(screen.height,220))); header.save(DATA/'task02f_header.png')
        report['header_ocr']=recognize(header)
        ids=id_candidates(report['header_ocr']); report['id_candidates']=ids
        report['status']='detail_id_candidate' if len(ids)==1 else 'clicked_detail_unverified'
        print('编号候选：',ids,'；请核对详情截图。')
    except Exception as e:
        report['status']='stopped'; report['error']=str(e); raise
    finally:
        write_json(DATA/'task02f_result.json',report)
        print('报告：',DATA/'task02f_result.json',flush=True)

if __name__=='__main__':
    try: run('--double-click' in sys.argv)
    except Exception as e: print('停止：',e,flush=True); sys.exit(1)
