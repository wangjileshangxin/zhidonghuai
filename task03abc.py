"""Task 03C.3/D: right-click a verified thumbnail, optionally copy exact menu item. No product writes."""
import json, os, re, sys, time, hashlib
from adaptive_wait import pause, is_hung
from pathlib import Path
ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data'

def unique(nodes, aid, typ):
    found={n['hwnd']:n for n in nodes if n['automation_id']==aid and n['type']==typ and n['visible'] and n['enabled']}
    if len(found)!=1: raise RuntimeError(f'{aid} 匹配数量 {len(found)}，停止')
    return next(iter(found.values()))


class ImagesPending(RuntimeError):
    """Only explicit, read-only readiness failures are retried."""


class ForegroundPending(RuntimeError):
    """Retry only during read-only thumbnail sampling."""


def ready_unique(nodes, aid, typ):
    found={n['hwnd']:n for n in nodes if n['automation_id']==aid and n['type']==typ and n['visible'] and n['enabled']}
    if not found: raise ImagesPending('等待控件 '+aid)
    if len(found)!=1: raise RuntimeError(f'{aid} 匹配数量 {len(found)}，停止')
    return next(iter(found.values()))


def verify_sale_ids(ids, expected):
    if not ids: raise ImagesPending('等待商品详情控件')
    if len(ids)!=1 or (expected is not None and ids[0]!=expected):
        raise RuntimeError('商品详情编号已变化或不唯一，停止图片操作')
    return ids[0]


