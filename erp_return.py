"""Batch handoff of explicitly selected generated images to ZYing's native add dialog.
No AI-site extraction, original deletion, save or publication. Windows dispatch is
separate from operator confirmation of actual added images.
"""
import os, sys, time, tempfile, shutil, re
from pathlib import Path
from core import write_json, read_config, norm
from image_stage import load_job, read, require, read_limited, decode_image, FORMATS, JobLock, now, StageError
from draft_flow import status, identity
ROOT=Path(__file__).resolve().parent
REPORT='erp_return_result.json'

def folder(ctx):return ctx['job']/'erp_return'
def record(ctx):return folder(ctx)/'return.json'
def publish(ctx,r):
    r={**r,'updated_at':now()};write_json(record(ctx),r);write_json(ctx['root']/'data'/REPORT,r);return r

def current(ctx):
    st=status(ctx)
    require(st.get('manual_submission_confirmed') or st.get('return_authorized'),'请先完成修图任务并选择本批精修结果。')
    if not record(ctx).exists():return None
    require(folder(ctx).resolve()==folder(ctx),'回传目录链接异常。')
    r=read(record(ctx));identity(ctx,r);return r

def prepare(ctx,paths):
    with JobLock(ctx):
        require(current(ctx) is None,'该任务已有回传批次，请继续原批次，勿重复导入。')
        require(len(paths)==ctx['count'],'精修图片数量必须与当前原图数量一致。')
        require(not folder(ctx).exists(),'已有回传目录，请检查报告。')
        seen={f['sha256'] for f in ctx['files']}; rows=[]
        tmp=Path(tempfile.mkdtemp(prefix='.erp-return-',dir=ctx['job']))
        try:
            for i,p in enumerate(paths,1):
                p=Path(p);raw=read_limited(p);meta=decode_image(raw)
                require(meta['sha256'] not in seen,'选中的图片包含原图或重复图片。');seen.add(meta['sha256'])
                require(meta['format'] in ('JPEG','PNG','WEBP','BMP'),'请选择 JPG、PNG、WEBP 或 BMP 格式。')
                name=f'{i:03d}'+FORMATS[meta['format']];(tmp/name).write_bytes(raw)
                rows.append({'filename':name,'source_name':p.name,**meta})
            r={'version':'V0.15','stage':'erp_return','job_id':ctx['job'].name,'product_id':ctx['product_id'],'platform':ctx['platform'],'count':ctx['count'],'files':rows,'status':'prepared','upload_dispatched':False,'operator_added_confirmed':False,'erp_modified':False,'quality_verified':False,'originals_deleted':False,'save_clicked':False,'updated_at':now()}
            write_json(tmp/'return.json',r);tmp.rename(folder(ctx));return publish(ctx,r)
        finally:
            if tmp.exists():shutil.rmtree(tmp)

def checked_paths(ctx,r):
    identity(ctx,r);require(folder(ctx).resolve()==folder(ctx),'回传目录异常。')
    rows=r['files'];require(len(rows)==ctx['count'],'批次数量不一致。');out=[];seen={f['sha256'] for f in ctx['files']}
    for i,item in enumerate(rows,1):
        require(item.get('format') in ('JPEG','PNG','WEBP','BMP'),'格式不支持。')
        name=f'{i:03d}'+FORMATS[item['format']];require(item['filename']==name,'文件名异常。')
        p=folder(ctx)/name;actual=decode_image(read_limited(p));require(all(item.get(k)==v for k,v in actual.items()) and actual['sha256'] not in seen,'回传文件被修改或重复。');seen.add(actual['sha256']);out.append(p)
    return out

def filename_text(paths):
    require(all('"' not in str(p) and '\n' not in str(p) and '\r' not in str(p) for p in paths),'文件路径包含不支持的字符。')
    return ' '.join('"'+str(p)+'"' for p in paths)

def unique_target(nodes,product):
    sales=[n for n in nodes if n['type']=='ZYing.Detail.Sale' and n['visible']]
    require(len(sales)==1 and sales[0]['aid']==product,'智赢当前商品不匹配或详情不唯一。请打开商品 '+product)
    pics=[n for n in nodes if n['type']=='ZYing.UI.EPic' and n['aid']=='epic' and n['visible'] and n.get('sale_child')]
    require(len(pics)==1,'未找到当前商品唯一的主图区域 epic。');return sales[0],pics[0]

