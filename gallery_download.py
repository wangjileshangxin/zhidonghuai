"""Guarded ordered multi-image download from the observed Doubao carousel.
Mouse-only, one verified tooltip click at a time, no resend/ERP side effects.
"""
import time
from pathlib import Path
from image_stage import require,FORMATS
from generation_watch import inspect_frame,MAX_REVEAL_ATTEMPTS
from gallery_vision import (layout,arrows,same_layout,same_strip,hover_card,full_card,
                            card_points,tooltip,pan_shift,placeholder_tile)
from batch_paste import now
MAX_GALLERY_COUNT=20
MAX_PAGE_WAIT=45
PAGE_WAIT_SECONDS=90

def wait_original_strip(base,info,away,sleep):
    # Retry observation only. Never replace the verified reference with a new tile.
    for attempt in range(14):
        frame,current=away(info)
        if same_strip(base,frame,current):
            if not attempt:return frame,current
            sleep(.25)
            frame,current=away(current)
            if same_strip(base,frame,current):return frame,current
        if attempt<13:sleep(.45)
    raise RuntimeError('轮播持续变化，未再次点击，保留已下载图片。')

def gallery_session(ctx,ob,cid,folder,before,out,save,wait,snapshot,sleep=time.sleep):
    """Called from the visual_download job lock after checking job and chat."""
    count=ctx['count'];templates=ctx['root']/'generation_templates'
    require(2<=count<=MAX_GALLERY_COUNT,'本版横向轮播试运行上限为20张。')
    out.update(mode='horizontal_gallery',gallery_items=[],gallery_navigation=[],gallery_scans=[],gallery_waits=[])
    save();origin=None;last=None

    def capture():
        nonlocal origin,last
        frame,o=ob.frame(cid)
        v=inspect_frame(frame,count,templates)
        require(v['state']=='completion_candidate','轮播下载前未核实已完成生成及空闲输入框。')
        info=layout(frame,v,templates)
        if origin is None:origin=o
        require(origin==o and (last is None or same_layout(last,info)),'轮播区域位置改变，停止。')
        last=info
        return frame,info

    # Expose the latest response if a known vertical jump button is present.
    for _ in range(MAX_REVEAL_ATTEMPTS+1):
        fr,o=ob.frame(cid);v=inspect_frame(fr,count,templates)
        if v['state']!='result_below_view':break
        require(len(out['viewport_events'])<MAX_REVEAL_ATTEMPTS,'完整轮播仍被遮挡。')
        event={'at':now(),'intent':True,'method':v.get('scroll_method'),'dispatched':False}
        out['viewport_events'].append(event);save()
        event.update(ob.reveal_latest(cid,v,origin=o));save();sleep(1.1)
    frame,info=capture()
    def screen(p):return (origin[0]+p[0],origin[1]+p[1])
    def away(info):
        x,y,w,h=info['result_marker_rect'];s=info['scale']
        ob.move(screen((round(x+w+15*s),round(y+h/2))));sleep(.35)
        return capture()
    def move_to(p,delay):
        pt=screen(p);ob.move(pt);sleep(delay)
        f,i=capture();require(ob.pointer()==pt,'轮播悬停过程中鼠标移动。')
        return f,i
    def nav_click(base,info,direction):
        nav=arrows(base,info,templates);require(direction in nav,'翻页箭头未核实。')
        p=nav[direction]['point'];f,i=move_to(p,.3)
        other=arrows(f,i,templates).get(direction)
        require(other and all(abs(x-y)<=3 for x,y in zip(p,other['point'])),'翻页箭头位置改变。')
        require(snapshot(folder)==before,'轮播期间下载目录发生变化。')
        event={'direction':direction,'at':now(),'point':screen(p),'dispatched':False}
        out['gallery_navigation'].append(event);save()
        ob.click_gallery_arrow(screen(p),cid);event['dispatched']=True;save()
        # Read-only polling: never click again to "try" if motion is uncertain.
        deadline=time.monotonic()+PAGE_WAIT_SECONDS
        for attempt in range(MAX_PAGE_WAIT):
            if time.monotonic()>=deadline:break
            sleep(.65);a,j=away(i)
            d=pan_shift(base,a,j) if direction=='right' else pan_shift(a,base,j)
            if d:
                sleep(.3);b,k=capture()
                if same_strip(a,b,k):
                    d2=pan_shift(base,b,k) if direction=='right' else pan_shift(b,base,k)
                    if d2 and abs(d2-d)<=3:
                        event.update(shift=d2,settled=True);save();return b,k,d2
            out['phase']='gallery_wait_pan';event['wait_attempts']=attempt+1;save()
        raise RuntimeError('轮播翻页未取得唯一重叠图片位移，停止；不重复点击。')

    frame,info=away(info)
    # Recovery may start mid-gallery. Return to first page while verifying
    # overlapping pixels. No image downloads before this is confirmed.
    for _ in range(count+1):
        if 'left' not in arrows(frame,info,templates):break
        frame,info,_=nav_click(frame,info,'left')
    else:raise RuntimeError('轮播无法回到起点。')
    offset=0;known=[];hashes={f['sha256'] for f in ctx['files']}
    anchor=None;expected_shift=None
    for page in range(count+2):
        # A page can report completion while its tiles are still downloading
        # or re-rendering. Restart only the read-only hover scan, never a
        # navigation or download click. The prior page remains the anchor.
        deadline=time.monotonic()+PAGE_WAIT_SECONDS
        for attempt in range(MAX_PAGE_WAIT):
            if time.monotonic()>=deadline:
                raise RuntimeError('轮播缩略图等待超过90秒，已保留下载图片，不重复点击。')
            frame,info=away(info);base=frame;nav=arrows(base,info,templates)
            sleep(.65);stable,si=capture()
            reason=None
            if not same_strip(base,stable,si):
                reason='strip_loading'
            elif anchor is not None:
                shift=pan_shift(anchor,stable,si)
                if not shift or abs(shift-expected_shift)>3:
                    reason='overlap_not_reconfirmed'
            l,t,r,b=info['strip'];s=info['scale'];cards=[]
            if reason is None:
                step=max(1,round(90*s))
                for x in range(l+round(45*s),r-round(42*s),step):
                    if any(a[0]+10*s<=x<=a[2]-10*s for a in cards):continue
                    hover,hi=move_to((x,info['hover_y']),.45)
                    rect=hover_card(base,hover,hi,(x,info['hover_y']))
                    if rect and full_card(rect,hi,nav,offset):
                        if not any(abs(rect[0]-a[0])<=8*s for a in cards):cards.append(rect)
                    cleared,ci=away(info)
                    if not same_strip(base,cleared,ci):
                        reason='strip_changed_during_scan';break
                    if rect and full_card(rect,hi,nav,offset) and placeholder_tile(base,rect):
                        reason='gray_placeholder';break
                if reason is None and not cards:
                    reason='no_stable_cards'
                # Recheck the navigation state after a full sweep.
                if reason is None and set(arrows(cleared,ci,templates))!=set(nav):
                    reason='navigation_changed'
                if reason is None:
                    sleep(.65);confirmed,_=capture()
                    if not same_strip(base,confirmed,info):reason='strip_changed_after_scan'
            if reason is None:break
            out['phase']='gallery_wait_tiles'
            out['gallery_waits'].append({'page':page+1,'attempt':attempt+1,'reason':reason,'at':now(),'downloaded_count':len(known)})
            save();sleep(1.5)
        else:
            raise RuntimeError('轮播缩略图仍在加载、灰色占位或重叠位置未稳定；已保留下载图片，不重复点击。')
        out['phase']='gallery_scan';save()
        cards.sort();new=[]
        for rect in cards:
            start=rect[0]-l+offset;end=rect[2]-l+offset
            old=next((item for item in known if abs(item['left']-start)<=11*s),None)
            if old:
                require(abs(old['right']-end)<=18*s,'重叠图片的边界不一致。')
                continue
            if known and start<known[-1]['right']-10*s:
                # Partly exposed edge of a previously seen card: no click.
                continue
            prior=new[-1][1] if new else (known[-1]['right'] if known else 0)
            require(-10*s<=start-prior<=26*s,'轮播图片顺序或间距不明确，可能漏图，停止。')
            new.append((start,end,rect))
        out['gallery_scans'].append({'page':page+1,'offset':offset,'visible_full_cards':len(cards),'new_cards':len(new),'right_arrow':bool(nav.get('right'))});save()
        require(len(known)+len(new)<=count,'可见结果数超过本批预期，不下载额外图片。')
        if 'right' not in nav:
            require(len(known)+len(new)==count,'轮播可见结果数与本批原图数不一致；停止，保留已下载图片。')
        require(new or 'right' in nav,'没有找到本批图片。')
        for start,end,rect in new:
            cleared,ci=wait_original_strip(base,info,away,sleep)
            x=(rect[0]+rect[2])//2;hover,hi=move_to((x,ci['hover_y']),.5)
            got=hover_card(base,hover,hi,(x,ci['hover_y']))
            require(got and all(abs(a-b)<=8*s for a,b in zip(got,rect)),'下载前卡片边界未复核。')
            proof=None
            for pt in card_points(rect,hi,hover,templates):
                f,i=move_to(pt,.8)
                proof=tooltip(f,rect,pt,i,templates)
                if not proof:continue
                f2,i2=capture()
                require(ob.pointer()==screen(pt) and bool(tooltip(f2,rect,pt,i2,templates)),'原图下载提示未稳定。')
                # The pointer must still be within the same card and the
                # hover gradient still covers the same horizontal extent.
                again=hover_card(base,f2,i2,pt)
                require(again and abs(again[0]-rect[0])<=8*s and abs(again[2]-rect[2])<=8*s,'原图按钮未归属已核实卡片。')
                require(snapshot(folder)==before,'下载点击前目录发生变化。')
                item={'index':len(known)+1,'left':start,'right':end,'page':page+1,'click_point':screen(pt),'visual':proof,'click_intent':True,'status':'intent'}
                out['gallery_items'].append(item);out.update(click_intent=True,phase='gallery_download_click');save()
                ob.click_download(screen(pt),cid)
                item['status']='click_dispatched_unverified';out['phase']='wait_new_file';save()
                src,raw,meta=wait(folder,before,hashes)
                require(meta['sha256'] not in hashes,'下载了原图或本批重复图片。')
                result=ctx['job']/('scheme_b_result_'+str(item['index']).zfill(3)+FORMATS[meta['format']])
                with result.open('xb') as stream:stream.write(raw)
                hashes.add(meta['sha256']);item.update(status='download_file_observed',download_file=str(result),source_file=str(src),source_name=src.name,metadata=meta)
                known.append(item);out['downloaded_count']=len(known);out['phase']='gallery_scan';save()
                # The just-completed file is the only acceptable new file.
                cur=snapshot(folder);key=src.name.casefold()
                require(set(cur)==set(before)|{key} and key not in before and all(cur[k]==v for k,v in before.items()),'新下载后目录出现其他变化。')
                before=cur
                break
            require(proof is not None,'未找到与当前卡片相符的下载原图提示，停止。')
        if 'right' not in nav:
            require(len(known)==count,'未完整下载本批图片。')
            out.update(status='download_file_observed',phase='complete',actual_result_count_verified=True,finished_at=now());save();return out
        require(len(known)<count,'已达到本批数量但轮播仍有后续图片；不自动回传。')
        f,i=wait_original_strip(base,info,away,sleep)
        anchor=f;frame,info,shift=nav_click(f,i,'right');expected_shift=shift;offset+=shift
    raise RuntimeError('轮播翻页次数已达上限，停止。')
