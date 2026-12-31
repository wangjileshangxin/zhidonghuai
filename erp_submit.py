"""Commit verified image additions using the native, product-scoped Submit button.
Never deletes originals, changes fields, publishes to a marketplace or retries a click.
Success is UI-observed, not a claim of a backend receipt.
"""
import hashlib, os, sys, time
from pathlib import Path
from core import write_json, read_config, norm
from image_stage import load_job, read, require, read_limited, JobLock, now, StageError
from draft_flow import identity
from erp_return import current, checked_paths, assess_slots, orange_border, native_control_rows
from return_handoff import automatic_paths
from task03abc import classify, contained
ROOT=Path(__file__).resolve().parent
REPORT='erp_submit_result.json'
VERSION='V0.37B'

class ForegroundPending(StageError):
    pass

def record(ctx):return ctx['job']/'erp_submit.json'
def latest(ctx):
    if not record(ctx).exists():return None
    r=read(record(ctx));identity(ctx,r);return r

def publish(ctx,r):
    r={**r,'updated_at':now()}
    write_json(record(ctx),r);write_json(ctx['root']/'data'/REPORT,r);return r

def verified_addition(ctx):
    r=current(ctx)
    require(r and r.get('status')=='addition_count_observed' and r.get('upload_dispatched') is True
            and r.get('filename_verified') is True and r.get('observed_added_count')==ctx['count']
            and r.get('before_image_count')==ctx['count'] and r.get('before_orange_count')==0
            and r.get('save_clicked') is False,'未核实本批自动添加完整，禁止提交。')
    identity(ctx,r)
    files=checked_paths(ctx,r);download=automatic_paths(ctx)
    require(tuple(hashlib.sha256(read_limited(p)).hexdigest() for p in files)==
            tuple(hashlib.sha256(read_limited(p)).hexdigest() for p in download),'回传图片与本批下载不匹配。')
    require(assess_slots(r.get('after_slots',[]),ctx['count'])=='addition_count_observed','新增图槽报告不符。')
    require(r.get('target_hwnd') and r.get('target_pid'),'原智赢窗口未绑定。')
    return r