def open_label(text):
    # Accept the actual Open label and its ordinary localized keyboard shortcut.
    label=str(text).replace('&','').strip().replace('（','(').replace('）',')')
    return bool(re.fullmatch(r'(?:打开|Open)(?:\s*\(O\))?(?:\.\.\.|…)?',label,re.IGNORECASE))

def select_dialog(nodes):
    # Windows Explorer-style file dialogs may assign edt1/filename combo ID 1148
    # to the nested Edit itself. Never accept an unassociated search/address Edit.
    edits=[n for n in nodes if n['class']=='Edit' and n['visible'] and n['enabled'] and n['id'] in (1152,1001,1148) and n.get('filename_parent')]
    buttons=[n for n in nodes if n['class']=='Button' and n['visible'] and n['enabled'] and n['id']==1 and open_label(n.get('text',''))]
    require(len(edits)==len(buttons)==1,'添加图片窗口不是已支持的标准多文件打开窗口。未点击打开。');return edits[0],buttons[0]

def can_reuse_dialog(r,hwnd,pid,count):
    return (r.get('status')=='stopped_before_dispatch' and r.get('upload_dispatched') is False
            and r.get('target_hwnd')==hwnd and r.get('target_pid')==pid
            and bool(r.get('dialog_hwnd')) and r.get('add_slot_clicked') is True
            and r.get('before_image_count')==count and r.get('before_orange_count')==0)

class ReturnFocusLost(StageError):
    """Target identity is intact, but the ERP is not the foreground window."""

def retry_return_preclick(action,identity_check,restore,may_retry,record,*,attempts=2,sleep=time.sleep):
    """Retry read-only target inspection after focus loss, before any click.

    Every attempt discards the old samples. No file-dialog, upload or submit
    action may be replayed through this helper.
    """
    n=0
    while True:
        try:return action()
        except ReturnFocusLost:
            require(may_retry(),'已经记录添加或上传动作，不能自动重复。')
            identity_check()
            require(n<attempts,'智赢窗口反复失焦；未点击添加图片，请保持原商品窗口在前台。')
            n+=1;event={'attempt':n,'reason':'preclick_foreground_lost','restored':False}
            record(event);sleep(.3)
            restore(event)
            identity_check();event['restored']=True;record(event)

def replace_filename(edit, text, guard):
    """Only called after exact owned dialog and Edit identity checks."""
    guard();had_text=bool(edit.window_text().strip())
    edit.set_edit_text(text);guard()
    require(edit.window_text()==text,'文件路径填写未完整核实。')
    return had_text

def confirm_added(ctx,actual):
    with JobLock(ctx):
        r=current(ctx);require(r and r['status'] in ('dispatch_intent','dispatched_unverified','existing_additions_observed','addition_count_observed'),'尚无回传执行记录。')
        require(type(actual) is int and actual==ctx['count'],'实际新增图片数量不一致，停止。')
        return publish(ctx,{**r,'status':'added_confirmed_by_operator','operator_added_confirmed':True,'operator_added_count':actual,'erp_modified':True,'save_clicked':False})

def orange_border(image):
    """Visual candidate only: require long orange lines on both sides and at least one horizontal edge."""
    import numpy as np
    a=np.asarray(image.convert('RGB'),dtype='int16'); r,g,b=a[:,:,0],a[:,:,1],a[:,:,2]
    m=(r>160)&(r-g>25)&(g-b>20)
    if min(m.shape)<30:return False
    return bool(min(m[:,:7].mean(axis=0).max(),m[:,-7:].mean(axis=0).max())>=.75 and max(m[:7,:].mean(axis=1).max(),m[-7:,:].mean(axis=1).max())>=.75)