def slot_signature(epic, photos, captures):
    # Geometry + central content. Ignore hover decorations at the edge.
    return (epic['hwnd'],tuple(epic['rect']),tuple((n['hwnd'],tuple(n['rect']),hashlib.sha256(im.crop((im.width//5,im.height//5,im.width*4//5,im.height*4//5)).tobytes()).hexdigest()) for n,im in zip(photos,captures)))


def thumbnail_same_with_hover_overlay(before,after):
    """Allow only a small, thin rectangular hover outline in the center.

    Product/sale/window identity and point ownership remain independent gates.
    This does not authorize differences across the actual product image.
    """
    import numpy as np
    if before.size!=after.size or min(before.size)<40:return False
    a=np.asarray(before.convert('RGB'),dtype=np.int16)
    b=np.asarray(after.convert('RGB'),dtype=np.int16)
    h,w=a.shape[:2];a=a[h//5:h*4//5,w//5:w*4//5];b=b[h//5:h*4//5,w//5:w*4//5]
    diff=np.abs(a-b)
    if not diff.any():return True
    mask=diff.max(axis=2)>20
    if float(diff.mean())>6 or float(mask.mean())>.045:return False
    ys,xs=np.where(mask)
    if len(xs)==0:return True
    x0,x1=int(xs.min()),int(xs.max());y0,y1=int(ys.min()),int(ys.max())
    if x1-x0<12 or y1-y0<12:return False
    # Pointer zoom outline is a border, not changed product contents.
    inner=(xs>x0+2)&(xs<x1-2)&(ys>y0+2)&(ys<y1-2)
    return float(inner.mean())<=.15

def wait_images(probe, guard, publish, *, timeout=90, clock=time.monotonic, sleep=time.sleep):
    """Two consecutive identical verified image sets; no click in this loop."""
    start=clock(); deadline=start+timeout; attempt=0; previous=None
    while clock()<deadline:
        attempt+=1
        try:
            guard()
            try:
                signature,value=probe()
            finally:
                guard()
        except ForegroundPending:
            previous=None
            until=min(deadline,clock()+10)
            publish({'attempt':attempt,'state':'等待智赢回到前台，尚未复制','elapsed_seconds':round(clock()-start,2)})
            while clock()<until:
                sleep(min(.25,max(0,until-clock())))
                try:guard()
                except ForegroundPending:continue
                break
            else:raise RuntimeError('智赢未回到前台，未执行复制')
            continue
        except ImagesPending as e:
            previous=None; state=str(e); stable=False
        else:
            stable=previous==signature and previous is not None
            previous=signature; state='图片区域就绪' if stable else '等待图槽二次稳定核对'
        if clock()>=deadline:break
        publish({'attempt':attempt,'state':state,'elapsed_seconds':round(clock()-start,2)})
        if stable:return value
        if not pause(deadline,attempt-1,verified=previous is not None,clock=clock,sleep=sleep):break
    raise RuntimeError('图片区域等待超时，未执行复制；请检查智赢详情和图片加载状态')


def wait_clipboard(read,guard,old,expected,publish,*,timeout=60,clock=time.monotonic,sleep=time.sleep):
    """Wait for one copy operation to finish, never trigger a second copy."""
    deadline=clock()+timeout; attempt=0; previous=None
    while clock()<deadline:
        guard(); attempt+=1
        state='等待剪贴板数据'
        try: sample=read()
        except ImagesPending as e:
            sample=None; state=str(e)
        if sample is not None:
            if sample.get('foreign_owner'):raise RuntimeError('剪贴板被其他进程修改，停止')
            sequence=sample.get('sequence'); formats=sample.get('formats',[])
            good=(type(sequence) is int and sequence!=old and sample.get('owner_matches') is True and sample.get('count')==expected and any(f.get('id')==15 for f in formats))
            stable=good and previous==sample
            previous=sample if good else None
            state='剪贴板文件已核实' if stable else ('等待剪贴板稳定' if good else '等待新的完整文件列表')
        else:
            previous=None; stable=False
        guard()
        if clock()>=deadline:break
        publish({'attempt':attempt,'state':state,'sequence':sample.get('sequence') if sample else None,'file_count':sample.get('count') if sample else None})
        if stable:return sample
        if not pause(deadline,attempt-1,verified=previous is not None,clock=clock,sleep=sleep):break
    raise RuntimeError('剪贴板等待超时：未取得新的、数量一致的智赢图片文件列表；未重复复制')

def contained(a,b):
    return b[0]<=a[0]<a[2]<=b[2] and b[1]<=a[1]<a[3]<=b[3]

def classify(img, ref):
    import numpy as np
    from PIL import Image
    a=np.asarray(img.convert('RGB').resize((64,56),Image.Resampling.BILINEAR),dtype=float)[3:-3,3:-3]
    b=np.asarray(ref.convert('RGB').resize((64,56),Image.Resampling.BILINEAR),dtype=float)[3:-3,3:-3]
    diff=float(np.abs(a-b).mean()); dark_mask=a.mean(axis=2)<155
    dark=float(dark_mask.mean()); chroma=float((a.max(axis=2)-a.min(axis=2)>25).mean())
    # Some genuine white-background product images have little dark content.
    # Admit a narrow additional case only if dark and coloured pixels exist,
    # the tile differs substantially from the camera placeholder, and its
    # dark detail extends across a substantial part of the thumbnail. A
    # compact loading glyph or uniform blank should remain uncertain.
    ys,xs=np.where(dark_mask)
    light_candidate=(diff>=15 and dark>=.010 and chroma>=.010 and len(xs)>0
                     and (int(xs.max())-int(xs.min())+1)>=a.shape[1]*.55
                     and (int(ys.max())-int(ys.min())+1)>=a.shape[0]*.45)
    state='placeholder' if diff<9 else ('image_candidate' if dark>.035 or chroma>.035 or light_candidate else 'uncertain')
    # Faint detail is not evidence of an empty camera tile or a verified
    # photo. Keep it provisional through both copy and return checks.
    state=refine_slot(state,diff,dark,chroma)
    return {'state':state,'reference_difference':round(diff,3),'dark_fraction':round(dark,4),'color_fraction':round(chroma,4)}

def refine_slot(state,diff,dark,chroma):
    if state=='placeholder' and 4<=diff<9 and dark>=.002 and chroma>=.002:
        return 'uncertain'
    return state

def structurally_ready_slots(records):
    """Photo controls can be light; copying is still separately verified.

    Interior placeholders remain blocked. An uncertain thumbnail is only a
    provisional native control; it is promoted after the verified clipboard
    reports the exact number of files, and the archive then decodes every file.
    """
    return (len(records)>=2 and records[-1].get('state')=='placeholder'
            and all(r.get('state') in ('image_candidate','uncertain') for r in records[:-1]))

def confirm_copied_slots(records):
    out=[]
    for n in records[:-1]:
        if n.get('state')=='uncertain':
            n={**n,'state':'image_candidate','original_visual_state':'uncertain',
               'candidate_basis':'native_control_and_matching_clipboard_count'}
        out.append(n)
    return out+[records[-1]]

def exact_copy(rows):
    matches=[r for r in rows if float(r.get('score',0))>=.90 and re.sub(r'\s+','',r['text'])=='全部复制']
    return matches[0] if len(matches)==1 else None

def viewer_candidates(windows, before, main_hwnd):
    """Recognize the non-activating image-only popup, not arbitrary EWinDrop windows."""
    matches=[]
    for w in windows:
        h=w['hwnd']; ns=w.get('nodes',[])
        if h==main_hwnd or h in before or w.get('title','').strip(): continue
        roots=[n for n in ns if n['hwnd']==h]
        if len(roots)!=1: continue
        v=roots[0]
        if v['type']!='ZYing.UI.EWinDrop' or not v['visible'] or not v['enabled']: continue
        l,t,r,b=v['rect']; width,height=r-l,b-t
        if min(width,height)<200: continue
        kids=[n for n in ns if n['hwnd']!=h and n['visible'] and n['enabled']]
        if len(kids)!=1: continue
        im=kids[0]
        if im['type']!='ZYing.UI.EImage' or im['parent']!=h or not contained(im['rect'],v['rect']): continue
        a,c,d,e=im['rect']
        if (d-a)*(e-c)<.90*width*height: continue
        matches.append((v,im))
    return matches

def menu_geometry(n, point):
    l,t,r,b=n['rect']; x,y=point
    return (n.get('visible') and n.get('enabled') and 35<=r-l<=600 and 18<=b-t<=900
            and l-24<=x<=r+24 and t-24<=y<=b+24)

def copy_point(rows, rect):
    match=exact_copy(rows)
    if match is None: return None
    l,t,r,b=rect
    xs=[p[0] for p in match['box']]; ys=[p[1] for p in match['box']]
    if not (0<=min(xs)<max(xs)<=r-l and 0<=min(ys)<max(ys)<=b-t): return None
    return (l+round((min(xs)+max(xs))/2),t+round((min(ys)+max(ys))/2))

def clipboard_result(before, after, owner_matches, formats, file_count, expected):
    if before==after or not owner_matches or not formats: return 'copy_unverified'
    if file_count is not None:
        return 'clipboard_file_count_matched' if file_count==expected else 'clipboard_file_count_mismatch'
    return 'clipboard_changed_format_unverified'

def run(expected_product_id=None):
    if os.name!='nt': raise RuntimeError('仅支持 Windows')
    import ctypes
    try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception: pass
    import psutil, win32gui as g, win32process as wp, win32clipboard as cb, win32con
    from pywinauto import Desktop, mouse
    from PIL import Image, ImageGrab, ImageChops
    import numpy as np
    from adaptive_wait import get_ocr_engine
    from core import read_config, norm, write_json
    from task02b import attr
    from task02f2 import current_detail_state, tab_ids, body_ids, retry_header
    from task03_capture import checked_grab, detail_header, RegionObstructed
    DATA.mkdir(exist_ok=True)
    for p in DATA.glob('task03abc_*.png'): p.unlink()
    started=time.monotonic()
    report={'stage':'03C.3/D','copy_revision':'V0.6','status':'started','phase':'locate_window','wait_checks':[],'steps':[],'notes':['不修改、不上传、不提交商品；仅在准确识别唯一“全部复制”菜单项后执行复制，不会发送到AI','图像分类为保守候选判断，非通用图片识别']}
    def publish(phase):
        report.update(phase=phase,elapsed_seconds=round(time.monotonic()-started,2))
        write_json(DATA/'task03abc_result.json',report)
    publish('locate_window')
    try:
        exe=read_config()['exe']; desk=Desktop(backend='win32')
        def wrap(h): return desk.window(handle=h).wrapper_object()
        def pid(h): return wp.GetWindowThreadProcessId(h)[1]
        def tops():
            hs=[]; g.EnumWindows(lambda h,_: hs.append(h) or True,None)
            return [h for h in hs if g.IsWindowVisible(h)]
        roots=[]
        for h in tops():
            if g.GetWindowText(h)!='分销系统': continue
            try:
                if exe and norm(psutil.Process(pid(h)).exe())==norm(exe): roots.append(h)
            except Exception: pass
        if len(roots)!=1: raise RuntimeError('无法唯一识别智赢主窗口')
        root=roots[0]; process=pid(root)
        def node(h):
            i=wrap(h).element_info
            return {'hwnd':h,'parent':g.GetParent(h),'automation_id':attr(i,'automation_id'),'type':attr(i,'control_type'),'class':g.GetClassName(h),'visible':bool(g.IsWindowVisible(h)),'enabled':bool(g.IsWindowEnabled(h)),'rect':list(g.GetWindowRect(h))}
        def scan(h,include=False):
            hs=[]; g.EnumChildWindows(h,lambda c,_: hs.append(c) or True,None)
            out=[]
            for c in dict.fromkeys(([h] if include else [])+hs):
                if not g.IsWindowVisible(c): continue
                try: out.append(node(c))
                except Exception: pass
            return out
        def same_tops(): return [h for h in tops() if pid(h)==process]
        def snapshot(): return [{'hwnd':h,'title':g.GetWindowText(h),'nodes':scan(h,True)} for h in same_tops()]
        def check(h,pt):
            if not g.IsWindow(h) or pid(h)!=process or not g.IsWindowVisible(h) or not g.IsWindowEnabled(h): raise ImagesPending('目标控件暂时变化')
            fg=g.GetForegroundWindow()
            if not fg or pid(fg)!=process: raise ForegroundPending('前台已切换，停止')
            hit=g.WindowFromPoint(pt)
            if hit!=h and not g.IsChild(h,hit):
                report.setdefault('capture_obstructions',[]).append({'label':'image_or_menu','target':h,'point':list(pt),'hit':hit,'hit_class':g.GetClassName(hit) if hit else '', 'hit_title':g.GetWindowText(hit) if hit else ''})
                raise ImagesPending('目标暂时被遮挡')
        def grab(n):
            h=n['hwnd']; l,t,r,b=g.GetWindowRect(h)
            if [l,t,r,b]!=n['rect'] or r-l<8 or b-t<8: raise ImagesPending('截图区域暂时变化')
            for x in (l+3,(l+r)//2,r-4):
                for y in (t+3,(t+b)//2,b-4): check(h,(x,y))
            im=ImageGrab.grab(bbox=(l,t,r,b),all_screens=True).convert('RGB')
            if im.size!=(r-l,b-t): raise RuntimeError('截图尺寸错误')
            return im
        def click(n,img,button='left'):
            l,t,r,b=n['rect']; p=((l+r)//2,(t+b)//2)
            if ImageChops.difference(img,grab(n)).getbbox(): raise RuntimeError('图像发生变化，未点击')
            check(n['hwnd'],p)
            if button=='right':
                mouse.move(coords=p); time.sleep(.15)
                check(n['hwnd'],p)
                if ImageChops.difference(img,grab(n)).getbbox(): raise RuntimeError('移动鼠标后查看器已变化，未右键')
            mouse.click(button=button,coords=p)
            return p
        if not g.IsWindow(root) or pid(root)!=process: raise RuntimeError('智赢窗口身份变化')
        if g.IsIconic(root): wrap(root).restore()
        if g.GetForegroundWindow()!=root: wrap(root).set_focus()
        def guard():
            if not g.IsWindow(root) or pid(root)!=process: raise RuntimeError('智赢窗口身份变化，停止')
            if not g.IsWindowEnabled(root): raise RuntimeError('智赢存在模态提示框，停止')
            if g.GetForegroundWindow()!=root: raise ForegroundPending('前台窗口已改变，停止')
        guard()
        from erp_hover import HoverParking
        parking=HoverParking(g,root,guard)
        def park(reason):
            try:return parking.park(reason)
            finally:report['hover_diagnostics']=parking.snapshot()
        park('before_image_read')
        engine=get_ocr_engine()
        def ocr(im):
            a=np.asarray(im.resize((im.width*2,im.height*2)))[:,:,::-1].copy(); result,_=engine(a)
            return [{'text':str(t),'score':float(s),'box':[[float(x)/2,float(y)/2] for x,y in b]} for b,t,s in (result or [])]
        with Image.open(ROOT/'empty_slot_reference.png') as im: ref=im.convert('RGB')
        def probe_images():
            guard()
            if is_hung(root): raise ImagesPending('智赢暂时无响应')
            park('read_image_slots')
            nodes=scan(root)
            # Detect a changed sale even if the right panel is temporarily absent.
            sales=[n for n in nodes if n['type']=='ZYing.Detail.Sale' and n['visible'] and n['enabled']]
            if sales: verify_sale_ids([n['automation_id'] for n in sales],expected_product_id)
            p=ready_unique(nodes,'right','ZYing.UI.EPanelEx')
            scrolls=[n for n in nodes if n['type']=='ZYing.UI.ELayerScroll' and g.IsChild(p['hwnd'],n['hwnd']) and n['visible'] and n['enabled'] and n['rect'][1]>p['rect'][1]]
            if not scrolls: raise ImagesPending('等待详情滚动区域')
            s=min(scrolls,key=lambda n:n['rect'][1])
            category=ready_unique([n for n in nodes if g.IsChild(s['hwnd'],n['hwnd'])],'mLocal','ZYing.UI.EDropLinkageSearch')
            try:region,off=detail_header(p,s,category)
            except RuntimeError as e:raise ImagesPending(str(e)) from e
            report['header_region']=list(region)
            try:panel=checked_grab(g,p,region,guard,lambda box:ImageGrab.grab(bbox=box,all_screens=True),report,'copy_detail_header',attempts=1)
            except RegionObstructed as e:raise ImagesPending('详情暂时被遮挡') from e
            except RuntimeError as e:
                if str(e)=='控件位置或可见状态已变化':raise ImagesPending(str(e)) from e
                raise
            tab=panel.crop((0,0,panel.width,off)); body=panel.crop((0,off,panel.width,panel.height))
            tabs,rows=retry_header(tab,body,ocr(tab),ocr(body),[n['automation_id'] for n in sales],ocr,expected_product_id)
            state,product_id=current_detail_state(tabs,rows,[n['automation_id'] for n in sales],expected_product_id)
            report['detail_identity']={'state':state,'all_tab_ids':tab_ids(tabs),'body_ids':body_ids(rows),'sale_ids':[n['automation_id'] for n in sales]}
            if state=='id_mismatch':
                raise RuntimeError('商品编号已变化或不一致，停止图片操作')
            if state!='verified':raise ImagesPending('等待详情编号核对：'+state)
            verify_sale_ids([n['automation_id'] for n in sales],product_id)
            detail=ready_unique(nodes,product_id,'ZYing.Detail.Sale')
            if not g.IsChild(p['hwnd'],detail['hwnd']):raise RuntimeError('商品详情不在已验证面板中')
            epic=ready_unique([n for n in nodes if g.IsChild(detail['hwnd'],n['hwnd'])],'epic','ZYing.UI.EPic')
            if not contained(epic['rect'],s['rect']):raise ImagesPending('图片区域尚未完全显示；若超时请检查详情滚动位置')
            photos=sorted([n for n in nodes if n['type']=='ZYing.UI.EImage' and n['parent']==epic['hwnd'] and n['visible'] and n['enabled'] and contained(n['rect'],epic['rect'])],key=lambda n:(n['rect'][1],n['rect'][0]))
            if len(photos)<2:raise ImagesPending('等待原图及上传框')
            records=[];captures=[]
            for n in photos:
                im=grab(n);captures.append(im);records.append({**n,**classify(im,ref)})
            report['slots']=records
            if not structurally_ready_slots(records):raise ImagesPending('等待全部缩略图及末尾上传框稳定')
            if is_hung(root):raise ImagesPending('智赢暂时无响应')
            guard()
            return (product_id,slot_signature(epic,photos,captures)),(product_id,epic,photos,captures,records)
        def on_wait(item):
            report['wait_checks'].append(item);publish('wait_image_region')
            print('图片区域检测：',item['state'],flush=True)
        report['wait_policy']={'image_region_seconds':90,'menu_seconds':30,'clipboard_seconds':60,'stable_checks':2,'no_repeat_click':True}
        product_id,epic,photos,captures,records=wait_images(probe_images,guard,on_wait)
        report.update(product_id=product_id,epic=epic,slots=records,visible_image_candidates=len(records)-1)
        report['steps'].extend(['当前商品编号和详情控件核实','已定位原始图片候选'])
        grab(epic).save(DATA/'task03abc_epic.png')
        publish('image_region_verified')
        # The large preview is transient. Right-click the original thumbnail instead.
        target=photos[0]; h=target['hwnd']; original=captures[0]
        original.save(DATA/'task03abc_target.png')
        l,t,r,b=target['rect']; pt=((l+r)//2,(t+b)//2)
        # Do not linger over a thumbnail: this ERP shows a large preview on
        # hover. Retry *only* positioning and identity verification; never
        # repeat a right-click/menu dispatch.
        def park_thumbnail(reason):
            state=park(reason)
            if state in ('no_exposed_caption_point','caption_geometry_unavailable'):
                try:state=parking.park_after_slots(epic,photos,reason)
                finally:report['hover_diagnostics']=parking.snapshot()
            if state=='pointer_moved_again':raise RuntimeError('鼠标位置被更改，停止原图操作')
        for attempt in range(3):
            park_thumbnail('prepare_original_thumbnail')
            guard()
            verify_sale_ids([n['automation_id'] for n in scan(root) if n['type']=='ZYing.Detail.Sale' and n['visible'] and n['enabled']],product_id)
            if g.GetParent(h)!=epic['hwnd'] or g.GetWindowRect(h)!=tuple(target['rect']):
                raise RuntimeError('原始图槽位置或父控件已变化')
            try:
                check(h,pt)
                if not thumbnail_same_with_hover_overlay(original,grab(target)):
                    raise ImagesPending('缩略图中心内容还未恢复')
                prior=set(same_tops())
                # Verify ownership after moving; no deliberate hover delay.
                mouse.move(coords=pt);check(h,pt)
                if not thumbnail_same_with_hover_overlay(original,grab(target)):
                    raise ImagesPending('悬浮大图影响原缩略图识别')
                guard();verify_sale_ids([n['automation_id'] for n in scan(root) if n['type']=='ZYing.Detail.Sale' and n['visible'] and n['enabled']],product_id);check(h,pt)
                if g.GetParent(h)!=epic['hwnd'] or g.GetWindowRect(h)!=tuple(target['rect']):
                    raise RuntimeError('原始图槽位置或父控件已变化')
                break
            except ImagesPending as e:
                report.setdefault('hover_preflight_retries',[]).append(str(e))
                park_thumbnail('thumbnail_preview_obstructed')
                if attempt==2:raise RuntimeError('悬浮大图仍遮挡原缩略图；未右键，请移开鼠标后恢复') from e
                time.sleep(.35)
        publish('right_click_once'); guard(); check(h,pt)
        mouse.click(button='right',coords=pt)
        report['right_click_point']=list(pt); report['steps'].append('已直接右键首张原始缩略图')
        # Inspect newly visible popup windows only. Never select a large image popup or shadow.
        deadline=time.monotonic()+30; menus=[]; menu_attempt=0
        publish('wait_copy_menu')
        while time.monotonic()<deadline:
            if not pause(deadline,menu_attempt):break
            menu_attempt+=1; menus=[]
            if pid(g.GetForegroundWindow())!=process: raise RuntimeError('右键后前台不属于智赢')
            for wh in same_tops():
                if wh in prior or wh==root or g.GetClassName(wh)=='SysShadow': continue
                try: n=node(wh)
                except Exception:
                    n={'hwnd':wh,'class':g.GetClassName(wh),'type':'','visible':bool(g.IsWindowVisible(wh)),'enabled':bool(g.IsWindowEnabled(wh)),'rect':list(g.GetWindowRect(wh))}
                if not menu_geometry(n,pt): continue
                if any(c['type']=='ZYing.UI.EImage' and c['visible'] for c in scan(wh)): continue
                menus.append(n)
            if menus: break
        report['menu_candidates']=menus
        report['menu_windows']=snapshot()
        if len(menus)!=1:
            report['status']='right_clicked_menu_unverified'; return
        menu=menus[0]; mh=menu['hwnd']; ml,mt,mr,mb=menu['rect']
        def menu_grab():
            if not g.IsWindow(mh) or tuple(g.GetWindowRect(mh))!=tuple(menu['rect']): raise RuntimeError('菜单已变化')
            check(mh,((ml+mr)//2,(mt+mb)//2))
            return ImageGrab.grab(bbox=(ml,mt,mr,mb),all_screens=True).convert('RGB')
        mi=menu_grab(); mi.save(DATA/'task03abc_menu.png')
        rows=ocr(mi); report['menu_ocr']=rows; report['copy_option']=exact_copy(rows)
        cp=copy_point(rows,menu['rect'])
        if cp is None:
            report['status']='menu_observed_copy_unverified'; return
        # Clicking a verified menu entry is a new explicit test stage. Verify after hover too.
        report['status']='copy_menu_option_observed'
        check(mh,cp); mouse.move(coords=cp); time.sleep(.15); check(mh,cp)
        rows2=ocr(menu_grab()); report['menu_ocr_after_hover']=rows2
        cp2=copy_point(rows2,menu['rect'])
        if cp2 is None or max(abs(cp[i]-cp2[i]) for i in (0,1))>5:
            raise RuntimeError('移动至菜单后全部复制选项不再可靠，未点击')
        seq=ctypes.windll.user32.GetClipboardSequenceNumber
        seq.restype=ctypes.c_uint
        publish('copy_click_once'); check(mh,cp2)
        old=seq(); report['clipboard_sequence_before']=old
        mouse.click(button='left',coords=cp2)
        report['steps'].append('已点击唯一确认的全部复制选项')
        report['copy_click_point']=list(cp2)
        report['clipboard_wait_checks']=[]
        publish('wait_clipboard')
        def copy_guard():
            if not g.IsWindow(root) or pid(root)!=process or pid(g.GetForegroundWindow())!=process:raise RuntimeError('等待复制时窗口身份或前台发生变化')
        def read_clipboard():
            new=seq()
            if new==old:raise ImagesPending('等待剪贴板序列变化')
            report.setdefault('clipboard_sequence_first_change',new)
            try:cb.OpenClipboard()
            except Exception as e:raise ImagesPending('剪贴板暂时被占用') from e
            try:
                if seq()!=new:raise ImagesPending('剪贴板仍在更新')
                from task03e import clipboard_owner
                owner=clipboard_owner(cb)
                if owner and pid(owner)!=process:return {'foreign_owner':True}
                if not owner:raise ImagesPending('等待剪贴板来源')
                formats=[];count=None;f=0
                while True:
                    f=cb.EnumClipboardFormats(f)
                    if not f:break
                    try:name=cb.GetClipboardFormatName(f) if f>=0xC000 else {2:'CF_BITMAP',8:'CF_DIB',15:'CF_HDROP',17:'CF_DIBV5',13:'CF_UNICODETEXT'}.get(f,str(f))
                    except Exception:name=str(f)
                    formats.append({'id':f,'name':name})
                if cb.IsClipboardFormatAvailable(win32con.CF_HDROP):
                    try:paths=cb.GetClipboardData(win32con.CF_HDROP)
                    except Exception as e:raise ImagesPending('等待文件列表可读取') from e
                    count=len(paths) if isinstance(paths,(tuple,list)) else None
            finally:cb.CloseClipboard()
            if seq()!=new:raise ImagesPending('剪贴板仍在更新')
            return {'sequence':new,'owner_matches':True,'formats':formats,'count':count}
        def clipboard_progress(item):
            report['clipboard_wait_checks'].append(item);publish('wait_clipboard')
        sample=wait_clipboard(read_clipboard,copy_guard,old,report['visible_image_candidates'],clipboard_progress)
        final_seq=seq()
        if final_seq!=sample['sequence']:raise RuntimeError('剪贴板在确认后发生变化')
        report.update(clipboard_sequence_after=sample['sequence'],clipboard_sequence_final=final_seq,clipboard_owner_matches=sample['owner_matches'],clipboard_formats=sample['formats'],clipboard_file_count=sample['count'])
        report['status']=clipboard_result(old,final_seq,sample['owner_matches'],sample['formats'],sample['count'],report['visible_image_candidates'])
        if report['status']=='clipboard_file_count_matched':
            report['slots']=confirm_copied_slots(records)
            report['native_slot_fallback_count']=sum(r.get('original_visual_state')=='uncertain' for r in report['slots'])
    except Exception as e:
        report.update(status='stopped',error=str(e))
        try:
            if pid(g.GetForegroundWindow())==process:
                ImageGrab.grab(bbox=tuple(g.GetWindowRect(root)),all_screens=True).save(DATA/'task03abc_after.png')
        except Exception: pass
        raise
    finally:
        if report['status'] in ('right_clicked_menu_unverified','menu_observed_copy_unverified'):
            try:
                if pid(g.GetForegroundWindow())==process:
                    ImageGrab.grab(bbox=tuple(g.GetWindowRect(root)),all_screens=True).save(DATA/'task03abc_after.png')
            except Exception: pass
        publish('done' if report['status']=='clipboard_file_count_matched' else 'stopped')
        print('结果：',report['status'],'报告：',DATA/'task03abc_result.json',flush=True)

if __name__=='__main__':
    try: run()
    except Exception as e: print('停止：',e,flush=True); sys.exit(1)