def select_controls(nodes,sale,epic):
    """Native control IDs confirmed in the user's real product report."""
    def one(aid,typ):
        found=[n for n in nodes if n.get('aid')==aid and n.get('type')==typ and n.get('sale_child') and n.get('visible') and n.get('enabled')]
        require(len(found)==1,'无法唯一定位 '+aid+'，未提交。')
        n=found[0];require(contained(n['rect'],sale['rect']),'控件不在本商品详情内。');return n
    b=one('btnSubmit1','ZYing.UI.EButton');copy=one('btn复制1','ZYing.UI.EButton');check=one('chk清理重复','ZYing.UI.ECheck')
    l,t,r,d=b['rect'];el,et,er,eb=epic['rect'];cl,ct,cr,cb=copy['rect'];ql,qt,qr,qb=check['rect']
    h=d-t
    require(15<=h<=80 and 35<=r-l<=240 and abs(l-el)<=max(8,h//2) and 0<=t-eb<=h*2
            and 0<=cl-r<=h and abs(ct-t)<=h//3 and ql>cr and abs(qt-t)<=h//3,
            '提交按钮与主图区域/相邻控件位置不一致。')
    return b,check

def unchecked(image):
    """Conservative visual check of the custom ECheck's left-hand empty box."""
    import numpy as np
    from PIL import Image
    if image.height<15 or image.width<image.height:return False
    w=round(image.width*26/image.height)
    a=np.asarray(image.convert('RGB').resize((w,26),Image.Resampling.BILINEAR),dtype=float)
    if w<18:return False
    inner=a[8:19,3:12]
    # White square interior, gray outline: refuse any marked/ambiguous checkbox.
    return bool(inner.mean()>235 and (inner.min(axis=2)<205).mean()<.02
                and (a[6:21,:2].mean(axis=2)<205).mean()>.35
                and (a[5:8,:15].mean(axis=2)<205).mean()>.25
                and (a[19:22,:15].mean(axis=2)<205).mean()>.25)

def thumbnail(image):
    from PIL import Image
    w,h=image.size
    return image.convert('RGB').crop((w//5,h//5,w*4//5,h*4//5)).resize((20,20),Image.Resampling.BILINEAR).tobytes()

def comparable(before,after):
    import numpy as np
    if len(before)!=len(after) or not before:return False
    return all(len(a)==len(b)==1200 and float(np.abs(np.frombuffer(a,dtype=np.uint8).astype(float)-np.frombuffer(b,dtype=np.uint8).astype(float)).mean())<=12 for a,b in zip(before,after))

def match_previous(rows,old):
    """Same window, same native image slots, no intervening edits or substitutions."""
    if len(rows)!=len(old):return False
    for a,b in zip(rows,old):
        if any(a.get(k)!=b.get(k) for k in ('hwnd','rect','state','orange_border')):return False
        if abs(a.get('reference_difference',999)-b.get('reference_difference',-999))>4:return False
        if any(abs(a.get(k,999)-b.get(k,-999))>.04 for k in ('dark_fraction','color_fraction')):return False
    return True

def saved_slots(rows,n):
    return (len(rows)==2*n+1 and rows[-1].get('state')=='placeholder' and rows[-1].get('reference_difference',999)<4
            and all(x.get('state')=='image_candidate' for x in rows[:-1])
            and all(x.get('orange_border') is False for x in rows))

def count_only_result(ctx,old,observed,**extra):
    """User policy: two images per original permits continuation, not proof of saving."""
    n=ctx['count']
    require(type(n) is int and n>0 and type(observed) is int and observed==2*n,'商品图片数量不是原图数量的两倍。')
    require(old.get('submit_intent') is True and old.get('save_clicked') is True,'没有本商品的提交点击记录。')
    return {**old,**extra,'status':'submission_count_accepted','phase':'complete',
            'count_only_policy':'twice_original_count','original_image_count':n,
            'observed_image_count':observed,'count_only_accepted':True,
            'image_content_verified':False,'ui_completion_observed':False,
            'backend_receipt_verified':False,'finished_at':now(),'error':''}

def button_key(b):return b['hwnd'],tuple(b['rect'])

def execute(ctx,adapter_factory,*,clock=time.monotonic,sleep=time.sleep,timeout=180):
    with JobLock(ctx):
        old=latest(ctx)
        if old and old.get('submit_intent') is True:return old
        r={'version':VERSION,'stage':'erp_submit','job_id':ctx['job'].name,'product_id':ctx['product_id'],'platform':ctx['platform'],'count':ctx['count'],
           'status':'checking','submit_intent':False,'save_clicked':False,'originals_deleted':False,'marketplace_publish_clicked':False,'ui_completion_observed':False,'backend_receipt_verified':False}
        r=publish(ctx,r)
        a=None
        def hover():
            parking=getattr(a,'hover_parking',None)
            from erp_hover import HoverParking
            return {'hover_diagnostics':parking.snapshot()} if isinstance(parking,HoverParking) else {}
        try:
            added=verified_addition(ctx);a=adapter_factory(ctx,added)
            prev=a.ready();sleep(.35);cur=a.ready()
            require(prev['target']==cur['target'] and button_key(prev['button'])==button_key(cur['button'])
                    and prev['rows']==cur['rows'] and prev['thumbs']==cur['thumbs']
                    and match_previous(cur['rows'],added['after_slots']),
                    '新增图片或提交按钮发生变化，未提交。')
            # Re-read file/identity evidence before durable intent.
            verified_addition(ctx)
            r=publish(ctx,{**r,**hover(),'before_slots':cur['rows'],'submit_button':cur['button'],'target':cur['target'],'status':'submit_intent_recorded','submit_intent':True})
            a.click(cur)
            r=publish(ctx,{**r,**hover(),'status':'submit_dispatched_unverified','save_clicked':True,'clicked_at':now(),'loading_observed':False})
            start=clock();previous=None
            while clock()-start<timeout:
                observe_count=getattr(type(a),'observe_count',None)
                out=observe_count(a) if callable(observe_count) else a.observe()
                if out.get('state')=='foreground_wait':
                    previous=None
                    n=r.get('foreground_wait_count',0)+1
                    r={**r,'foreground_wait_count':n,'foreground_wait_observed':True,'phase':'waiting_for_original_erp_window'}
                    # Only the native adapter may restore its original verified
                    # window. Never click submit again or dismiss a dialog.
                    restore=getattr(type(a),'restore_foreground_after_submit',None)
                    if n in (3,10) and callable(restore):
                        try:
                            result=restore(a)
                        except Exception as exc:
                            result={'outcome':'restore_error','error':str(exc)[:180]}
                        r={**r,'foreground_restore_attempts':r.get('foreground_restore_attempts',[])+[result]}
                        r=publish(ctx,r)
                    if n==1 or n%10==0:r=publish(ctx,r)
                elif out.get('state')=='loading':
                    previous=None
                    if not r.get('loading_observed') or r.get('phase')!='waiting_for_erp_save':r=publish(ctx,{**r,'loading_observed':True,'phase':'waiting_for_erp_save'})
                elif out.get('state')=='count_candidate' and out.get('product_id')==ctx['product_id'] and out.get('image_count')==2*ctx['count']:
                    signature=(out['product_id'],out['image_count'])
                    if signature==previous:
                        return publish(ctx,count_only_result(ctx,r,out['image_count'],**hover()))
                    previous=signature
                elif out.get('state')=='saved_candidate' and saved_slots(out.get('rows',[]),ctx['count']) and comparable(cur['thumbs'],out.get('thumbs',[])):
                    signature=(out['rows'],out['thumbs'])
                    if signature==previous:
                        return publish(ctx,{**r,**hover(),'status':'submission_ui_completed','phase':'complete','ui_completion_observed':True,'observed_saved_image_count':2*ctx['count'],'after_slots':out['rows'],'finished_at':now()})
                    previous=signature
                else:previous=None
                sleep(.22 if previous is not None else .5)
            return publish(ctx,{**r,**hover(),'status':'submit_dispatched_unverified','error':f'已点击确认提交，但{timeout:g}秒内未核实同商品图片全部保存（可能在后台、弹窗或仍加载）。请检查智赢，禁止重复点击。'})
        except Exception as e:
            return publish(ctx,{**r,**hover(),'status':'submit_outcome_unverified' if r.get('submit_intent') else 'stopped_before_submit','error':str(e)[:500]})


def normalize_saved_originals(ctx,added,rows,captures,return_images=False):
    """Resolve ambiguous originals only against the bound archive baseline."""
    if not any(row['orange_border'] or row['state']=='uncertain' for row in rows[:ctx['count']]):return rows
    from original_slot_baseline import normalize_original_rows
    baseline=added.get('original_baseline_sha256')
    require(bool(baseline) or (return_images and added.get('allow_unrecorded_baseline') is True),
            '缺少本次原图快照的校验记录')
    return normalize_original_rows(ctx,rows,captures,baseline)[0]

def native_bound_submit_rows(ctx,added,raw_rows):
    """Accept native-layout fallback only for the same archived return job."""
    require(added.get('native_slot_fallback') is True,'原图片核验未通过，不使用控件数量回退。')
    baseline=added.get('original_baseline_sha256')
    require(bool(baseline),'缺少本批原图归档记录。')
    from original_slot_baseline import read_baseline
    read_baseline(ctx,baseline)
    rows=native_control_rows(raw_rows,ctx['count'])
    require(assess_slots(rows,ctx['count'])=='addition_count_observed','本批新增图片控件数量或状态不符。')
    return rows

def write_verification_result(ctx,result):
    """Separate worker result; never overwrite the original submit evidence."""
    from core import write_json
    record={'stage':'erp_submit','job_id':ctx['job'].name,'product_id':ctx['product_id'],
            'count':ctx['count'],'platform':ctx['platform'],**result}
    write_json(ctx['root']/'data'/'image_saved_recovery_result.json',record)
    return record

class NativeAdapter:
    def __init__(self,ctx,added):
        self.added=added
        require(os.name=='nt','仅支持 Windows。')
        import ctypes, psutil, win32gui as g, win32process as wp
        from pywinauto import Desktop, mouse
        from PIL import Image, ImageGrab
        from task03_focus import activate
        from task02b import attr
        from adaptive_wait import is_hung
        from task03_capture import checked_grab
        try:ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:pass
        self.ctx=ctx;self.g=g;self.mouse=mouse;self.grab=ImageGrab.grab;self.attr=attr;self.is_hung=is_hung;self.checked_grab=checked_grab
        self.desk=Desktop(backend='win32');self.pid=lambda h:wp.GetWindowThreadProcessId(h)[1];self.exe=read_config(ctx['root']/'data'/'config.json')['exe'];self.process_exe=lambda p:psutil.Process(p).exe()
        self.hwnd=added['target_hwnd'];self.process=added['target_pid']
        with Image.open(ROOT/'empty_slot_reference.png') as im:self.ref=im.convert('RGB')
        self.guard(foreground=False);activate(self.hwnd,g,lambda h:self.wrap(h).restore(),lambda h:self.wrap(h).set_focus(),{})
        self.guard()
        from erp_hover import HoverParking
        self.hover_parking=HoverParking(g,self.hwnd,self.guard)
    def wrap(self,h):return self.desk.window(handle=h).wrapper_object()
    def guard(self,foreground=True,allow_disabled=False):
        g=self.g;h=self.hwnd
        require(g.IsWindow(h) and self.pid(h)==self.process and g.GetWindowText(h)=='分销系统' and norm(self.process_exe(self.process))==norm(self.exe),'原智赢窗口/进程已变化。')
        if foreground and not (g.GetForegroundWindow()==h and (allow_disabled or g.IsWindowEnabled(h))):
            raise ForegroundPending('智赢不在前台或存在弹窗。')
    def children(self,h):
        out=[];self.g.EnumChildWindows(h,lambda c,_:out.append(c) or True,None);return out
    def nodes(self,parent):
        g=self.g;rows=[]
        for h in self.children(parent):
            if not g.IsWindowVisible(h):continue
            try:
                inf=self.wrap(h).element_info
                rows.append({'hwnd':h,'aid':self.attr(inf,'automation_id'),'type':self.attr(inf,'control_type'),'rect':list(g.GetWindowRect(h)),'visible':True,'enabled':bool(g.IsWindowEnabled(h))})
            except Exception:continue
        return rows
    def screen(self,n):
        return self.checked_grab(self.g,n,n['rect'],self.guard,lambda b:self.grab(bbox=b,all_screens=True),{},'submit_control',attempts=1)
    def sample(self,pre,return_images=False):
        self.guard(allow_disabled=not pre);g=self.g
        if self.is_hung(self.hwnd) or not g.IsWindowEnabled(self.hwnd):
            require(not pre,'智赢无响应。');return {'state':'loading'}
        if getattr(self,'hover_parking',None):self.hover_parking.park('image_submit_readback')
        nodes=self.nodes(self.hwnd)
        sales=[n for n in nodes if n['type']=='ZYing.Detail.Sale']
        if not sales:
            require(not pre,'未找到当前商品详情。');return {'state':'loading'}
        require(len(sales)==1 and sales[0]['aid']==self.ctx['product_id'],'当前商品编号变化或详情不唯一。')
        sale=sales[0];related=[{**n,'sale_child':True} for n in nodes if g.IsChild(sale['hwnd'],n['hwnd'])]
        pics=[n for n in related if n['type']=='ZYing.UI.EPic' and n['aid']=='epic' and n['enabled']]
        if len(pics)!=1:
            require(not pre,'当前商品主图区域未就绪。');return {'state':'loading'}
        epic=pics[0];photos=[n for n in related if n['type']=='ZYing.UI.EImage' and n['enabled'] and g.GetParent(n['hwnd'])==epic['hwnd']]
        photos.sort(key=lambda n:(n['rect'][1],n['rect'][0]))
        if len(photos)!=2*self.ctx['count']+1:
            require(not pre,'原图与新增图片数量不一致，未提交。');return {'state':'unknown'}
        rows=[];thumbs=[];captures=[]
        for n in photos:
            require(contained(n['rect'],epic['rect']),'主图区有图片被裁切。')
            im=self.screen(n);captures.append(im);rows.append({'hwnd':n['hwnd'],'rect':n['rect'],**classify(im,self.ref),'orange_border':orange_border(im)})
            if n!=photos[-1]:thumbs.append(thumbnail(im))
        raw_rows=[dict(row) for row in rows]
        if not pre:
            rows=normalize_saved_originals(self.ctx,self.added,rows,captures,return_images)
            out={'state':'saved_candidate' if saved_slots(rows,self.ctx['count']) else 'pending_local','rows':rows,'thumbs':thumbs}
            if return_images:out['images']=captures
            return out
        if self.added.get('native_slot_fallback') is True:
            rows=native_bound_submit_rows(self.ctx,self.added,raw_rows)
        else:
            rows=normalize_saved_originals(self.ctx,self.added,rows,captures,return_images)
            require(assess_slots(rows,self.ctx['count'])=='addition_count_observed','本批橙框图片不完整，可能已手工提交，禁止点击。')
        b,check=select_controls(related,sale,epic)
        # Check native IDs plus live geometry/visibility. Capture ensures button not covered.
        self.screen(b);require(unchecked(self.screen(check)),'清理重复未核实为未勾选，禁止提交。')
        self.guard()
        return {'state':'ready','rows':rows,'thumbs':thumbs,'button':b,'target':{'hwnd':self.hwnd,'pid':self.process,'sale_hwnd':sale['hwnd'],'epic_hwnd':epic['hwnd']}}
    def ready(self):return self.sample(True)
    def sample_count(self,*,original_only=False,allow_partial=False):
        """Count native photo controls on the verified product; ignore image contents."""
        self.guard(allow_disabled=True);g=self.g
        if self.is_hung(self.hwnd) or not g.IsWindowEnabled(self.hwnd):return {'state':'loading'}
        if getattr(self,'hover_parking',None):self.hover_parking.park('image_count_readback')
        nodes=self.nodes(self.hwnd)
        sales=[n for n in nodes if n['type']=='ZYing.Detail.Sale']
        if not sales:return {'state':'loading'}
        require(len(sales)==1 and sales[0]['aid']==self.ctx['product_id'],'当前商品编号变化或详情不唯一。')
        sale=sales[0];related=[n for n in nodes if g.IsChild(sale['hwnd'],n['hwnd'])]
        pics=[n for n in related if n['type']=='ZYing.UI.EPic' and n['aid']=='epic' and n['enabled']]
        if len(pics)!=1:return {'state':'unknown','reason':'photo_panel'}
        epic=pics[0];photos=[n for n in related if n['type']=='ZYing.UI.EImage' and n['enabled'] and g.GetParent(n['hwnd'])==epic['hwnd']]
        photos.sort(key=lambda n:(n['rect'][1],n['rect'][0]))
        if not photos:return {'state':'count_pending','reason':'no_slots'}
        if not all(contained(n['rect'],epic['rect']) for n in photos):return {'state':'unknown','reason':'outside_panel'}
        # Exclude the add-image control from the photo count. The contents of
        # the preceding image controls are deliberately not compared.
        plus=classify(self.screen(photos[-1]),self.ref)
        if plus.get('state')!='placeholder' or plus.get('reference_difference',999)>=4:return {'state':'unknown','reason':'plus_unverified'}
        self.guard()
        n=self.ctx['count'];total=len(photos)-1
        if not (n<=total<=2*n if allow_partial else total==(1 if original_only else 2)*n):
            return dict(state='count_pending',reason='count_diff',product_id=self.ctx['product_id'],image_count=total)
        return {'state':'count_candidate','product_id':self.ctx['product_id'],'image_count':len(photos)-1}
    def observe_count(self):
        from task03_capture import RegionObstructed
        self.guard(foreground=False)
        if self.g.GetForegroundWindow()!=self.hwnd:return {'state':'foreground_wait'}
        try:return self.sample_count()
        except ForegroundPending:
            self.guard(foreground=False);return {'state':'foreground_wait'}
        except (RegionObstructed,RuntimeError):
            self.guard(foreground=False)
            if self.g.GetForegroundWindow()!=self.hwnd:return {'state':'foreground_wait'}
            return {'state':'unknown'}
    def click(self,expected):
        # Durable intent already written by execute; recheck target and snapshot before one click.
        cur=self.ready()
        require(cur['target']==expected['target'] and cur['rows']==expected['rows'] and cur['thumbs']==expected['thumbs']
                and button_key(cur['button'])==button_key(expected['button']),'提交前最后一次核验失败。')
        b=cur['button'];l,t,r,d=b['rect'];point=((l+r)//2,(t+d)//2)
        self.guard();g=self.g
        require(g.IsWindow(b['hwnd']) and g.IsWindowVisible(b['hwnd']) and g.IsWindowEnabled(b['hwnd'])
                and g.GetWindowRect(b['hwnd'])==tuple(b['rect']) and g.WindowFromPoint(point)==b['hwnd'],'确认提交按钮被遮挡或位置已改变。')
        self.mouse.click(coords=point)
    def restore_foreground_after_submit(self):
        """Restore only the verified ERP root; never close a modal or resubmit."""
        from erp_hover import mouse_buttons_down
        from task03_focus import activate
        self.guard(foreground=False)
        g=self.g
        if not g.IsWindowEnabled(self.hwnd) or self.is_hung(self.hwnd):
            return {'outcome':'window_disabled_or_loading'}
        foreground=g.GetForegroundWindow()
        if foreground==self.hwnd:
            return {'outcome':'already_foreground'}
        if not foreground:
            return {'outcome':'foreground_unknown'}
        if self.pid(foreground)==self.process:
            return {'outcome':'same_process_other_window'}
        popup=g.GetLastActivePopup(self.hwnd)
        if popup and popup!=self.hwnd and g.IsWindowVisible(popup):
            return {'outcome':'visible_owned_popup'}
        if mouse_buttons_down():
            return {'outcome':'mouse_button_held'}
        self.guard(foreground=False)
        report={}
        try:
            activate(self.hwnd,g,lambda h:self.wrap(h).restore(),lambda h:self.wrap(h).set_focus(),report)
            self.guard()
        except Exception as exc:
            return {'outcome':'activation_unverified','error':str(exc)[:180]}
        return {'outcome':'restored_and_identity_checked','methods':[x.get('method') for x in report.get('attempts',[])]}
    def observe(self):
        from task03_capture import RegionObstructed
        # A submission can temporarily disable the original window or shift
        # focus to a modal window. Do not treat that as failure, and never
        # activate, dismiss, click or grab an unrelated window after submit.
        # The original HWND, PID and executable must still be valid.
        self.guard(foreground=False)
        if self.g.GetForegroundWindow()!=self.hwnd:
            return {'state':'foreground_wait'}
        try:return self.sample(False)
        except ForegroundPending:
            self.guard(foreground=False);return {'state':'foreground_wait'}
        except (RegionObstructed,RuntimeError):
            self.guard(foreground=False)
            if self.g.GetForegroundWindow()!=self.hwnd:return {'state':'foreground_wait'}
            return {'state':'unknown'}

def main():
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--job',required=True);p.add_argument('--verify-saved',action='store_true');args=p.parse_args()
    c=None
    try:
        c=load_job(ROOT);require(c['job'].name==args.job,'当前商品任务变化。')
        if args.verify_saved:
            from image_saved_recovery import recover_by_count
            # Bind to current verified ERP window without relying on old HWNDs.
            from copy_native_v39 import ERP
            e=ERP(ROOT);require(e.product_id==c['product_id'],'当前商品不符')
            e.ensure_visible('epic','ZYing.UI.EPic')
            r=recover_by_count(c,lambda ctx,added:NativeAdapter(ctx,{**added,'target_hwnd':e.h,'target_pid':e.pid}))
            write_verification_result(c,r)
        else:r=execute(c,NativeAdapter)
        return 0 if r['status'] in ('submission_ui_completed','submission_count_accepted') else 2
    except Exception as e:
        if args.verify_saved and c is not None:
            try:write_verification_result(c,{'status':'verification_stopped','error':str(e)[:500],'verification_only':True,'submit_clicked_again':False})
            except Exception:pass
        print(str(e),file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