def assess_slots(rows, expected):
    """Never click an image or special white-background/scene slot."""
    require(len(rows)>=2 and rows[-1]['state']=='placeholder' and rows[-1]['reference_difference']<4 and not rows[-1]['orange_border'] and all(n['state']=='image_candidate' for n in rows[:-1]),'主图区域尚未稳定或末尾加号不明确。')
    photos=rows[:-1]; count=len(photos); orange=sum(bool(n['orange_border']) for n in photos)
    if count==expected and orange==0:return 'ready_to_add'
    if count==2*expected and not any(n['orange_border'] for n in photos[:expected]) and all(n['orange_border'] for n in photos[expected:]):return 'addition_count_observed'
    return 'count_or_markers_mismatch'

def optional_invoke(desk,hwnd,expected_pid):
    """Inspect an exact UIA control without triggering it; no input is sent."""
    try:
        wrapper=desk.window(handle=hwnd).wrapper_object();info=wrapper.element_info
        if int(info.handle)!=hwnd or int(info.process_id)!=expected_pid:return None
        invoke=wrapper.iface_invoke
        callback=getattr(invoke,'Invoke',None)
        return callback if callable(callback) else None
    except Exception:
        # Lack of InvokePattern is common for a custom image control. This
        # read-only probe has not dispatched an action, so mouse fallback is safe.
        return None

def dispatch_add_slot(invoke,mouse_click,point):
    """Exactly one dispatch; an uncertain Invoke is never followed by a click."""
    if invoke is not None:invoke()
    else:mouse_click(coords=point)

def native_control_rows(rows,expected):
    """Fallback: use exact native slot layout and state of the add slot.

    Does not claim that current originals match the archived source files.
    The caller must separately verify product, container, bound archive,
    download files, stable native geometry and action-intent history.
    """
    require(type(expected) is int and 1<=expected<=20,'原图数量异常。')
    require(len(rows) in (expected+1,2*expected+1),'主图控件数量不匹配。')
    handles=[row.get('hwnd') for row in rows]
    require(all(type(h) is int and h>0 for h in handles) and len(set(handles))==len(handles),'图片控件不唯一。')
    rects=[row.get('rect') for row in rows]
    require(all(isinstance(x,(list,tuple)) and len(x)==4 and x[0]<x[2] and x[1]<x[3] for x in rects),'图片控件位置异常。')
    require(all(not (max(a[0],b[0])<min(a[2],b[2]) and max(a[1],b[1])<min(a[3],b[3]))
                for i,a in enumerate(rects) for b in rects[i+1:]),'图片控件位置重叠。')
    require(all((rects[i][1],rects[i][0])<=(rects[i+1][1],rects[i+1][0]) for i in range(len(rects)-1)),
            '图片控件顺序不稳定。')
    plus=rows[-1]
    require(plus.get('state')=='placeholder' and plus.get('reference_difference',999)<4 and plus.get('orange_border') is False,
            '末尾添加图片控件无法确认。')
    require(all(row.get('state') in ('image_candidate','uncertain') for row in rows[:-1]),'中间图片控件尚未就绪。')
    require(all(row.get('orange_border') is False for row in rows[:expected]),'原图区存在新增标记，未确认来源。')
    if len(rows)==2*expected+1:
        require(all(row.get('orange_border') is True for row in rows[expected:-1]),'新增图片区未完整显示标记。')
    fixed=[]
    for row in rows[:-1]:
        fixed.append({**row,'original_visual_state':row.get('state'),'state':'image_candidate',
                      'candidate_basis':'native_control_layout_and_count','image_content_verified':False})
    return fixed+[dict(plus)]

