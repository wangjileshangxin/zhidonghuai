"""Conservatively distinguish original content from a newly added orange frame.

Use only the original copy screenshot associated with this exact active archive.
A candidate with an orange edge is exempted only when its original thumbnail
did not have an orange edge before the panel resized AND the full interior
matches the recorded original using the existing strict image comparison.
"""
import hashlib, math, re, shutil, tempfile
from pathlib import Path
from PIL import Image
from image_stage import read,require

def read_baseline(ctx,expected_digest=None):
    root=Path(ctx['root']);data=root/'data'
    job=ctx.get('job')
    if job:
        name=Path(job).name
        require(re.fullmatch(r'\d{8}-\d{6}-[a-f0-9]{8}-[a-f0-9]{12}',name),'图片任务编号异常')
        saved=data/'image_baselines'/name
        if saved.exists():
            require(saved.is_dir() and not saved.is_symlink(),'图片基准目录异常')
            prep=read(saved/'task04a_result.json')
            require(Path(prep.get('job_folder','')).name==name,'历史图片基准任务不一致')
            return _read_baseline_dir(ctx,saved,expected_digest)
    return _read_baseline_dir(ctx,data,expected_digest)

def _read_baseline_dir(ctx,data,expected_digest=None):
    from erp_return import orange_border
    copy=read(data/'task03abc_result.json');archive=read(data/'task03e_result.json')
    preparation=read(data/'task04a_result.json')
    n=ctx['count'];pid=ctx['product_id']
    require(copy.get('status')=='clipboard_file_count_matched' and copy.get('product_id')==pid
            and copy.get('visible_image_candidates')==n,'原始缩略图报告与当前商品不符')
    require(archive.get('status')=='originals_saved' and archive.get('product_id')==pid
            and archive.get('count')==n and archive.get('files')==ctx['files']
            and archive.get('folder')==preparation.get('source_folder')
            and preparation.get('product_id')==pid and preparation.get('files')==ctx['files'],
            '原图归档报告不一致')
    rect=copy['epic']['rect'];slots=copy['slots']
    require(len(rect)==4 and len(slots)==n+1 and all(s.get('state')=='image_candidate' for s in slots[:n])
            and slots[-1].get('state')=='placeholder','原始图片槽报告不完整')
    path=data/'task03abc_epic.png';raw=path.read_bytes()
    require(0<len(raw)<=10*1024*1024,'原始缩略图快照不可读取')
    digest=hashlib.sha256(raw).hexdigest()
    require(expected_digest is None or expected_digest==digest,'原始缩略图快照已经变化')
    from io import BytesIO
    with Image.open(BytesIO(raw)) as image:
        image.load();im=image.convert('RGB')
    require(im.size==(rect[2]-rect[0],rect[3]-rect[1]),'原始缩略图快照大小不符')
    originals=[]
    for slot in slots[:n]:
        l,t,r,b=slot['rect'];l-=rect[0];r-=rect[0];t-=rect[1];b-=rect[1]
        require(0<=l<r<=im.width and 0<=t<b<=im.height,'原图位置超出原始快照')
        crop=im.crop((l,t,r,b))
        originals.append((crop,orange_border(crop)))
    return digest,originals

def archive_baseline(ctx,preparation):
    """Preserve the validated original screenshot alongside this job's reports."""
    from task04a import write
    data=Path(ctx['root'])/'data'; name=Path(ctx['job']).name
    require(re.fullmatch(r'\d{8}-\d{6}-[a-f0-9]{8}-[a-f0-9]{12}',name),'图片任务编号异常')
    require(Path(preparation.get('job_folder','')).name==name,'图片基准任务不一致')
    base=data/'image_baselines';base.mkdir(parents=True,exist_ok=True)
    require(not base.is_symlink(),'图片基准目录异常')
    target=base/name
    temp=Path(tempfile.mkdtemp(prefix='.baseline-',dir=base))
    try:
        for filename in ('task03abc_result.json','task03e_result.json','task03abc_epic.png'):
            source=data/filename
            require(source.is_file() and not source.is_symlink(),'原图基准文件缺失：'+filename)
            shutil.copyfile(source,temp/filename)
        write(temp/'task04a_result.json',preparation)
        digest,_=_read_baseline_dir(ctx,temp)
        if target.exists():
            require(target.is_dir() and not target.is_symlink(),'图片基准目录异常')
            _read_baseline_dir(ctx,target,digest)
        else:temp.rename(target)
        return digest
    finally:
        if temp.exists():shutil.rmtree(temp)

def _same_preaddition_statistics(snapshot, recorded, before):
    """Compare two captures without treating their statistics as a picture ID.

    The archived PNG must reproduce its own record exactly. The separate
    pre-addition capture may differ slightly. The caller must still verify the
    live original thumbnails and the generated image files independently.
    """
    keys=('reference_difference','dark_fraction','color_fraction')
    if any(row.get('state') != 'image_candidate' for row in (snapshot,recorded,before)):
        return False
    limits={'reference_difference':1.5,'dark_fraction':0.01,'color_fraction':0.015}
    for key in keys:
        a,b,c=(row.get(key) for row in (snapshot,recorded,before))
        if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in (a,b,c)):
            return False
        if a != b or abs(b-c) > limits[key]:
            return False
    return True

