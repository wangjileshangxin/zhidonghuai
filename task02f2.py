"""02F.2: verify product detail readiness; only read UI and optionally open one card."""
import os, re, sys, time, unicodedata
from pathlib import Path
from adaptive_wait import pause, is_hung, wait_responsive, DETAIL_TIMEOUT
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data'

def textnorm(s):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', str(s)))

def tab_ids(rows):
    found=[]
    for row in rows:
        if float(row.get('score',0)) < .90: continue
        m=re.fullmatch(r'([0-9]{9})[xX×]?',textnorm(row.get('text','')))
        if m: found.append(m.group(1))
    return found

def body_ids(rows):
    from task02f import id_candidates
    return id_candidates(rows)

def ready_state(tabs, body):
    """A tab is not proof that the detail has loaded."""
    ids=tab_ids(tabs)
    texts=[textnorm(r.get('text','')) for r in body if float(r.get('score',0))>=.65]
    if len(ids)!=1: return 'tab_ambiguous',None
    if any('读取产品数据' in s or '正在加载' in s or '加载中' in s for s in texts): return 'loading',None
    b=body_ids(body)
    if b and b!=ids: return 'id_mismatch',None
    if b==ids: return 'verified',ids[0]
    return 'awaiting_labelled_id',None

def current_detail_state(tabs,body,sales,expected=None):
    """Resolve the visible Sale, not another open tab. Independent three-way match.
    All other tabs are merely context; the selected body's ID must be unique.
    """
    texts=[textnorm(r.get('text','')) for r in body if float(r.get('score',0))>=.65]
    if len(sales)>1:return 'id_mismatch',None
    if expected is not None and sales and sales!=[expected]:return 'id_mismatch',None
    if any('读取产品数据' in t or '正在加载' in t or '加载中' in t for t in texts):return 'loading',None
    ids=tab_ids(tabs); b=body_ids(body)
    if len(b)>1 or (expected is not None and b and b!=[expected]):return 'id_mismatch',None
    if not sales:return 'awaiting_sale_control',None
    target=sales[0]
    if not re.fullmatch(r'[0-9]{9}',target):return 'awaiting_sale_control',None
    if b and b!=[target]:return 'id_mismatch',None
    if b!=[target]:return 'awaiting_labelled_id',None
    if ids.count(target)>1:return 'tab_ambiguous',None
    if target not in ids:return 'awaiting_matching_tab',None
    return 'verified',target

def retry_header(tab,body,tabs,rows,sales,ocr,expected=None):
    # Only retry missing evidence. Never override conflicting IDs or loading state.
    state,pid=current_detail_state(tabs,rows,sales,expected)
    if state not in ('awaiting_labelled_id','awaiting_matching_tab'):return tabs,rows
    from PIL import ImageOps
    def enlarged(img):
        return ImageOps.expand(img.resize((img.width*2,img.height*2)),border=12,fill='white')
    if not body_ids(rows):
        rows=ocr(enlarged(body))
        state,pid=current_detail_state(tabs,rows,sales,expected)
    if state=='awaiting_matching_tab':
        other=ocr(enlarged(tab))
        if current_detail_state(other,rows,sales,expected)[0]=='verified':tabs=other
    return tabs,rows

def read_identity(tab,body,ocr,sales,expected):
    tabs,rows=ocr(tab),ocr(body)
    initial=rows
    tabs,rows=retry_header(tab,body,tabs,rows,sales,ocr,expected)
    state,pid=current_detail_state(tabs,rows,sales,expected)
    source='label'
    # A batch can supply an independent ID. An open tab alone never selects a product.
    if state=='awaiting_labelled_id' and expected and sales==[expected]:
        seen={n for r in initial+rows for n in re.findall(r'(?<![0-9])[0-9]{9}(?![0-9])',textnorm(r.get('text','')))}
        if seen-{expected}:state='id_mismatch'
        else:
            ids=tab_ids(tabs)
            if expected not in ids:
                from PIL import ImageOps
                other=ocr(ImageOps.expand(tab.resize((tab.width*2,tab.height*2)),border=12,fill='white'))
                if expected in tab_ids(other):tabs=other
            hits=tab_ids(tabs).count(expected)
            if hits==1:state,pid,source='verified',expected,'batch_sale_tab'
            else:state='tab_ambiguous' if hits else 'awaiting_matching_tab'
    return tabs,rows,state,pid,source

