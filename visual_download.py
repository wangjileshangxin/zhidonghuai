"""Scheme B: guarded single-image download via visible tooltip and native mouse.
Fixed chats try the paired extension before native mouse actions."""
import argparse, os, re, sys, time, ctypes
from pathlib import Path
import numpy as np
from PIL import Image
from generation_watch import automatic_completion, Observer, address_state, reconcile_addresses, inspect_frame, MAX_REVEAL_ATTEMPTS
from generation_vision import grayscale, match
from result_card_vision import interior_point, overlay_bottom, button_candidates, same_landmarks
from image_stage import load_job, JobLock, require, decode_image, read_limited, FORMATS, StageError
from auto_draft import load_state, resume_target, identity
from core import write_json, read_config
from batch_paste import read, now
ROOT=Path(__file__).resolve().parent
REPORT='visual_download_result.json'
VERSION='V0.37B'
IMAGE_EXT={'.jpg','.jpeg','.png','.webp','.bmp'}
TEMP_EXT={'.crdownload','.part','.tmp','.download'}

def geometry(frame,templates,fixed=False):
    info=inspect_frame(frame,1,templates,force_marker=True) if fixed else inspect_frame(frame,1,templates)
    require(info.get('state')=='completion_candidate','未识别生成完成的页面标记和空闲麦克风；不点击。')
    if info.get('completion_evidence')=='single_image_system_marker' and info.get('result_marker_rect') and info.get('result_actions_rect'):return info
    require(info.get('completion_evidence')=='single_image_completion_template' and info.get('footer_rect'),'未唯一定位单张结果图片；不点击。')
    x,y,w,h=info['footer_rect'];scale=info['scale'];gray=grayscale(frame);H,W=gray.shape
    # Reject another identical completion caption in the visible assistant column.
    l=max(0,x-round(45*scale));r=min(W,x+w+round(45*scale))
    roi=gray[:min(H,y+h+round(10*scale)),l:r].copy()
    roi[max(0,y-4):min(roi.shape[0],y+h+4),:]=255
    ref=np.asarray(Image.open(Path(templates)/'footer1.png').convert('L'))
    other=match(roi,ref,scale)
    require(not other or other[0]<.94,'同屏存在多个相同完成提示，不能唯一定位本次精修图。')
    return info

def hover_points(info,shape):
    x,y,w,h=info['footer_rect'];s=info['scale'];H,W=shape[:2]
    # Relative to the matched assistant completion caption, not absolute pixels.
    points=[(round(x+dx*s),round(y-dy*s)) for dx,dy in ((67,45),(67,39),(67,51),(61,45),(73,45))]
    require(all(0<px<W and 0<py<H for px,py in points),'图片区域不在可见窗口内。')
    return points

def tooltip_proof(frame,info,point,templates):
    marker='result_marker_rect' in info
    x,y,_,_=info['result_marker_rect' if marker else 'footer_rect'];s=info['scale'];px,py=point;H,W=frame.shape[:2]
    if marker:
        if not (abs(px-(x+62*s))<=3*s and y+73*s<=py<info['result_actions_rect'][1]-40*s):return None
    elif point not in hover_points(info,frame.shape):return None
    l=max(0,round(px-50*s));r=min(W,round(px+50*s))
    t=max(0,round(py-60*s));b=min(H,round(py-8*s))
    if l>=r or t>=b:return None
    ref=np.asarray(Image.open(Path(templates)/'download_tooltip.png').convert('L'))
    found=match(grayscale(frame[t:b,l:r]),ref,s)
    if not found or found[0]<.94:return None
    score,(u,v,w,h)=found;cx=l+u+w/2;bottom=t+v+h
    if abs(cx-px)>8*s or not 12*s<=py-bottom<=30*s:return None
    # Tooltip must also align with the matched assistant caption.
    if not 48*s<=cx-x<=86*s:return None
    if not marker and not 55*s<=y-bottom<=78*s:return None
    if marker and not y+40*s<=bottom<info['result_actions_rect'][1]-40*s:return None
    return {'tooltip_score':round(score,3),'tooltip_rect':(l+u,t+v,w,h),'point':point}