def run_windows(root=ROOT,expected_job=None):
    require(os.name=='nt','仅支持 Windows。')
    import psutil, win32gui as g, win32process as wp
    from pywinauto import Desktop
    from task02b import attr
    from task03_focus import activate
    from adaptive_wait import is_hung
    import win32con, ctypes
    from pywinauto import mouse, keyboard
    from PIL import Image, ImageGrab
    from task03abc import classify, contained, slot_signature, ImagesPending, wait_images
    from task03_capture import checked_grab, RegionObstructed
    try:ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:pass
    ctx=load_job(root)
    require(expected_job is None or ctx['job'].name==expected_job,'当前商品任务已变化，未添加图片。')
    with JobLock(ctx):
        r=current(ctx);require(r and r['status'] in ('prepared','checking_add_slot','await_dialog','stopped_before_dispatch'),'已有上传尝试，禁止自动重复。')
        paths=checked_paths(ctx,r);text=filename_text(paths)
        desk=Desktop(backend='win32');exe=read_config(Path(root)/'data'/'config.json')['exe'];require(exe,'智赢路径未设置。')
        def pid(h):return wp.GetWindowThreadProcessId(h)[1]
        def tops():
            hs=[];g.EnumWindows(lambda h,_:hs.append(h) or True,None);return [h for h in hs if g.IsWindowVisible(h)]
        def kids(h):
            hs=[];g.EnumChildWindows(h,lambda c,_:hs.append(c) or True,None);return hs
        def wrap(h):return desk.window(handle=h).wrapper_object()
        roots=[]
        for h in tops():
            if g.GetWindowText(h)=='分销系统':
                try:
                    if norm(psutil.Process(pid(h)).exe())==norm(exe):roots.append(h)
                except Exception:pass
        require(len(roots)==1,'无法唯一定位指定智赢主窗口。');hwnd=roots[0];process=pid(hwnd)
        def guard_root():
            require(g.IsWindow(hwnd) and pid(hwnd)==process and norm(psutil.Process(process).exe())==norm(exe),'智赢窗口身份变化。')
            nodes=[];sale_handles=[]
            for h in kids(hwnd):
                if not g.IsWindowVisible(h):continue
                try:
                    inf=wrap(h).element_info;typ=attr(inf,'control_type');aid=attr(inf,'automation_id')
                    if typ=='ZYing.Detail.Sale':sale_handles.append(h)
                    if typ in ('ZYing.Detail.Sale','ZYing.UI.EPic'):nodes.append({'hwnd':h,'type':typ,'aid':aid,'visible':True})
                except Exception:continue
            for n in nodes:n['sale_child']=any(g.IsChild(s,n['hwnd']) for s in sale_handles)
            return unique_target(nodes,ctx['product_id'])
        def foreground_guard():
            require(g.IsWindow(hwnd) and pid(hwnd)==process,'原智赢窗口身份已变化，未点击。')
            require(g.IsWindowEnabled(hwnd),'智赢存在弹窗，请先检查；未点击。')
            if g.GetForegroundWindow()!=hwnd:raise ReturnFocusLost('智赢主窗口不在前台，未点击。')
        from erp_hover import HoverParking
        parking=HoverParking(g,hwnd,foreground_guard)
        with Image.open(ROOT/'empty_slot_reference.png') as im:ref=im.convert('RGB')
        def sample_slots():
            foreground_guard()
            if is_hung(hwnd):raise ImagesPending('智赢暂时无响应')
            try:parking.park('read_return_slots')
            finally:r['hover_diagnostics']=parking.snapshot()
            sale,epic=guard_root();eh=epic['hwnd'];er=list(g.GetWindowRect(eh))
            photos=[]
            for h in kids(eh):
                if g.GetParent(h)!=eh or not g.IsWindowVisible(h) or not g.IsWindowEnabled(h):continue
                try:typ=attr(wrap(h).element_info,'control_type')
                except Exception:continue
                if typ=='ZYing.UI.EImage':
                    nr=list(g.GetWindowRect(h))
                    if not contained(nr,er):raise ImagesPending('图片区域未完全显示')
                    photos.append({'hwnd':h,'rect':nr})
            photos.sort(key=lambda n:(n['rect'][1],n['rect'][0]))
            if len(photos)<2:raise ImagesPending('等待原图和相机加号')
            rows=[];captures=[]
            for n in photos:
                try:im=checked_grab(g,n,n['rect'],foreground_guard,lambda b:ImageGrab.grab(bbox=b,all_screens=True),{},'erp_slot',attempts=1)
                except RegionObstructed as e:raise ImagesPending('图片区域被遮挡') from e
                captures.append(im);rows.append({**n,**classify(im,ref),'orange_border':orange_border(im)})
            raw_rows=[dict(row) for row in rows];native_mode=False
            # Product identity, owned controls and a bound archive are the
            # primary evidence. Product pixels need not match old thumbnails.
            # Only the unnamed terminal add icon and orange UI markers still
            # need visual checks. This is not image-content verification.
            try:
                from original_slot_baseline import read_baseline
                baseline,_=read_baseline(ctx,r.get('original_baseline_sha256'))
                rows=native_control_rows(raw_rows,ctx['count']);state=assess_slots(rows,ctx['count'])
                r.update(original_baseline_sha256=baseline,native_slot_fallback=True,
                         original_content_verified=False,slot_identity_basis='native_controls_and_bound_archive')
                native_mode=True
            except Exception as native_error:
                r['native_slot_error']=str(native_error)[:250]
                # Keep the preexisting visual path for original photos with
                # ambiguous native/orange state; never weaken its old checks.
                rows=[dict(row) for row in raw_rows]
                if any(n['orange_border'] or n['state']=='uncertain' for n in rows[:ctx['count']]):
                    try:
                        from original_slot_baseline import normalize_original_rows
                        rows,baseline=normalize_original_rows(ctx,rows,captures,r.get('original_baseline_sha256'))
                        r['original_baseline_sha256']=baseline
                    except Exception as e:r['original_baseline_error']=str(e)[:250]
                try:state=assess_slots(rows,ctx['count'])
                except Exception as visual_error:raise ImagesPending(str(visual_error)) from visual_error
            if native_mode:signature=(eh,tuple(er),tuple((n['hwnd'],tuple(n['rect'])) for n in photos))
            else:signature=slot_signature({'hwnd':eh,'rect':er},photos,captures)
            return (signature,state), (state,rows,eh)
        def stable_slots(timeout):
            try:return wait_images(sample_slots,foreground_guard,lambda entry:None,timeout=timeout)
            except RuntimeError as e:
                if str(e).startswith('图片区域等待超时'):
                    raise StageError('等待智赢主图控件稳定超时；未点击添加图片。') from e
                raise
        def owned(h):
            # Only an actual owner chain ending at our verified main window.
            seen=set()
            while h and h not in seen:
                if h==hwnd:return True
                seen.add(h);h=g.GetWindow(h,win32con.GW_OWNER)
            return False
        try:
            guard_root()
            dlg=None
            if not g.IsWindowEnabled(hwnd):
                # Resume only the exact previously recorded file dialog, never an
                # arbitrary same-title popup or a dialog from a different product.
                d=r.get('dialog_hwnd')
                require(can_reuse_dialog(r,hwnd,process,ctx['count']) and d and g.IsWindow(d)
                        and g.IsWindowVisible(d) and g.IsWindowEnabled(d) and pid(d)==process
                        and owned(d) and g.GetClassName(d)=='#32770'
                        and g.GetWindowText(d).strip() in ('打开','Open','选择图片','添加图片','选择文件','打开文件','选择本地图片','选择图像'),
                        '智赢存在其他弹窗或上次窗口已变化；未操作。')
                activation={};activate(d,g,lambda h:wrap(h).restore(),lambda h:wrap(h).set_focus(),activation)
                require(g.GetForegroundWindow()==d,'上次文件窗口未能切到前台。')
                dlg=d;r=publish(ctx,{**r,'version':'V0.15','status':'await_dialog','error':'','reused_previous_dialog':True,'dialog_activation':activation})
            else:
                require(not any(r.get(k) for k in ('add_slot_click_intent','add_slot_clicked','dialog_hwnd','filename_verified','upload_dispatched')),
                        '上次添加图片的动作结果未核实；未再次点击，请检查智赢。')
                r=publish(ctx,{**r,'version':'V0.15','status':'checking_add_slot','error':'','target_hwnd':hwnd,'target_pid':process})
                activation={};activate(hwnd,g,lambda h:wrap(h).restore(),lambda h:wrap(h).set_focus(),activation)
                r=publish(ctx,{**r,'activation':activation})
                def inspect_add_target():
                    nonlocal r
                    state,rows,eh=stable_slots(45)
                    r=publish(ctx,{**r,'before_slots':rows,'before_image_count':len(rows)-1,'before_orange_count':sum(n['orange_border'] for n in rows[:-1])})
                    if state=='addition_count_observed':return {'state':state}
                    require(state=='ready_to_add','主图数量或橙框状态与原始任务不符；为防重复添加已停止。')
                    old_tops=set(tops());slot=rows[-1];h=slot['hwnd'];l,t,rr,b=slot['rect'];point=((l+rr)//2,(t+b)//2)
                    # Revalidate using fresh stable frames after any focus loss.
                    state2,rows2,eh2=stable_slots(15)
                    require(state2==state and eh2==eh and rows2[-1]['hwnd']==h and rows2[-1]['rect']==slot['rect'],'添加位置变化，未点击。')
                    foreground_guard();guard_root();require(g.IsWindow(h) and g.GetParent(h)==eh and g.GetWindowRect(h)==tuple(slot['rect']) and g.WindowFromPoint(point)==h,'相机加号被遮挡或位置变化。')
                    return {'state':state,'old_tops':old_tops,'slot':slot,'h':h,'point':point,'eh':eh}
                def verify_target_for_restore():
                    guard_root();require(g.IsWindowEnabled(hwnd),'智赢存在弹窗，请先检查；未点击。')
                def may_restore():
                    return not any(r.get(k) for k in ('add_slot_click_intent','add_slot_clicked','dialog_hwnd','filename_verified','upload_dispatched'))
                def restore_original(event):
                    activate(hwnd,g,lambda h:wrap(h).restore(),lambda h:wrap(h).set_focus(),event)
                def report_focus(event):
                    nonlocal r
                    events=list(r.get('preclick_focus_events') or [])
                    if events and events[-1].get('attempt')==event['attempt']:events[-1]=dict(event)
                    else:events.append(dict(event))
                    r=publish(ctx,{**r,'preclick_focus_events':events})
                target=retry_return_preclick(inspect_add_target,verify_target_for_restore,restore_original,may_restore,report_focus)
                if target['state']=='addition_count_observed':
                    return publish(ctx,{**r,'status':'existing_additions_observed','observed_added_count':ctx['count'],'error':'检测到已有等量橙框新图，未再点击；请人工确认确属本批。'})
                old_tops=target['old_tops'];slot=target['slot'];h=target['h'];point=target['point'];eh=target['eh']
                # Prefer a control-provided InvokePattern when the exact HWND
                # and PID expose one. The probe itself never clicks.
                invoke=optional_invoke(Desktop(backend='uia'),h,process)
                method='uia_invoke' if invoke is not None else 'native_control_mouse'
                r=publish(ctx,{**r,'status':'await_dialog','add_slot_hwnd':h,'add_click_point':list(point),'add_click_method':method,'add_slot_click_intent':True})
                foreground_guard();guard_root();require(g.IsWindow(h) and g.GetParent(h)==eh and g.GetWindowRect(h)==tuple(slot['rect']) and g.WindowFromPoint(point)==h,'相机加号被遮挡或位置变化。')
                dispatch_add_slot(invoke,mouse.click,point)
                # If Invoke throws, the outcome may be uncertain. Never fall
                # back to a second mouse click after an attempted invocation.
                r=publish(ctx,{**r,'add_slot_clicked':True})
                deadline=time.monotonic()+90;dlg=None;observed=[]
                while time.monotonic()<deadline:
                    h=g.GetForegroundWindow()
                    if h and g.IsWindow(h) and pid(h)==process and owned(h) and h not in old_tops:
                        info={'hwnd':h,'class':g.GetClassName(h),'title':g.GetWindowText(h)[:100]}
                        if info not in observed:observed.append(info);r=publish(ctx,{**r,'observed_dialogs':observed})
                        if info['class']=='#32770':
                            title=info['title'].strip()
                            if title in ('打开','Open','选择图片','添加图片','选择文件','打开文件','选择本地图片','选择图像'):
                                dlg=h;break
                            # A newly created, owned common file dialog may have a custom title.
                            ids={g.GetDlgCtrlID(c) for c in kids(h) if g.IsWindowVisible(c)}
                            if 1 in ids and 2 in ids and 1136 in ids and (1148 in ids or 1152 in ids):dlg=h;break
                    time.sleep(.25)
            require(dlg,'未识别智赢添加图片窗口；已尝试一次相机加号，未点击打开。请发送报告。')
            require(not is_hung(dlg),'文件窗口无响应。')
            guard_root()
            def guard_dialog():
                require(g.IsWindow(dlg) and g.GetForegroundWindow()==dlg and pid(dlg)==process and owned(dlg),'添加图片窗口已变化。')
            def dialog_nodes():
                guard_dialog();nodes=[]
                for h in kids(dlg):
                    cls=g.GetClassName(h);cid=g.GetDlgCtrlID(h);parent=g.GetParent(h);anc=set()
                    while parent and parent!=dlg and parent not in anc:
                        anc.add(parent);parent=g.GetParent(parent)
                    # A nested Edit with ID 1148 must still be inside the filename combo.
                    fp=(cid==1152 or any(g.GetDlgCtrlID(a)==1148 and g.GetClassName(a) in ('ComboBox','ComboBoxEx32') for a in anc))
                    ap=any(g.GetClassName(a)=='Address Band Root' for a in anc)
                    nodes.append({'hwnd':h,'class':cls,'id':cid,'visible':bool(g.IsWindowVisible(h)),'enabled':bool(g.IsWindowEnabled(h)),'filename_parent':fp,'address_parent':ap,'text':g.GetWindowText(h) if cls=='Button' else ''})
                return nodes
            # Controls may appear a little after the owned dialog becomes foreground.
            # Do not click anything during these probes.
            deadline=time.monotonic()+8;attempt=0
            while True:
                nodes=dialog_nodes();attempt+=1
                r=publish(ctx,{**r,'dialog_probe_attempts':attempt,'dialog_controls':[ {k:v for k,v in n.items() if k!='text' or (n['class']=='Button' and n['id'] in (1,2))} for n in nodes[:120]]})
                try:edit,button=select_dialog(nodes);break
                except Exception:
                    if time.monotonic()>=deadline:raise
                    time.sleep(.25)
            r=publish(ctx,{**r,'dialog_hwnd':dlg,'filename_control_id':edit['id'],'open_button_id':button['id']})
            guard_dialog()
            def guard_filename():
                guard_dialog();guard_root()
                require(g.IsWindow(edit['hwnd']) and g.IsChild(dlg,edit['hwnd']) and g.IsWindowEnabled(edit['hwnd']) and g.IsWindowVisible(edit['hwnd']) and g.GetClassName(edit['hwnd'])=='Edit' and g.GetDlgCtrlID(edit['hwnd'])==edit['id'],'文件名控件变化。')
            if len(paths)>1:
                from erp_batch_dialog import BatchDialog
                from ctypes import wintypes
                class GUITHREADINFO(ctypes.Structure):
                    _fields_=[('cbSize',wintypes.DWORD),('flags',wintypes.DWORD),
                              ('hwndActive',wintypes.HWND),('hwndFocus',wintypes.HWND),('hwndCapture',wintypes.HWND),
                              ('hwndMenuOwner',wintypes.HWND),('hwndMoveSize',wintypes.HWND),('hwndCaret',wintypes.HWND),
                              ('rcCaret',wintypes.RECT)]
                def focus_hwnd():
                    guard_dialog();info=GUITHREADINFO();info.cbSize=ctypes.sizeof(info)
                    fn=ctypes.windll.user32.GetGUIThreadInfo
                    fn.argtypes=[wintypes.DWORD,ctypes.POINTER(GUITHREADINFO)];fn.restype=wintypes.BOOL
                    require(fn(wp.GetWindowThreadProcessId(dlg)[0],ctypes.byref(info)),'无法核实文件窗口输入焦点。')
                    return int(info.hwndFocus or 0)
                def batch_guard():
                    guard_dialog();guard_root()
                def address_key():
                    batch_guard();keyboard.send_keys('%d')
                def enter_key():
                    batch_guard();keyboard.send_keys('{ENTER}')
                def focus_file(h):
                    guard_filename();require(h==edit['hwnd'],'文件名输入框身份变化。')
                    wrap(h).set_focus();guard_filename()
                    if focus_hwnd()!=h:
                        l,t,rr,b=g.GetWindowRect(h);point=((l+rr)//2,(t+b)//2)
                        require(g.WindowFromPoint(point)==h,'文件名输入框被遮挡。')
                        mouse.click(coords=point);guard_filename()
                def batch_report(fields):
                    nonlocal r
                    r=publish(ctx,{**r,**fields})
                bd=BatchDialog(batch_guard,dialog_nodes,focus_hwnd,address_key,
                               lambda h,t:wrap(h).set_edit_text(t),lambda h:wrap(h).window_text(),
                               enter_key,focus_file,batch_report)
                directory,text,had_text=bd.fill(paths,edit['hwnd'])
                bd.final_check(directory,text,edit['hwnd'])
            else:
                had_text=replace_filename(wrap(edit['hwnd']),text,guard_filename)
            r=publish(ctx,{**r,'previous_filename_replaced':had_text,'filename_verified':True})
            guard_root();guard_dialog();checked_paths(ctx,r)
            r=publish(ctx,{**r,'status':'dispatch_intent','dialog_hwnd':dlg,'filename_verified':True,'erp_modified':None})
            # Intent is durable before actual click, including uncertain crash outcomes.
            guard_dialog();require(g.IsWindow(button['hwnd']) and g.IsWindowEnabled(button['hwnd']) and g.IsChild(dlg,button['hwnd']) and g.GetDlgCtrlID(button['hwnd'])==1,'打开按钮已变化。')
            require(open_label(g.GetWindowText(button['hwnd'])),'打开按钮名称已变化。');guard_filename();require(wrap(edit['hwnd']).window_text()==text,'文件名再次变化。')
            wrap(button['hwnd']).click_input()
            r=publish(ctx,{**r,'status':'dispatched_unverified','upload_dispatched':True,'erp_modified':None})
            # Verify actual change, not merely dispatch. Never retry the upload click.
            deadline=time.monotonic()+90
            while time.monotonic()<deadline:
                if not g.IsWindow(hwnd) or pid(hwnd)!=process:break
                if g.GetForegroundWindow()==hwnd and g.IsWindowEnabled(hwnd) and not is_hung(hwnd):
                    try:state,after,_=sample_slots()[1]
                    except ImagesPending:pass
                    else:
                        if state=='addition_count_observed':
                            time.sleep(.35)
                            try:state2,after2,_=sample_slots()[1]
                            except ImagesPending:pass
                            else:
                                if state2==state and [(n['hwnd'],n['rect'],n['state'],n['orange_border']) for n in after]==[(n['hwnd'],n['rect'],n['state'],n['orange_border']) for n in after2]:
                                    return publish(ctx,{**r,'status':'addition_count_observed','after_slots':after2,'observed_added_count':ctx['count'],'erp_modified':True})
                time.sleep(.5)
            return publish(ctx,{**r,'error':'已点击打开，但尚未观察到完整新增数量；请在智赢确认，不要重复添加。'})
        except Exception as e:
            old=current(ctx) or r
            diagnostics={k:r[k] for k in ('original_baseline_error','native_slot_error','native_slot_fallback','original_content_verified','slot_identity_basis') if k in r}
            return publish(ctx,{**old,**diagnostics,'hover_diagnostics':parking.snapshot(),'status':old['status'] if old['status'] in ('dispatch_intent','dispatched_unverified','addition_count_observed','existing_additions_observed') else 'stopped_before_dispatch','error':str(e)[:400]})

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--job')
    args=parser.parse_args()
    try:run_windows(expected_job=args.job)
    except Exception as e:
        try:
            ctx=load_job(ROOT);require(args.job is None or ctx['job'].name==args.job,'当前商品任务已变化。');r=current(ctx)
            if r and r.get('status') in ('prepared','checking_add_slot','await_dialog','stopped_before_dispatch'):
                write_json(ROOT/'data'/REPORT,{**r,'error':str(e)[:400],'worker_stopped':True,'updated_at':now()})
        except Exception:pass
        print(str(e),file=sys.stderr);sys.exit(2)
