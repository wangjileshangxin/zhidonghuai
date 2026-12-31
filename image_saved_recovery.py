"""Read-only verification of an already-clicked image submission.

Never clicks the submit button, downloads files, or modifies a product.
The saved result remains a UI observation, not a backend receipt.
"""
import hashlib,io,time
from pathlib import Path
import numpy as np
from PIL import Image,ImageOps
from image_stage import JobLock,require,read_limited,now
from erp_submit import latest,publish,verified_addition,match_previous,saved_slots,count_only_result
from return_handoff import automatic_paths
from original_slot_baseline import normalize_original_rows,read_baseline

def matching_slot(slot,source,reference_size=None):
    """Compare the saved 2D thumbnail with the decoded, verified file.
    Supports a centered square in the image control; rejects extra overlays.
    No approximate image selection or alternate product lookup.
    """
    slot=slot.convert('RGB');source=ImageOps.exif_transpose(source).convert('RGB')
    w,h=slot.size
    if min(w,h)<40 or max(w,h)/min(w,h)>1.35:return None
    candidates=[('current',slot)]
    if reference_size is not None:
        require(isinstance(reference_size,(tuple,list)) and len(reference_size)==2,'原图槽尺寸无效')
        rw,rh=reference_size
        require(type(rw) is int and type(rh) is int and min(rw,rh)>=40
                and max(rw,rh)/min(rw,rh)<=1.35,'原图槽尺寸异常')
        # Restore only the previously observed width/height of this product's
        # source slot. Do not search arbitrary scales, crops, or other cards.
        if (rw,rh)!=(w,h) and abs(w-rw)/max(w,rw)<=.18 and abs(h-rh)/max(h,rh)<=.10:
            candidates.append(('original_slot_geometry',slot.resize((rw,rh),Image.Resampling.BICUBIC)))
    scores=[]
    for mode,candidate in candidates:
        w,h=candidate.size;side=min(w,h);left=(w-side)//2;top=(h-side)//2
        a=candidate.crop((left,top,left+side,top+side))
        b=ImageOps.contain(source,(side,side),Image.Resampling.LANCZOS)
        bg=Image.new('RGB',(side,side),'white');bg.paste(b,((side-b.width)//2,(side-b.height)//2))
        pad=max(2,round(side*.02))
        a=a.crop((pad,pad,side-pad,side-pad)).resize((96,96),Image.Resampling.LANCZOS)
        bg=bg.crop((pad,pad,side-pad,side-pad)).resize((96,96),Image.Resampling.LANCZOS)
        aa=np.asarray(a,dtype=np.int16);bb=np.asarray(bg,dtype=np.int16)
        if (bb.min(axis=2)<210).mean()<.03:continue
        diff=np.abs(aa-bb)
        scores.append({'mean':float(diff.mean()),'large_fraction':float((diff>35).mean()),'geometry':mode})
    # Actual ZYing screenshot: a nearly square native slot covers the control
    # with a centered crop of the photo. Compare the full live control against
    # exactly this one geometric transform, not an arbitrary scale search.
    # Wider original gallery slots still use the existing centered-fit method.
    w,h=slot.size
    if max(w,h)/min(w,h)<=1.10:
        pad=max(2,round(min(w,h)*.02))
        aa=slot.crop((pad,pad,w-pad,h-pad)).resize((96,96),Image.Resampling.LANCZOS)
        fit=ImageOps.fit(source,(w,h),Image.Resampling.LANCZOS,centering=(.5,.5))
        bb=fit.crop((pad,pad,w-pad,h-pad)).resize((96,96),Image.Resampling.LANCZOS)
        aa=np.asarray(aa,dtype=np.int16);bb=np.asarray(bb,dtype=np.int16)
        if (bb.min(axis=2)<210).mean()>=.03:
            diff=np.abs(aa-bb)
            scores.append({'mean':float(diff.mean()),'large_fraction':float((diff>35).mean()),'geometry':'centered_cover'})
    if not scores:return None
    return min(scores,key=lambda x:(x['mean'],x['large_fraction']))

def inspect_saved(ctx,ob,paths):
    state=ob.sample(False,return_images=True)
    require(state.get('state')=='saved_candidate','图片仍显示未提交状态或界面尚未稳定')
    captures=state.get('images');rows=state.get('rows');n=ctx['count']
    require(isinstance(captures,list) and len(captures)==2*n+1 and saved_slots(rows,n),'商品图片数量或保存状态不符')
    # All original images must still match the pre-upload screenshot.
    rows,baseline=normalize_original_rows(ctx,rows,captures)
    digest,originals=read_baseline(ctx,baseline)
    require(digest==baseline and len(originals)==n,'原图槽基准与当前商品不一致')
    require(saved_slots(rows,n),'保存后的图片状态未核实')
    sources=[]
    for p in paths:
        data=read_limited(p)
        with Image.open(io.BytesIO(data)) as im:
            im.load();sources.append(im.copy())
    scores=[]
    for i,source in enumerate(sources):
        score=matching_slot(captures[n+i],source,originals[i][0].size)
        detail=('；识别模式 '+str(score.get('geometry'))+'，像素差 '+str(round(score['mean'],2))+'，较大差异占比 '+str(round(score['large_fraction'],3))) if score else '；画面过小或文件内容不足'
        require(score and score['mean']<=9 and score['large_fraction']<=.08,'第'+str(i+1)+'张精修图与本批归档文件不一致或尚未加载'+detail)
        for j,other in enumerate(sources):
            if i==j:continue
            alt=matching_slot(captures[n+i],other,originals[i][0].size)
            require(not alt or alt['mean']>9 or alt['large_fraction']>.08 or alt['mean']>score['mean']+1,
                    '第'+str(i+1)+'张图片无法与其他批内图片区分')
        scores.append({k:round(v,5) if isinstance(v,float) else v for k,v in score.items()})
    # Verify the positions and bytes of both observations, not just counts.
    sig=[]
    for im in captures:
        a=im.convert('RGB')
        sig.append(hashlib.sha256(a.tobytes()).hexdigest())
    return {'rows':rows,'scores':scores,'baseline_sha256':baseline,'image_signatures':sig}

def recover_saved(ctx,adapter_factory,*,sleep=time.sleep):
    with JobLock(ctx):
        old=latest(ctx)
        require(old and old.get('status')=='submit_dispatched_unverified' and old.get('submit_intent') is True
                and old.get('save_clicked') is True and old.get('loading_observed') is True
                and old.get('ui_completion_observed') is False,
                '没有符合条件的已点击、已加载但未确认提交记录')
        added=verified_addition(ctx);paths=automatic_paths(ctx)
        require(match_previous(old.get('before_slots',[]),added.get('after_slots',[])),
                '提交前图片记录与本批添加记录不一致')
        ob=adapter_factory(ctx,added)
        first=inspect_saved(ctx,ob,paths);sleep(.6);second=inspect_saved(ctx,ob,paths)
        require(first==second,'商品图片读回不稳定')
        # Recheck the actual files immediately before publishing the evidence.
        require(automatic_paths(ctx)==paths,'归档图片文件发生变化')
        return publish(ctx,{**old,'status':'submission_ui_completed','phase':'complete',
            'ui_completion_observed':True,'observed_saved_image_count':2*ctx['count'],
            'backend_receipt_verified':False,'originals_deleted':False,
            'marketplace_publish_clicked':False,'after_slots':second['rows'],
            'recovery_method':'read_only_recovered_saved_thumbnails',
            'recovery_scores':second['scores'],'original_baseline_sha256':second['baseline_sha256'],
            'recovery_at':now(),'finished_at':now(),'error':''})

def recover_by_count(ctx,adapter_factory,*,sleep=time.sleep):
    """Continue an already-clicked task by the user's count-only rule.

    This deliberately does not establish which images are present or whether
    the server saved them. Never clicks, downloads, or re-submits.
    """
    with JobLock(ctx):
        old=latest(ctx)
        require(old and old.get('status') in ('submit_dispatched_unverified','submit_outcome_unverified')
                and old.get('submit_intent') is True and old.get('save_clicked') is True,
                '没有本商品可核对的提交点击记录。')
        ob=adapter_factory(ctx,{})
        total=stable_total(ctx,ob,sleep=sleep)
        require(latest(ctx)==old,'核对期间原提交记录变化，未覆盖。')
        return publish(ctx,count_only_result(ctx,old,total,
                       recovery_method='read_only_count_only',recovery_at=now()))

def stable_total(ctx,ob,*,sleep=time.sleep,attempts=21):
    from image_dom import check_batch_abort
    from erp_submit import ForegroundPending
    from task03_capture import RegionObstructed
    from core import write_json
    pid=ctx['product_id'];target=2*ctx['count'];prev=None;trace=[]
    path=ctx['root']/'data'/'image_count_probe.json'
    for attempt in range(attempts):
        check_batch_abort()
        try:s=ob.sample_count()
        except ForegroundPending:s=dict(state='foreground_wait')
        except RegionObstructed:s=dict(state='obstructed')
        state=s.get('state');total=s.get('image_count')
        require(s.get('product_id',pid)==pid,'商品编号变化，未继续。')
        valid=state=='count_candidate' and type(total) is int and total==target and s.get('product_id')==pid
        item=dict(state=state,reason=s.get('reason'),image_count=total)
        trace.append(item)
        write_json(path,dict(product_id=pid,job_id=ctx['job'].name if ctx.get('job') else None,expected_count=target,observations=trace,samples=len(trace),updated_at=now()))
        if valid and prev==item:
            check_batch_abort()
            return total
        prev=item if valid else None
        if attempt+1<attempts:sleep(.6)
    detail={'photo_panel':'图片区域未定位','outside_panel':'图片未完整显示','plus_unverified':'添加图片占位框未识别','no_slots':'图片槽未加载','loading':'仍在加载','foreground_wait':'智赢不在前台或有弹窗','obstructed':'图片区域被遮挡'}.get(s.get('reason') or state,'图片数量读回不稳定')
    if type(total) is int and trace[-2:]==[item,item] and total!=target:
        detail=f'实读 {total} 张，目标 {target} 张。'
        if total==ctx['count']:detail+='若已删除原图并保存精修图，请点“恢复图片任务”确认仅保留精修图。'
        elif ctx['count']<total<target:detail+=f'请逐张核对，若确认缺图，只补缺少的 {target-total} 张并保存。'
        else:detail+='请核对原图与新增图片。'
    raise RuntimeError(f'商品 {pid} '+detail+' 未重复上传或提交。请显示完整图片区域后继续。')