def run(expected=None):
    if os.name!='nt': raise RuntimeError('仅支持 Windows')
    import ctypes
    try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception: pass
    import psutil, win32gui, win32process
    from pywinauto import Desktop, mouse
    from PIL import ImageGrab, ImageChops
    import numpy as np
    from adaptive_wait import get_ocr_engine
    from core import read_config,norm,write_json
    from task02b import attr,parse_count
    from task02d import unique_control
    from task02f import first_card
    from task03_capture import checked_grab, detail_header, RegionObstructed
    DATA.mkdir(exist_ok=True)
    for name in ('task02f2_result.json','task02f2_tab.png','task02f2_body.png','task02f2_detail.png','task02f2_header.png'):
        (DATA/name).unlink(missing_ok=True)
    report={'stage':'02F.5','status':'started','history':[],'clicked':False,'notes':['只读验证；不提交、不修改、不上传','当前详情已打开则继续验证，不再点击商品']}
    start=time.monotonic(); detail_start=None
    report['wait_policy']={'initial_intervals':[.25,.5,1,2,3], 'later_interval':4,'detail_timeout_seconds':DETAIL_TIMEOUT,'confirmation_interval':.35}
    def publish(phase):
        report.update(phase=phase,elapsed_seconds=round(time.monotonic()-start,2),updated_at=datetime.now(timezone.utc).isoformat())
        if detail_start is not None:report['detail_elapsed_seconds']=round(time.monotonic()-detail_start,2)
        write_json(DATA/'task02f2_result.json',report)
    publish('locate_window')
    try:
        exe=read_config()['exe']; desk=Desktop(backend='win32')
        def wrap(h): return desk.window(handle=h).wrapper_object()
        def pid(h): return win32process.GetWindowThreadProcessId(h)[1]
        handles=[]; win32gui.EnumWindows(lambda h,_: handles.append(h) or True,None)
        roots=[]
        for h in handles:
            if not win32gui.IsWindowVisible(h) or win32gui.GetWindowText(h)!='分销系统': continue
            try:
                if exe and norm(psutil.Process(pid(h)).exe())==norm(exe): roots.append(h)
            except Exception: pass
        if len(roots)!=1: raise RuntimeError('无法唯一识别分销系统，检查任务01配置')
        root=roots[0]; root_pid=pid(root)
        def identity():
            if not win32gui.IsWindow(root) or pid(root)!=root_pid:raise RuntimeError('智赢窗口身份已变化，停止')
        publish('wait_erp_responsive')
        if not wait_responsive(root,identity,timeout=60):raise RuntimeError('智赢窗口长时间无响应，未点击商品')
        w=wrap(root)
        if win32gui.IsIconic(root): w.restore()
        if win32gui.GetForegroundWindow()!=root:w.set_focus()
        time.sleep(.15)
        def foreground():
            identity()
            active=win32gui.GetForegroundWindow()
            if active!=root:
                report['foreground_changed']={'hwnd':active,'title':win32gui.GetWindowText(active),'class':win32gui.GetClassName(active)}
                raise RuntimeError('前台窗口已改变，停止')
        from erp_hover import HoverParking
        parking=HoverParking(win32gui,root,foreground)
        def park(reason):
            try:return parking.park(reason)
            finally:report['hover_diagnostics']=parking.snapshot()
        park('locate_product')
        def scan(h):
            hs=[]; win32gui.EnumChildWindows(h,lambda c,_: hs.append(c) or True,None)
            out=[]
            for c in dict.fromkeys(hs):
                if not win32gui.IsWindowVisible(c): continue
                try:
                    i=wrap(c).element_info
                    out.append({'hwnd':c,'automation_id':attr(i,'automation_id'),'type':attr(i,'control_type'),'visible':True,'enabled':bool(win32gui.IsWindowEnabled(c)),'rect':list(win32gui.GetWindowRect(c))})
                except Exception: pass
            return out
        def panel(nodes):
            found={n['hwnd']:n for n in nodes if n['automation_id']=='right' and n['type']=='ZYing.UI.EPanelEx' and n['visible'] and n['enabled']}
            if len(found)>1: raise RuntimeError('多个详情容器，停止')
            return next(iter(found.values()),None)
        def capture(n, rect=None, label='control'):
            return checked_grab(win32gui,n,rect or n['rect'],foreground,
                                lambda box:ImageGrab.grab(bbox=box,all_screens=True),report,label,on_obstructed=lambda:park('capture_obstructed'))
        publish('initialize_ocr'); engine=get_ocr_engine(); publish('read_product_list')
        def recognize(img,scale=2):
            a=np.asarray(img.resize((img.width*scale,img.height*scale)))[:,:,::-1].copy(); res,_=engine(a)
            return [{'text':str(t),'score':float(s),'box':[[float(x)/scale,float(y)/scale] for x,y in b]} for b,t,s in (res or [])]
        nodes=scan(root); p=panel(nodes)
        report['category_policy']='current_detail_or_current_list_no_fixed_category'
        if p:
            report['mode']='resume_existing_detail'
        else:
            report['mode']='open_first_visible_card'
            unique_control(nodes,'PKind','ZYing.UI.ELocalSearch')
            grid=unique_control(nodes,'grid','ZYing.UI.EGallery'); total=unique_control(nodes,'lblTotal','ZYing.UI.ELoader')
            count=parse_count(attr(wrap(total['hwnd']).element_info,'name'))
            if count<1: raise RuntimeError('无商品')
            publish('locate_first_card'); img=capture(grid); anchor=first_card(recognize(img,2 if max(img.size)<=2000 else 1),img.size); report['anchor']=anchor
            x,y=anchor['point']; l,t,_,_=grid['rect']; point=(l+x,t+y)
            patch=(x-20,y-20,x+20,y+20)
            if ImageChops.difference(img.crop(patch),capture(grid).crop(patch)).getbbox(): raise RuntimeError('目标图片已变化')
            if parse_count(attr(wrap(total['hwnd']).element_info,'name'))!=count: raise RuntimeError('商品数量已变化')
            foreground(); hit=win32gui.WindowFromPoint(point)
            if hit!=grid['hwnd'] and not win32gui.IsChild(grid['hwnd'],hit): raise RuntimeError('点击点不属于商品列表')
            if is_hung(root):raise RuntimeError('智赢在点击前失去响应，未点击商品；恢复后重试')
            publish('click_product_once'); mouse.click(coords=point); report['clicked']=True; publish('product_clicked');park('after_select_product')
        detail_start=time.monotonic(); deadline=detail_start+DETAIL_TIMEOUT; previous=None; attempt=0; verified_pending=False
        report['wait_checks']=[]
        while time.monotonic()<deadline:
            if attempt and not pause(deadline,attempt-1,verified=verified_pending):break
            attempt+=1; verified_pending=False
            foreground()
            def record_wait(state):
                report['wait_checks'].append({'attempt':attempt,'state':state,'elapsed_seconds':round(time.monotonic()-detail_start,2)})
                publish('wait_'+state)
            if is_hung(root):
                previous=None; record_wait('erp_not_responding'); continue
            park('read_product_detail')
            publish('scan_detail_controls'); nodes=scan(root); p=panel(nodes)
            if not p:
                previous=None; record_wait('detail_panel'); continue
            scrolls=[n for n in nodes if n['type']=='ZYing.UI.ELayerScroll' and win32gui.IsChild(p['hwnd'],n['hwnd']) and n['rect'][1]>p['rect'][1]]
            if not scrolls:
                previous=None; record_wait('scroll_region'); continue
            # Outer scroll region is the first visible container below the detail tabs.
            scroll=min(scrolls,key=lambda n:n['rect'][1])
            categories=[n for n in nodes if n['automation_id']=='mLocal' and n['visible'] and n['enabled'] and win32gui.IsChild(scroll['hwnd'],n['hwnd'])]
            if len(categories)!=1:
                previous=None; record_wait('category_control'); continue
            try:region,offset=detail_header(p,scroll,categories[0])
            except RuntimeError:
                previous=None; record_wait('detail_geometry');continue
            report['header_region']=list(region)
            publish('read_detail_header')
            try:img=capture(p,region,'detail_header')
            except RegionObstructed:
                foreground();previous=None;record_wait('detail_obstructed');continue
            img.save(DATA/'task02f2_header.png')
            tab=img.crop((0,0,img.width,offset)); body=img.crop((0,offset,img.width,img.height))
            tab.save(DATA/'task02f2_tab.png'); body.save(DATA/'task02f2_body.png')
            detail_nodes=[n for n in nodes if win32gui.IsChild(p['hwnd'],n['hwnd'])]
            sales=[n for n in nodes if n['type']=='ZYing.Detail.Sale' and n['visible'] and n['enabled']]
            if any(not win32gui.IsChild(p['hwnd'],n['hwnd']) for n in sales):raise RuntimeError('商品详情不在当前详情面板内')
            sale_ids=[n['automation_id'] for n in sales]
            tabs,rows,state,product_id,source=read_identity(tab,body,recognize,sale_ids,expected)
            all_tabs=tab_ids(tabs)
            report['history'].append({'state':state,'tab_ids':[product_id] if state=='verified' else all_tabs,'identity_source':source,'expected_pid':expected,'all_tab_ids':all_tabs,'body_ids':body_ids(rows),'sale_ids':sale_ids})
            report.update({'tab_ocr':tabs,'body_ocr':rows,'detail_controls':detail_nodes})
            if state=='id_mismatch': raise RuntimeError('标签页编号与详情编号不一致')
            if state=='verified':
                sales=[n for n in report['detail_controls'] if n['type']=='ZYing.Detail.Sale' and n['visible'] and n['enabled']]
                sale_ids=[n['automation_id'] for n in sales]
                report['history'][-1]['sale_ids']=sale_ids
                if not sale_ids:
                    previous=None; report['history'][-1]['state']='awaiting_sale_control'; record_wait('sale_control'); continue
                if sale_ids!=[product_id]:
                    raise RuntimeError('详情控件编号与文字编号不一致或不唯一，停止')
            if time.monotonic()>=deadline:break
            foreground()
            if is_hung(root):
                previous=None;record_wait('erp_not_responding');continue
            if state=='verified' and previous is not None and previous!=product_id:raise RuntimeError('两次核对的商品编号发生变化，停止')
            if state=='verified' and previous==product_id:
                report.update(status='detail_id_verified',product_id=product_id); record_wait('verified'); print('详情加载完成，编号交叉核对成功：',product_id,flush=True); return
            previous=product_id if state=='verified' else None; verified_pending=state=='verified'
            record_wait(state); print('详情检测：',state,flush=True)
        report['status']='timeout_unverified'; print('未取得两次一致的正文编号，已停止；请发送报告。')
    except Exception as e:
        report['status']='stopped'; report['error']=str(e); raise
    finally:
        publish('done' if report['status']=='detail_id_verified' else 'stopped')
        print('报告：',DATA/'task02f2_result.json',flush=True)

if __name__=='__main__':
    try: run()
    except Exception as e: print('停止：',e,flush=True); sys.exit(1)