class DownloadObserver(Observer):
    def __init__(self,root,expected):
        try:ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:pass
        super().__init__(root,expected)
    def frame(self,cid):
        from PIL import ImageGrab
        before=self.address();require(address_state(before)==('chat',cid),'不是当前指定豆包对话。')
        l,t,r,b=self.g.GetClientRect(self.h);l,t=self.g.ClientToScreen(self.h,(l,t));r,b=self.g.ClientToScreen(self.h,(r,b))
        require(r-l>=500 and b-t>=300,'浏览器窗口太小。')
        self.hit((l+(r-l)//2,t+(b-t)//2))
        im=np.asarray(ImageGrab.grab(bbox=(l,t,r,b),all_screens=True).convert('RGB'))
        reconcile_addresses(before,self.address(),cid)
        token=getattr(self,'image_turn_token',None);token=token if isinstance(token,str) else None
        if token:
            v=inspect_frame(im,self.fixed_count,self.root/'generation_templates',force_marker=True)
            self.vertical_info=None
            if v.get('state')=='completion_candidate':
                from fixed_dialogs import verify_visible_reply
                verify_visible_reply(self,token,v,(l,t),frame=im)
                if v.get("vertical_cards"):self.vertical_info=v
                require(address_state(self.address())==('chat',cid),'核验本批图号时对话改变')
            elif v.get('state')!='result_below_view':
                raise RuntimeError('固定对话本轮图片区域尚未核实；不下载')
        return im,(l,t)
    def move(self,pt):
        from pywinauto import mouse
        self.hit(pt);mouse.move(coords=pt);self.guard()
    def pointer(self):return tuple(self.wa.GetCursorPos())
    def click_gallery_arrow(self,pt,cid):
        from pywinauto import mouse
        require(address_state(self.address())==('chat',cid),'轮播翻页前对话改变。')
        self.hit(pt);require(self.pointer()==pt,'鼠标已移动；不翻页。')
        mouse.click(coords=pt)
    def click_download(self,pt,cid):
        from pywinauto import mouse
        require(address_state(self.address())==('chat',cid),'点击前对话改变。')
        self.hit(pt);require(self.pointer()==pt,'鼠标已移动；不点击。')
        mouse.click(coords=pt)  # exactly one click, no retry

def snapshot(folder):
    require(folder.is_dir(),'浏览器下载目录不存在；请在基础路径设置中填写实际目录。')
    out={}
    for p in folder.iterdir():
        if p.is_file():
            try:st=p.stat()
            except FileNotFoundError:continue
            out[p.name.casefold()]=(p,st.st_size,st.st_mtime_ns)
    return out

def wait_file(folder,before,originals,timeout=75,clock=time.monotonic,sleep=time.sleep):
    deadline=clock()+timeout;last=None;streak=0
    while clock()<deadline:
        cur=snapshot(folder)
        # Never claim an overwritten pre-existing name or two unrelated downloads.
        require(not any(k in cur and cur[k][1:]!=v[1:] for k,v in before.items()),'下载目录已有文件被修改；无法确认本次下载。')
        new=[v for k,v in cur.items() if k not in before]
        temps=[v for v in new if v[0].suffix.lower() in TEMP_EXT]
        finished=[v for v in new if v[0].suffix.lower() not in TEMP_EXT]
        require(len(finished)<=1,'出现多个新文件，无法确认哪张是本次精修图。')
        if len(finished)==1 and not temps:
            candidate=finished[0];p=candidate[0]
            require(p.suffix.lower() in IMAGE_EXT,'本次新增文件不是支持的图片。')
            streak=streak+1 if candidate==last else 1;last=candidate
            if streak>=3 and candidate[1]>0:
                raw=read_limited(p);meta=decode_image(raw)
                require(meta['format'] in ('PNG','JPEG','WEBP','BMP'),'结果格式不支持。')
                require(meta['sha256'] not in originals,'新下载文件与原图相同。')
                require(snapshot(folder).get(p.name.casefold())==candidate,'读取时文件发生变化。')
                return p,raw,meta
        else:last=None;streak=0
        sleep(min(.7,max(0,deadline-clock())))
    raise RuntimeError('未观察到完整新图片。若出现另存为对话框或下载目录不同，请检查实际下载位置；不重复点击。')

def run(root,job,uid,manual=False,observer_factory=DownloadObserver,wait=wait_file):
    ctx=load_job(Path(root));require(ctx['job'].name==job,'当前商品任务已变化。')
    with JobLock(ctx):
        a=load_state(ctx)
        require(a and a.get('run_id')==uid and a.get('send_dispatched') is True and a.get('status')=='send_dispatched_unverified','没有本次明确发送记录，不进行下载。')
        from gallery_download import MAX_GALLERY_COUNT
        require(ctx['platform']=='豆包' and 1<=ctx['count']<=MAX_GALLERY_COUNT,'方案B支持豆包1至20张；其他数量保留手动下载。')
        p=ctx['job']/'visual_download.json'
        prev=None;prefix=[]
        if p.exists():
            prev=read(p);identity(ctx,prev);require(prev.get('run_id')==uid,'旧下载记录与本次不一致。')
            require(not prev.get('click_intent'),'已有下载点击或结果不明；禁止自动重复点击。')
            from image_dom import checked_prefix
            prefix=checked_prefix(ctx,prev)
            require(not prefix or not manual,'已下载部分结果，只能按原自动批次续下')
            import uuid
            write_json(ctx['job']/('download_before_retry_'+uuid.uuid4().hex+'.json'),prev)
        out={'version':VERSION,'stage':'visual_download','job_id':job,'run_id':uid,'product_id':ctx['product_id'],'count':ctx['count'],'platform':ctx['platform'],'status':'checking','manual_test':manual,'click_intent':False,'downloaded_count':0,'erp_modified':False,'actual_result_count_verified':False,'quality_verified':False,'started_at':now(),'viewport_events':[]}
        if prefix:
            out.update(downloaded_count=len(prefix),gallery_items=prefix,reused_files=len(prefix))
        def save():write_json(p,out);write_json(ctx['root']/'data'/REPORT,out)
        save()
        try:
            gp=ctx['job']/'generation.json';g=read(gp) if gp.exists() else {}
            if g:
                identity(ctx,g);require(g.get('run_id')==uid,'生成记录与本次发送不一致。')
            bound=g.get('conversation_id')
            if bound:require(isinstance(bound,str) and re.fullmatch(r'[0-9]{8,30}',bound),'对话编号异常。')
            if not manual:require(automatic_completion(g) and (g.get('busy_seen') is True or ctx.get('fixed_chat_id')),'尚未验证本次生成完成。')
            fixed=ctx.get('fixed_chat_id');token=ctx.get('image_turn_token')
            if fixed:
                require(bound==fixed and g.get('fixed_chat_id')==fixed and g.get('image_turn_token')==token and g.get('current_turn_verified') is True and a.get('image_turn_token')==token and a.get('fixed_chat_id')==fixed and g.get('status')=='completion_observed','固定对话未核实本轮回复，禁止下载历史图片')
                out.update(fixed_chat_id=fixed,image_turn_token=token,current_turn_verified=True)
            if ctx['count']>1:require(bound,'批量下载必须绑定本批正式对话，先恢复原任务生成监控。')
            folder=Path(read_config(ctx['root']/'data'/'config.json')['download']).expanduser()
            out['download_directory']=str(folder);save()
            if not (fixed and not manual):require(folder.is_absolute() and folder.is_dir(),'请在基础路径设置中填写浏览器真实下载目录（本机为 D:\\浏览器下载）。')
            before={} if fixed and not manual else snapshot(folder)
            require(not any(v[0].suffix.lower() in TEMP_EXT for v in before.values()),'下载目录仍有未完成文件，暂停下载。')
            from deferred_images import result_observer
            def activate():
                ob=result_observer(observer_factory,ctx,resume_target(ctx,a),fixed and not manual,out, cross_browser=True)
                if fixed:
                    ob.image_turn_token=token;ob.fixed_count=ctx['count']
                    if prev and not manual and address_state(ob.address())!=('chat',bound):
                        ob.select_fixed_resume(bound)
                return ob
            if fixed and not manual:
                from image_dom import collect
                out.update(conversation_id=bound,conversation_binding='generation_record')
                result=collect(ctx,None,bound,folder,before,out,save,wait,snapshot,activate=activate)
                require(result is not None,'未取得本批原图，未点击页面。')
                return result
            ob=activate()
            kind,cid=address_state(ob.address());require(kind=='chat' and cid and (not bound or cid==bound),'当前不是本批已绑定的豆包对话。请选中原任务编号 '+str(bound or '')+'，不要下载历史商品。')
            out.update(conversation_id=cid,conversation_binding='generation_record' if bound else 'operator_selected_current_chat',phase='locate_image');save()
            if ctx['count']>1:
                if fixed and g.get("completion_evidence")=="extension_images":
                    from image_dom import collect
                    return collect(ctx,ob,cid,folder,before,out,save,wait,snapshot)
                if fixed and g.get("completion_evidence")=="vertical_image_stack":
                    from vertical_result import download
                    frame,origin=ob.frame(cid)
                    require(ob.vertical_info,"竖排结果已变化，未点击")
                    return download(ctx,ob,cid,folder,before,out,save,wait,snapshot,ob.vertical_info,origin,frame)
                from gallery_download import gallery_session
                return gallery_session(ctx,ob,cid,folder,before,out,save,wait,snapshot)
            if fixed and not manual and any(x.get('reason')=='ambiguous_layers' for x in out.get('fallbacks',[])):
                # Bring an older reply into view by exact token, then independently
                # verify it in every foreground frame before using the native button.
                from image_dom import read_turn
                q=read_turn(ctx['root'],cid,token,1,0)
                require(q.get('status') in ('ok','ambiguous_layers'),'本批图号未重新定位，未点击')
                out['layer_fallback']='verified_original_button';save()
            templates=ctx['root']/'generation_templates'
            locate=lambda frame:geometry(frame,templates,True) if fixed else geometry(frame,templates)
            frame,origin=ob.frame(cid);settle_left=0
            # The viewport can be scrolled up even after generation was
            # verified (including a manual recovery). Reveal it before hover.
            while True:
                try:info=locate(frame);break
                except StageError as e:
                    cue=inspect_frame(frame,1,templates)
                    if cue.get('state')!='result_below_view':
                        # Smooth browser scrolling may temporarily remove both
                        # landmarks. Allow a short read-only settle window.
                        if settle_left and cue.get('state') in ('unknown','idle_unconfirmed','generating'):
                            settle_left-=1;time.sleep(.6);frame,origin=ob.frame(cid);continue
                        raise e
                    require(len(out['viewport_events'])<MAX_REVEAL_ATTEMPTS,'结果仍被输入框遮挡；自动滚动达上限，未点击下载。')
                    event={'at':now(),'intent':True,'method':cue['scroll_method'],'dispatched':False}
                    out['viewport_events'].append(event);out['phase']='reveal_latest_result';save()
                    result=ob.reveal_latest(cid,cue,origin=origin)
                    require(isinstance(result,dict),'滚动结果未核实。')
                    event.update(result);save()
                    settle_left=3;time.sleep(1.1)
                    frame,origin=ob.frame(cid)
            # Move away so a stale tooltip cannot be reused. Hover only.
            marker_mode='result_marker_rect' in info
            if marker_mode:
                mx,my,mw,mh=info['result_marker_rect'];s=info['scale']
                away=(round(mx+mw+15*s),round(my+mh/2))
            else:
                away=(info['footer_rect'][0]+10,info['footer_rect'][1]+10)
            initial_origin=origin
            ob.move((origin[0]+away[0],origin[1]+away[1]))
            time.sleep(.25)
            frame,origin=ob.frame(cid);info=locate(frame)
            require(origin==initial_origin and marker_mode==('result_marker_rect' in info),'图片页面位置变化；不点击。')
            if marker_mode:
                base=info;interior=interior_point(info,frame.shape)
                require(interior is not None,'生成图没有完整显示，请保留对话并滚动到完整图片。')
                pt=(origin[0]+interior[0],origin[1]+interior[1])
                out.update(phase='hover_image',hover_strategy='result_marker_and_action_row',image_hover_point=pt,landmarks=info);save()
                ob.move(pt);time.sleep(.55)
                hovered,o=ob.frame(cid);hinfo=locate(hovered)
                require(o==origin and ob.pointer()==pt and same_landmarks(base,hinfo),'悬停期间图片位置变化；不点击。')
                bottom=overlay_bottom(frame,hovered,info)
                candidates=button_candidates(info,frame.shape,bottom)
                out.update(phase='hover_download',hover_overlay_bottom=bottom,hover_candidate_count=len(candidates));save()
            else:
                candidates=hover_points(info,frame.shape)
                out.update(phase='hover_download',hover_strategy='legacy_completion_caption');save()
            for point in candidates:
                pt=(origin[0]+point[0],origin[1]+point[1]);ob.move(pt)
                time.sleep(.85 if marker_mode else .75)
                f,o=ob.frame(cid);v=locate(f)
                if o!=origin or ob.pointer()!=pt:raise RuntimeError('窗口或鼠标位置改变，停止。')
                if marker_mode:require(same_landmarks(info,v),'悬停期间结果位置不稳定，未点击。')
                proof=tooltip_proof(f,v,point,templates)
                if not proof:
                    out['hover_trials']=out.get('hover_trials',0)+1;save()
                    continue
                # Recheck a second fresh visual frame immediately before dispatch.
                f2,o2=ob.frame(cid);v2=locate(f2)
                require(o2==origin and ob.pointer()==pt and (not marker_mode or same_landmarks(info,v2)) and bool(tooltip_proof(f2,v2,point,templates)),'下载提示不稳定，未点击。')
                require(snapshot(folder)==before,'悬停期间下载目录发生变化。')
                out.update(method='mouse',phase='download_click',click_intent=True,visual=proof,click_point=pt);save()
                ob.click_download(pt,cid)
                out.update(phase='wait_new_file',status='click_dispatched_unverified');save()
                src,raw,meta=wait(folder,before,{f['sha256'] for f in ctx['files']})
                result=ctx['job']/('scheme_b_result'+FORMATS[meta['format']])
                with result.open('xb') as stream:stream.write(raw)
                out.update(status='download_file_observed',phase='complete',downloaded_count=1,download_file=str(result),source_name=src.name,source_file=str(src),metadata=meta,finished_at=now())
                save();return out
            raise RuntimeError('没有识别到与图片位置一致的“下载原图”悬停提示，未点击。')
        except Exception as e:
            out.update(status='download_outcome_unverified' if out['click_intent'] else 'stopped_before_click',error=str(e)[:500],finished_at=now());save();return out

def verified_return_file(ctx):
    """Only offer the exact saved file after an explicitly requested ERP return.
    Manual unbound chat tests must use the old file picker; no implied identity."""
    p=ctx['job']/'visual_download.json'
    if not p.exists():return None
    r=read(p);identity(ctx,r)
    if r.get('status')!='download_file_observed' or r.get('conversation_binding')!='generation_record':return None
    a=load_state(ctx)
    require(a and a.get('run_id')==r.get('run_id'),'下载与当前发送批次不匹配。')
    g=read(ctx['job']/'generation.json');identity(ctx,g)
    require(g.get('run_id')==r.get('run_id') and g.get('conversation_id')==r.get('conversation_id'),'下载与生成对话不一致。')
    from fixed_dialogs import check_result_binding
    check_result_binding(ctx,a,g,r)
    meta=r.get('metadata',{});require(meta.get('format') in ('JPEG','PNG','WEBP','BMP'),'下载文件格式不符。')
    file=ctx['job']/('scheme_b_result'+FORMATS[meta['format']])
    require(Path(r.get('download_file',''))==file and file.resolve()==file,'归档下载文件路径异常。')
    actual=decode_image(read_limited(file))
    require(actual==meta and actual['sha256'] not in {f['sha256'] for f in ctx['files']},'下载文件被修改或与原图相同。')
    return file


def verified_return_files(ctx):
    if ctx['count']==1:
        file=verified_return_file(ctx)
        return (file,) if file else ()
    p=ctx['job']/'visual_download.json'
    if not p.exists():return ()
    r=read(p);identity(ctx,r)
    if r.get('status')!='download_file_observed' or r.get('conversation_binding')!='generation_record' or r.get('actual_result_count_verified') is not True:return ()
    a=load_state(ctx);g=read(ctx['job']/'generation.json');identity(ctx,g)
    require(a and a.get('run_id')==r.get('run_id')==g.get('run_id') and g.get('conversation_id')==r.get('conversation_id'),'归档批次或对话不一致。')
    from fixed_dialogs import check_result_binding
    check_result_binding(ctx,a,g,r)
    items=r.get('gallery_items',[])
    require(len(items)==ctx['count']==r.get('downloaded_count'),'归档数量不符。')
    files=[];hashes={f['sha256'] for f in ctx['files']}
    for i,item in enumerate(items,1):
        require(item.get('index')==i and item.get('status')=='download_file_observed','图片顺序或状态未核实。')
        meta=item.get('metadata',{});require(meta.get('format') in FORMATS,'下载格式无效。')
        file=ctx['job']/('scheme_b_result_'+str(i).zfill(3)+FORMATS[meta['format']])
        require(Path(item.get('download_file',''))==file and file.resolve()==file,'图片路径不符。')
        actual=decode_image(read_limited(file));require(actual==meta and actual['sha256'] not in hashes,'图片被改动或下载重复。')
        hashes.add(actual['sha256']);files.append(file)
    return tuple(files)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--job',required=True);parser.add_argument('--run-id',required=True);parser.add_argument('--manual',action='store_true');args=parser.parse_args()
    try:return 0 if run(ROOT,args.job,args.run_id,args.manual)['status']=='download_file_observed' else 2
    except Exception as e:
        write_json(ROOT/'data'/REPORT,{'version':VERSION,'job_id':args.job,'run_id':args.run_id,'status':'stopped_before_click','error':str(e)[:500]});return 2
if __name__=='__main__':sys.exit(main())