def recover_legacy_baseline(ctx,added):
    """Use an archived pre-copy screenshot only if every original slot
    matches the previously recorded, verified pre-addition observations.
    The caller must already have verified the old submission and addition.
    No historical record is changed and no ERP action is dispatched.
    """
    from task03abc import classify
    n=ctx['count'];root=Path(ctx['root']);job=Path(ctx['job']).name
    base=root/'data'/'image_baselines'/job
    require(base.is_dir() and not base.is_symlink(),'缺少原图基准归档，不能跳过图片核验。')
    copy=read(base/'task03abc_result.json')
    require(copy.get('clipboard_file_count')==n and copy.get('clipboard_owner_matches') is True,
            '历史复制报告未核实原图数量。')
    before=added.get('before_slots');slots=copy.get('slots')
    require(isinstance(before,list) and len(before)==n+1 and isinstance(slots,list) and len(slots)==n+1,
            '历史原图槽数量不一致。')
    digest,originals=read_baseline(ctx)
    with Image.open(root/'empty_slot_reference.png') as image:
        image.load();ref=image.convert('RGB')
    for i,((crop,was_orange),recorded,old) in enumerate(zip(originals,slots,before),1):
        require(not was_orange and old.get('orange_border') is False and recorded.get('rect')==old.get('rect'),
                '第'+str(i)+'张历史原图位置或状态不一致。')
        actual=classify(crop,ref)
        require(_same_preaddition_statistics(actual,recorded,old),
                '第'+str(i)+'张历史原图快照与提交前记录不一致。')
    require(slots[-1].get('state')==before[-1].get('state')=='placeholder',
            '历史图片末尾加号不一致。')
    return digest

def _overlay_thumbnail_match(baseline, image, other_originals):
    """Compare above a detected orange footer; never treat it as saved proof.

    The footer may cover actual product details, so this is a conservative
    fallback: same geometry, most of the photo, strict pixel error, and no
    equally plausible other original in this batch. Saved-state checks and
    matching every generated image remain the caller's responsibility.
    """
    import numpy as np
    baseline=baseline.convert('RGB'); image=image.convert('RGB')
    if baseline.size != image.size:
        return False
    w,h=image.size
    if min(w,h)<70:
        return False
    def marker(im):
        a=np.asarray(im.crop((int(w*.66),int(h*.78),w-3,h-3)),dtype='int16')
        r,g,b=a[:,:,0],a[:,:,1],a[:,:,2]
        mask=(r>160)&(r-g>25)&(g-b>20)
        return int(mask.sum())>=15 and float(mask.mean())>=.02
    if not marker(image) or marker(baseline):
        return False
    margin=max(6,int(min(w,h)*.04))
    bottom=int(h*.78)
    if bottom-margin<40:
        return False
    def pixels(im):
        return np.asarray(im.crop((margin,margin,w-margin,bottom)).resize((64,48)),dtype='float32')
    current=pixels(image)
    def score(im):
        if im.size != (w,h):return None
        original=pixels(im.convert('RGB'))
        if min(float(original.std(axis=(0,1)).max()),float(current.std(axis=(0,1)).max()))<5:return None
        diff=np.abs(original-current)
        return float(diff.mean()),float((diff>25).mean())
    target=score(baseline)
    if target is None or target[0]>4.0 or target[1]>.045:
        return False
    for other in other_originals:
        candidate=score(other)
        if candidate is None or (candidate[0]<=4.0 and candidate[1]<=.045):
            return False
    return True

def normalize_original_rows(ctx,rows,captures,expected_digest=None):
    from erp_return import orange_border
    from next_product import Card,tile_evidence
    digest,originals=read_baseline(ctx,expected_digest)
    n=ctx['count'];require(len(rows)==len(captures) and len(rows)>=n+1,'图槽数量不符')
    result=[dict(row) for row in rows]
    for i,(baseline,was_orange) in enumerate(originals):
        image=captures[i]
        match=tile_evidence(baseline,Card(0,0,*baseline.size),image,Card(0,0,*image.size))
        if not match['matched']:
            others=[original for j,(original,_) in enumerate(originals) if j!=i]
            require(_overlay_thumbnail_match(baseline,image,others),
                    '第'+str(i+1)+'张原缩略图与归档前快照不一致')
        # A frame which was already orange in the archive baseline is not
        # automatically treated as original; leave it ambiguous and stop.
        require(not was_orange,'第'+str(i+1)+'张原图原有橙框，不能自动判断是否已提交')
        result[i]['raw_orange_border']=bool(rows[i]['orange_border'])
        result[i]['orange_border']=False
        if rows[i].get('state')=='uncertain':
            result[i]['original_visual_state']='uncertain'
            result[i]['state']='image_candidate'
            result[i]['candidate_basis']='verified_original_baseline_match'
        result[i]['original_baseline_matched']=True
    return result,digest
