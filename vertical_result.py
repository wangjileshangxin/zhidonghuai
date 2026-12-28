"""Stacked square cards above the fixed-turn footer. Caller verifies token separately."""
from pathlib import Path
import numpy as np
from PIL import Image
from generation_vision import match,grayscale
from image_stage import require,FORMATS
from batch_paste import now
import time

def locate(gray,x,y,s,count,templates):
    l=max(0,x-round(45*s));t=max(0,y-round(215*s))
    q=match(gray[t:y-round(110*s),l:x+round(230*s)],np.array(Image.open(Path(templates)/'result_actions.png').convert('L')),s)
    if not q or q[0]<.93:return
    u,v,w,h=q[1];ax=l+u;ay=t+v
    side=round(260*s);step=round(276*s);left=ax-round(2*s)
    if left<10 or left+side+10>=gray.shape[1]:return
    def card(i):
        top=ay-round(323*s)-step*i
        if top<10:return
        margin=round(16*s);d=max(4,round(6*s))
        horizontal=gray[top-d:top+d+1,left+margin:left+side-margin]
        if not horizontal.size:return
        scores=(horizontal<252).mean(axis=1)
        if scores.max()<.78:return
        top=top-d+int(scores.argmax())
        for e in (left,left+side):
            stripe=gray[top+margin:top+round(.64*side),e-d:e+d+1]
            if (stripe<252).mean(axis=0).max()<.8:return
        a=gray[top+margin:top+round(.62*side),left+margin:left+side-margin]
        if (a<205).mean()<.012 or a.std()<12:return
        return (left,top,left+side,top+side)
    cards=[card(i) for i in range(count)]
    if not all(cards) or card(count):return
    cards.reverse()
    return dict(vertical_cards=cards,scale=s,result_marker_rect=(left,cards[0][1],side,1),
                result_actions_rect=(ax,ay,w,h),marker_kind='stacked_cards')

def download(ctx,ob,cid,folder,before,out,save,wait,snapshot,info,origin,base):
    from gallery_vision import tooltip,card_points
    templates=ctx['root']/'generation_templates'
    rects=info['vertical_cards'];s=info['scale']
    def screen(p):return tuple(a+b for a,b in zip(origin,p))
    def capture(p):
        f,o=ob.frame(cid)
        require(o==origin and ob.pointer()==screen(p) and ob.vertical_info==info,'竖排图位置或鼠标已变化')
        for x,y,r,b in rects:
            region=np.s_[y+10:y+int((b-y)*.48),x+10:r-10]
            require((np.abs(f[region].astype(float)-base[region])>30).mean()<.01,'下载前图片内容变化')
        return f
    require(len(rects)==ctx['count'],'竖排数量不符')
    out.update(mode='vertical_cards',gallery_items=[]);save()
    hashes={e['sha256'] for e in ctx['files']}
    for idx,rect in enumerate(rects,1):
        x,y,r,b=rect
        center=((x+r)//2,(y+b)//2)
        ob.move(screen(center));time.sleep(.45);hover=capture(center)
        points=[(x+round(k*s),b-round(24*s)) for k in (99,62,98,100)]
        proof=None
        for p in dict.fromkeys(points+card_points(rect,info,hover,templates)):
            ob.move(screen(p));time.sleep(.8)
            f=capture(p)
            proof=tooltip(f,rect,p,info,templates)
            if not proof:continue
            require(tooltip(capture(p),rect,p,info,templates),'下载原图提示变化')
            break
        require(proof,'第%d张竖排图没有出现可核验的下载原图提示，未点击'%idx)
        require(snapshot(folder)==before,'下载目录意外变化')
        item=dict(index=idx,click_point=screen(p),visual=proof,click_intent=True,status='intent')
        out['gallery_items'].append(item);out.update(click_intent=True,phase='vertical_download_click');save()
        ob.click_download(screen(p),cid)
        item.update(status='click_dispatched_unverified');save()
        src,raw,meta=wait(folder,before,hashes)
        require(meta['sha256'] not in hashes,'原图或重复图')
        dst=ctx['job']/('scheme_b_result_%03d'%idx+FORMATS[meta['format']])
        with dst.open('xb') as fp:fp.write(raw)
        hashes.add(meta['sha256'])
        item.update(status='download_file_observed',metadata=meta,source_file=str(src),source_name=src.name,download_file=str(dst))
        out.update(downloaded_count=idx);save()
        after=snapshot(folder);key=src.name.casefold()
        require(key not in before and set(after)==set(before)|{key} and all(after[k]==v for k,v in before.items()),'下载目录出现其他变化')
        before=after
    out.update(status='download_file_observed',phase='complete',actual_result_count_verified=True,finished_at=now());save()
    return out
