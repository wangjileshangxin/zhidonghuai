"""Visible-grid navigation driven by the current red selection.
Only the anchor may be clipped. Click complete, observed cards only.
"""
import time
from dataclasses import dataclass
from pathlib import Path

class NavigationStopped(RuntimeError):
    pass

class SelectionNotVisible(NavigationStopped):
    """Only a missing outline may trigger a read-only scroll search."""

def require(ok, message):
    if not ok: raise NavigationStopped(message)

@dataclass(frozen=True)
class Card:
    x: int
    y: int
    w: int
    h: int
    @property
    def center(self):return self.x+self.w//2,self.y+self.h//2
    @property
    def box(self):return self.x,self.y,self.x+self.w,self.y+self.h

def verified_predecessor(row):
    # A navigation link is not a successful product submission.
    return row.get('status')=='completed' or (
        row.get('status')=='skipped' and bool(row.get('skip_reason'))
        and row.get('navigation_intent') is True and row.get('navigation_verified') is True
        and bool(row.get('next_product_id')))

def near(a,b,tolerance=4):
    return max(abs(x-y) for x,y in zip(a.box,b.box))<=tolerance

def _rectangles(mask,shapes=None):
    """Find rectangular outlines from long straight pixel runs (numpy only).
    Pair the outer upper/lower edges and independently check both vertical sides.
    """
    import numpy as np
    # A true card outline may be drawn at pixel (0,0) of the native
    # gallery. Padding only the analysis mask with one false pixel allows
    # examining those real edges without inventing an edge on clipped photos.
    mask=np.pad(mask.astype(bool,copy=False),1,mode='constant',constant_values=False)
    H,W=mask.shape;tops=[];bottoms={}
    # A line shorter than the minimum run cannot start or end a box.
    for y in np.flatnonzero(mask.sum(axis=1)>=55).tolist():
        runs=np.flatnonzero(np.diff(np.r_[False,mask[y],False]))
        for x,end in zip(runs[::2],runs[1::2]):
            w=int(end-x);x=int(x)
            if not (55<=w<=min(W-2,650) and x>=1 and end<W):continue
            if shapes and not any(abs(w-s.w)<=max(5,s.w*.065) for s in shapes):continue
            if mask[y-1,x:end].mean()<.30:tops.append((x,y,w))
            if mask[y+1,x:end].mean()<.30:bottoms.setdefault(x,[]).append((y,w))
    out=[]
    for x,y,w in tops:
        for bx in range(x-3,x+4):
            for by,bw in bottoms.get(bx,[]):
                h=by-y+1
                if not (55<=h<=min(H-2,650) and .55<=w/h<=2.1 and abs(bw-w)<=4):continue
                if shapes and not any(abs(w-s.w)<=max(5,s.w*.065) and abs(h-s.h)<=max(5,s.h*.065) for s in shapes):continue
                p=mask[y:by+1,x:x+w];m=min(4,w//8,h//8)
                edges=(p[:m,:].mean(axis=1).max(),p[-m:,:].mean(axis=1).max(),p[:,:m].mean(axis=0).max(),p[:,-m:].mean(axis=0).max())
                if min(edges)<.83 or p[m:-m,m:-m].mean()>.70:continue
                card=Card(x-1,y-1,w,h)
                if not any(near(card,c,5) for c in out):out.append(card)
    return sorted(out,key=lambda c:(c.y,c.x))

def _surface_cards(a,shape,known):
    """Find real thumbnail edges when a thin grey stroke disappears on resize.

    Require four measured transitions to a shared list background, at least
    two surviving grey sides, and registration with an existing card.
    """
    import numpy as np
    if not shape or not known:return []
    # Sample the gallery gutters. Do not segment a white canvas or photo.
    sample=a[::7,::7].reshape(-1,3)
    colors,counts=np.unique(sample,axis=0,return_counts=True)
    r,g,b=colors.T
    likely=np.flatnonzero((counts>=.18*len(sample))&(r>=208)&(r<=g)&(g<=b)&(b-r>=4)&(b-r<=32))
    if len(likely)!=1:return []
    bg=(a==colors[likely[0]]).all(axis=2)
    pad=np.pad(bg,1,constant_values=True)
    edge=~bg & (pad[1:-1,:-2]|pad[1:-1,2:]|pad[:-2,1:-1]|pad[2:,1:-1])
    found=[]
    for c in _rectangles(edge,[shape]):
        if any(near(c,d,5) for d in known):continue
        if not any(abs(c.x-d.x)<=3 or abs(c.y-d.y)<=3 for d in known+found):continue
        l,t,x,y=c.box
        if abs(c.w-shape.w)>3 or abs(c.h-shape.h)>3 or y>=a.shape[0]:continue
        # Clipped edges at a viewport boundary must have a physical rim.
        sides=(a[t,l:x],a[y-1,l:x],a[t:y,l],a[t:y,x-1])
        def grey(line):
            rgb=np.median(line,axis=0)
            return (80<=min(rgb) and max(rgb)<=215 and np.ptp(rgb)<=30
                    and (np.max(abs(line-rgb),axis=1)<=5).mean()>=.94)
        strokes=[grey(line) for line in sides]
        if sum(strokes)<2 or (t==0 and not strokes[0]) or (l==0 and not strokes[2]):continue
        if bg[t+3:y-3,l+3:x-3].mean()>.10:continue
        found.append(c)
    return found

def _outlines(frame, shape=None, *, allow_missing=False, reference=None):
    import numpy as np
    a=np.asarray(frame.convert('RGB'),dtype='int16');r,g,b=a[:,:,0],a[:,:,1],a[:,:,2]
    red=(r>=160)&(g<=145)&(b<=145)&(r-g>=45)&(r-b>=45)
    selected=_rectangles(red)
    # A warm-coloured banner can join the two vertical selection lines.
    # Scan pure UI red in BOTH axes independently of the broad photo mask.
    # The column scan still needs four real edges; it tolerates a short
    # interruption of the top or bottom stroke. Never join separate cards.
    pure=(r>=220)&(g<=55)&(b<=55)
    rims=[Card(c.y,c.x,c.h,c.w) for c in _rectangles(pure.T)]
    for c in _rectangles(pure):
        if not any(near(c,d,3) for d in rims):rims.append(c)
    def inside(d,c):
        return (c.x<=d.x and c.y<=d.y and d.x+d.w<=c.x+c.w and d.y+d.h<=c.y+c.h)
    outer=[c for c in rims if all(inside(d,c) or near(c,d,3) for d in rims)]
    if len(outer)==1 and all(inside(d,outer[0]) or near(d,outer[0],3) for d in selected):
        selected=outer
    elif len(rims)>1:
        raise NavigationStopped('商品列表出现多个完整红框，无法唯一定位，未点击。')
    require(len(selected)<=1,'商品列表出现多个完整红框，无法唯一定位，未点击。')
    if not selected and not allow_missing:
        raise SelectionNotVisible('当前商品的完整红框不在列表可见区域。')
    s=selected[0] if selected else None
    shapes=[reference] if reference else ([s or shape] if s or shape else None)
    lo,hi=a.min(axis=2),a.max(axis=2)
    gray=(hi-lo<=23)&(lo>=80)&(hi<=235)
    other=_rectangles(gray,shapes)
    # Neutral outlines take on the colour of the adjacent photo. Recover
    # the thin rim only where a mid-tone line borders the light gallery.
    # Still require all four actual edges, never extrapolate a missing card.
    light=(30*r+59*g+11*b+50)//100
    bg=np.pad(light>225,1,constant_values=True)
    rim=(light>=150)&(light<=192)&(hi-lo<=120)&(
        bg[1:-1,:-2]|bg[1:-1,2:]|bg[:-2,1:-1]|bg[2:,1:-1])
    for c in _rectangles(rim,shapes):
        if any(near(c,d,5) for d in other):continue
        l,t,x,y=c.box
        edges=(light[t,l:x],light[y-1,l:x],light[t:y,l],light[t:y,x-1])
        if all(line.std()<=9 for line in edges):other.append(c)
    if reference or s:
        other.extend(_surface_cards(a,reference or s,other))
    if s is None:return None,other
    def disjoint(c):return c.x+c.w<=s.x+3 or s.x+s.w<=c.x+3 or c.y+c.h<=s.y+3 or s.y+s.h<=c.y+3
    return s,[s]+[c for c in other if disjoint(c)]

def detect_cards(frame):
    return _outlines(frame)

def aligned_pair(before,target,after,selected):
    # A moved grid must match two consecutive, individually unique cards.
    def pair(frame,end):
        _,cards=_outlines(frame,end,allow_missing=True)
        if end not in cards:return None
        left=[c for c in cards if abs(c.y-end.y)<=4 and 0<=end.x-c.x-c.w<=22]
        if len(left)!=1:return None
        return left[0],cards
    a=pair(before,target);b=pair(after,selected)
    if not a or not b:return False
    def close(f,x,g,y):
        import numpy as np
        def sample(im,c):return np.asarray(im.crop(c.box).convert("RGB").resize((16,16)),dtype=float)
        return abs(sample(f,x)-sample(g,y)).mean()<12
    for old,new in ((target,selected),(a[0],b[0])):
        if abs(old.w-new.w)>16 or abs(old.h-new.h)>8:return False
        if not similar_tile(before,old,after,new):return False
        if any(c!=new and close(before,old,after,c) for c in b[1]):return False
        if any(c!=old and close(after,new,before,c) for c in a[1]):return False
    return True

def verified_grid_target(before,target,after,selected):
    # Require a unique match and at least one matching adjacent card.
    import numpy as np
    def context(frame,end):
        _,cards=_outlines(frame,end,allow_missing=True)
        if end not in cards:return None
        cards.sort(key=lambda c:(round((c.y-end.y)/max(1,end.h)),c.x))
        i=cards.index(end)
        return cards,i
    a=context(before,target);b=context(after,selected)
    if not a or not b:return False
    def sample(im,c):
        x,y,w,h=c.x,c.y,c.w,c.h
        return np.asarray(im.crop((x+6,y+6,x+w-6,y+h-6)).convert('RGB').resize((16,16)),dtype=float)
    def match(x,y):
        if abs(x.w-y.w)>18 or abs(x.h-y.h)>10:return False
        left=sample(before,x);right=sample(after,y)
        if abs(left-right).mean()>14:return False
        if any(c!=y and abs(left-sample(after,c)).mean()<10 for c in b[0]):return False
        if any(c!=x and abs(right-sample(before,c)).mean()<10 for c in a[0]):return False
        return similar_tile(before,x,after,y)
    if not match(target,selected):return False
    for delta in (-1,1):
        i=a[1]+delta;j=b[1]+delta
        if 0<=i<len(a[0]) and 0<=j<len(b[0]) and match(a[0][i],b[0][j]):return True
    return False

def shifted_target(before,target,after,selected,digest):
    # Only a vertical realignment of the unique exact target is acceptable.
    if not digest or before.size!=after.size or abs(selected.x-target.x)>5:return False
    if (selected.w,selected.h)!=(target.w,target.h):return False
    for frame,card in ((before,target),(after,selected)):
        if tile_bytes(frame,card)!=digest:return False
        _,cards=_outlines(frame,card,allow_missing=True)
        if [c for c in cards if tile_bytes(frame,c)==digest]!=[card]:return False
    return True

def same_slot_arrival(plan,frame,selected,cards):
    """Proof from both recorded interiors at their exact slots, without another click."""
    prior,goal=plan.selected,plan.target
    if (not goal or not plan.selected_hash or not plan.target_hash or prior.y<0 or
            selected!=goal or frame.size!=tuple(plan.size) or prior not in cards or
            plan.selected_hash==plan.target_hash):return False
    if tile_bytes(frame,goal)!=plan.target_hash or tile_bytes(frame,prior)!=plan.selected_hash:return False
    if not similar_tile(frame,goal,frame,goal):return False
    try:
        if choose_next(prior,cards,frame.size)!=goal:return False
    except NavigationStopped:return False
    return not any(c!=goal and tile_bytes(frame,c)==plan.target_hash for c in cards)

def _selection_for_plan(frame,plan):
    """Read a marker, permitting a broken horizontal stroke only with a bound slot."""
    try:
        marker,cards=detect_cards(frame)
        return marker,cards,False
    except SelectionNotVisible:
        if plan is None or not plan.target or frame.size!=plan.size:raise
        import numpy as np
        t=plan.target
        if min(t.w,t.h)<55 or min(t.x,t.y)<0 or t.x+t.w>frame.width or t.y+t.h>frame.height:raise
        a=np.asarray(frame.convert('RGB'))
        red=(a[:,:,0]>=220)&(a[:,:,1]<=55)&(a[:,:,2]<=55)
        # Only use rails at the actual outside edges of the intended column.
        # A single line, a coloured photo or another possible pair is ambiguous.
        cols=np.flatnonzero(red.sum(axis=0)>=.6*t.h)
        if len(cols)<2 or np.min(abs(cols-t.x))>2 or np.min(abs(cols-t.x-t.w+1))>2:raise
        if any(min(abs(x-t.x),abs(x-t.x-t.w+1))>3 for x in cols):raise
        rails=red[:,max(0,t.x-2):t.x+3].any(axis=1)&red[:,t.x+t.w-3:t.x+t.w+2].any(axis=1)
        runs=np.flatnonzero(np.diff(np.r_[False,rails,False]))
        spans=[(int(y),int(end)) for y,end in zip(runs[::2],runs[1::2]) if .6*t.h<=end-y<=1.15*t.h]
        if len(spans)!=1:raise
        y,end=spans[0]
        marker=Card(t.x,y,t.w,end-y)
        if not _covers_slot(marker,t):raise
        region=red[y:end,t.x:t.x+t.w]
        if max(region[:3].mean(axis=1).max(),region[-3:].mean(axis=1).max())<.85:raise
        return marker,[],True

def _slot_offsets(before, frame, pair):
    """Estimate the common row translation from both pictures, never the rim."""
    import numpy as np
    radius=min(c.h for c in pair)//3
    samples=[]
    for c in pair:
        # Keep the sampled pixels visible for every tested translation.
        y0=max(c.y+6,radius)
        y1=min(c.y+c.h-6,frame.height-radius)
        if y1-y0<c.h//3:return []
        box=(c.x+6,y0,c.x+c.w-6,y1)
        ref=np.asarray(before.crop(box).convert('RGB'),dtype=np.int16)[::3,::4]
        strip=np.asarray(frame.crop((box[0],y0-radius,box[2],y1+radius)).convert('RGB'),dtype=np.int16)
        samples.append((ref,strip,y1-y0))
    def score(i):
        return sum(float(np.abs(a-b[i:i+h:3,::4]).mean()) for a,b,h in samples)
    best=min(range(2*radius+1),key=score)-radius
    return [0] if not best else [0,best]

def _project(c,dy,size):
    top=max(0,c.y+dy)
    end=min(size[1],c.y+c.h+dy)
    if end-top<2*c.h/3:return None
    return Card(c.x,top,c.w,end-top)

def _slot_matches(before,frame,slot,dy,marker=None):
    """Compare the very same source pixels even if the list clipped a row."""
    live=_project(slot,dy,frame.size)
    if live is None:return False
    ref=Card(live.x,live.y-dy,live.w,live.h)
    if similar_tile(before,ref,frame,live):return True
    if marker is None:return False
    # The selection stroke itself can be painted over the interior.
    # Exclude only thin pure-red strokes, never a whole banner or photo.
    import numpy as np
    from PIL import Image,ImageDraw
    mask=Image.new('1',frame.size)
    ImageDraw.Draw(mask).rectangle((marker.x,marker.y,marker.x+marker.w-1,marker.y+marker.h-1),outline=1,width=3)
    a=np.asarray(frame.crop(live.box).convert('RGB')).copy()
    red=(a[:,:,0]>=220)&(a[:,:,1]<=55)&(a[:,:,2]<=55)&np.asarray(mask.crop(live.box))
    if not red.any():return False
    b=np.asarray(before.crop(ref.box).convert('RGB'))
    a[red]=b[red]
    local=Card(0,0,live.w,live.h)
    return similar_tile(Image.fromarray(b),local,Image.fromarray(a),local)

def _covers_slot(marker,slot):
    if not slot:return False
    x,y,r,b=marker.box
    l,t,u,v=slot.box
    w=max(0,min(r,u)-max(x,l));h=max(0,min(b,v)-max(y,t))
    return (w>=.65*max(marker.w,slot.w) and h>=.60*max(marker.h,slot.h)
            and l<=marker.center[0]<u and t<=marker.center[1]<v)

def _edge_support(frame,c):
    """Measure red strokes on the original slot, independently of rectangle extraction."""
    import numpy as np
    p=np.asarray(frame.crop(c.box).convert('RGB'))
    red=(p[:,:,0]>=215)&(p[:,:,1]<=64)&(p[:,:,2]<=64)
    lines=(red[:3].mean(1),red[-3:].mean(1),red[:,:3].mean(0),red[:,-3:].mean(0))
    return [int(round(float(line.max())*100)) for line in lines]

def _photo_score(source,photo):
    """Check that textured content matches under a small fit or fill resize."""
    import numpy as np
    def sample(im,w,h):
        x=(im.width-w)/2;y=(im.height-h)/2
        return np.asarray(im.convert('RGB').resize((40,40),box=(x,y,x+w,y+h)),dtype='float32')
    def crops(im):
        w,h=im.size
        for scale in (.82,.86,.90,.94,.98):
            yield sample(im,w*scale,h*scale)
            yield sample(im,min(w,h)*scale,min(w,h)*scale)
    best=1.
    targets=list(crops(photo))
    for a in crops(source):
        if a.std((0,1)).max()<14:continue
        for b in targets:
            if b.std((0,1)).max()<14:continue
            d=np.abs(a-b)
            if d.mean()>15 or (d>45).mean()>.12:continue
            x=a-a.mean((0,1));y=b-b.mean((0,1))
            best=min(best,1-float((x*y).sum()/np.sqrt((x*x).sum()*(y*y).sum())))
    return best

def _registered_next(before,t,frame,selected,cards,dy):
    """At a row end use the observed next-row destination, never projected clicks."""
    if frame.width-t.x-t.w>t.w*.35:return choose_next(selected,cards,frame.size)
    _,old=_outlines(before,reference=t,allow_missing=True)
    below=[c for c in old if c.y>=t.y+t.h-4]
    if not below:return choose_next(selected,cards,frame.size)
    first=min(c.y for c in below)
    leading=[c for c in below if abs(c.y-first)<=4 and c.x<=t.w*.35]
    require(len(leading)==1 and t.h-4<=first-t.y<=2.35*t.h,
            '点击前的下一排首件位置不明确，未点击。')
    expected=leading[0]
    projected=_project(expected,dy,frame.size)
    rows=[c for c in cards if c.y>=selected.y+selected.h-4]
    if not rows or not projected:return None
    first_y=min(c.y for c in rows)
    matches=[c for c in rows if abs(c.y-first_y)<=4 and c.x<=t.w*.35]
    require(len(matches)==1 and near(matches[0],projected,5) and
            similar_tile(before,expected,frame,matches[0]),'当前商品已核实，下一排首件位置或图片变化，未点击。')
    return matches[0]

def _registered_pair(plan,before,frame,marker,check,detail):
    """Prove arrival without requiring any gray outline in the current frame."""
    a,t=plan.selected,plan.target
    if before is None or abs(a.y-t.y)>4 or not _covers_slot(marker,t):return None
    if (tile_bytes(before,a)!=plan.selected_hash or tile_bytes(before,t)!=plan.target_hash or
            before.size!=frame.size):return None
    _,old=_outlines(before,reference=t,allow_missing=True)
    if t not in old or a not in old:return None
    if any(c!=t and tile_bytes(before,c)==plan.target_hash for c in old):return None
    for dy in _slot_offsets(before,frame,(a,t)):
        slot=_project(t,dy,frame.size)
        if not _covers_slot(marker,slot):continue
        top,bottom,left,right=_edge_support(frame,slot)
        check.update(edge_top=top,edge_bottom=bottom,edge_left=left,edge_right=right,
                     offset_y=dy,reason='marker')
        if min(left,right)<65 or max(top,bottom)<80:continue
        previous=_project(a,dy,frame.size)
        if not previous or min(_edge_support(frame,previous)[2:])>=65:continue
        # Only a stable, identifiable predecessor establishes the same list.
        check['reason']='prior_photo'
        prior_ok=_slot_matches(before,frame,a,dy)
        if not prior_ok and not dy:
            prior_ok=_photo_score(before.crop(a.box),frame.crop(a.box))<.035
        check['prior_match']=prior_ok
        if not prior_ok:
            peers=[c for c in old if c.x<a.x and abs(c.y-a.y)<=4]
            if sum(_slot_matches(before,frame,c,dy) for c in peers)<2:continue
        check['reason']='target_photo'
        target_ok=_slot_matches(before,frame,t,dy,marker)
        check['target_match']=target_ok
        # The last card may shrink vertically to make room for its title.
        # Validate the painted rectangle, never infer the next click from it.
        if (not target_ok and prior_ok and not dy and bottom<20 and top>=85
                and abs(marker.x-t.x)<=2 and abs(marker.y-t.y)<=2 and abs(marker.w-t.w)<=2
                and .80*t.h<=marker.h<=t.h-6 and min(_edge_support(frame,marker))>=90):
            live=frame.crop(marker.box)
            score=_photo_score(before.crop(t.box),live)
            if score<=.045 and not any(c!=t and _photo_score(before.crop(c.box),live)<score+.05 for c in old):
                slot=marker
                target_ok=True
                check.update(target_match=True,refit=True)
        mode='pair'
        if not (target_ok and prior_ok):
            # A redrawn banner or a new fit mode may change the outer image.
            # Require both a textured common core and independent native detail.
            core=Card(t.x+t.w//8,t.y+t.h//5,t.w*3//4,t.h*3//5)
            if detail is None:continue
            if not target_ok and not _slot_matches(before,frame,core,dy):
                if dy or min(top,bottom,left,right)<85 or not prior_ok:continue
                if _photo_score(before.crop(t.box),frame.crop(t.box))>.07:continue
            check['reason']='detail_photo'
            photo=detail()
            if photo is None:continue
            score=_photo_score(before.crop(t.box),photo)
            if score>.065:continue
            if any(c!=t and _photo_score(before.crop(c.box),photo)<score+.05 for c in old):continue
            mode='detail'
        check['reason']='duplicate'
        if any(c!=t and _project(c,dy,frame.size) and
               tile_bytes(frame,_project(c,dy,frame.size))==plan.target_hash for c in old):continue
        # A changed visible successor signals a reordered list. A missing
        # outline alone is inconclusive and is handled when planning a move.
        if dy and frame.width-t.x-t.w<=t.w*.35:
            try:nxt=choose_next(t,old,before.size)
            except NavigationStopped:nxt=None
            if nxt and _project(nxt,dy,frame.size) and not _slot_matches(before,frame,nxt,dy):
                check['reason']='list_changed'
                continue
        check.update(slot_verified=True,slot_mode=mode,reason='matched',effective=vars(slot))
        return slot,[slot]
    return None

def _resolve_slot(plan,before,frame,marker,check):
    """Use pre-click geometry for image identity and independent gray cards for navigation."""
    a,t=plan.selected,plan.target
    if (not a or not t or not plan.selected_hash or not plan.target_hash or
            plan.selected_hash==plan.target_hash or tuple(plan.size)!=frame.size or
            not _covers_slot(marker,t)):return None
    pair=(a,t)
    if any(c.x<0 or c.y<0 or c.w<55 or c.h<55 or c.x+c.w>frame.width or
           c.y+c.h>frame.height for c in pair):return None
    # Only immediate neighbours, including a verified wrap to the next row.
    if not (abs(a.y-t.y)<=max(5,a.h*.05) and 0<=t.x-a.x-a.w<=a.w*.42 or
            frame.width-a.x-a.w<=a.w*.35 and t.x<=a.w*.35 and a.h*.95<=t.y-a.y<=a.h*2.35):
        return None
    check.update(slot_verified=False,reference_available=before is not None,reason='reference')
    def hashes(im):
        return tile_bytes(im,a)==plan.selected_hash and tile_bytes(im,t)==plan.target_hash
    if before is None:
        if not hashes(frame):return None
        offsets=[0]
    else:
        if before.size!=frame.size or not hashes(before):return None
        offsets=_slot_offsets(before,frame,pair)
    _,peers=_outlines(frame,reference=t,allow_missing=True)
    peers=[c for c in peers if c!=marker]
    for dy in offsets:
        selected=_project(t,dy,frame.size)
        if not _covers_slot(marker,selected):continue
        if before is None:
            if not all(similar_tile(frame,c,frame,c) for c in pair):continue
        elif not (_slot_matches(before,frame,a,dy) and _slot_matches(before,frame,t,dy,marker)):continue
        # Never turn a projected neighbour into a click target. All actual
        # destinations must be complete outlines observed in this frame.
        if any(_covers_slot(c,selected) or tile_bytes(frame,c)==plan.target_hash for c in peers):continue
        if before is not None:
            _,old_cards=_outlines(before,reference=t,allow_missing=True)
            if t not in old_cards or any(c!=t and tile_bytes(before,c)==plan.target_hash for c in old_cards):continue
        cards=[selected]+peers
        if dy and selected.h<t.h:
            # A clipped row can anchor a wrap, never an inferred click.
            if frame.width-t.x-t.w>t.w*.35:continue
            row=[c for c in old_cards if c.x<t.x and abs(c.y-t.y)<=max(5,t.h*.05)]
            if not row or not all(_slot_matches(before,frame,c,dy) for c in row):continue
            for c in row:
                p=_project(c,dy,frame.size)
                if not any(near(p,q,5) for q in cards):cards.append(p)
            try:
                nxt=choose_next(selected,cards,frame.size)
                expected=choose_next(t,old_cards,before.size)
            except NavigationStopped:continue
            projected=_project(expected,dy,frame.size) if expected else None
            if not (nxt and nxt in peers and projected and near(nxt,projected,5)
                    and similar_tile(before,expected,frame,nxt)):continue
        else:
            prior=_project(a,dy,frame.size)
            if not prior or not any(near(prior,c,5) for c in peers):continue
            try:
                if choose_next(next(c for c in peers if near(prior,c,5)),cards,frame.size)!=selected:continue
            except NavigationStopped:continue
        check.update(slot_verified=True,reason='matched',slot_mode='translated' if dy else 'fixed',
                     effective=vars(selected),offset_y=dy)
        return selected,cards
    return None

def _scroll_offset(before,after):
    """Prove a single vertical translation within the same native gallery.

    Sample possible offsets first, then validate the full overlapping area
    without the scrollbar. Uniform backgrounds and repeated rows prove nothing.
    """
    import numpy as np
    require(before.size==after.size,'滚动时列表尺寸变化，未点击。')
    w,h=before.size
    margin=max(16,round(w*.04))
    require(w>2*margin+40 and h>80,'商品列表可见区域过小。')
    a=np.asarray(before.convert('RGB'),dtype=np.int16)[:,4:w-margin]
    b=np.asarray(after.convert('RGB'),dtype=np.int16)[:,4:w-margin]
    keep=max(36,round(.17*h))
    stride=max(1,a.shape[1]//80)
    # The top of the later frame must be present in the earlier one.
    aa=a[:,::stride];bb=b[:,::stride]
    matches=[]
    for dy in range(1,h-keep+1):
        overlap=h-dy
        probe=np.abs(aa[dy::5]-bb[:overlap:5])
        if probe.mean()>4 or (probe>25).mean()>.04:continue
        x=a[dy:];y=b[:overlap]
        if min(x.std(),y.std())<10:continue
        # Flat horizontal rules alone do not establish row identity.
        if (np.ptp(x[:,:,1],axis=1)>45).sum()<max(10,overlap*.10):continue
        diff=np.abs(x-y)
        if diff.mean()<=3 and (diff>25).mean()<=.025:
            matches.append((float(diff.mean()),dy))
    require(matches,'滚动前后没有足够的相同商品画面，不能确定下一排。')
    score,offset=min(matches)
    require(all(abs(d-offset)<=1 or cost>score+1 for cost,d in matches),
            '滚动前后有多处重复图像，无法唯一确认下一排。')
    return offset

def _adjacent_row(anchor, visible, offset, size):
    """Match a full, observed first-column tile back to the verified red row."""
    s=anchor.selected
    require(size==anchor.size and size[0]-s.x-s.w<=s.w*.35,
            '原红框不在行末，不能跳过右侧商品。')
    first=[c for c in visible if c.x<=s.w*.30 and
           abs(c.w-s.w)<=5 and abs(c.h-s.h)<=5 and
           s.h<=c.y+offset-s.y<2*s.h]
    require(len(first)==1,'不能唯一核实紧邻下一排的第一件商品。')
    c=first[0]
    require(c.y+c.h<=size[1],'下一排商品尚未完整显示，未点击。')
    return c

def choose_next(selected,cards,size):
    """Next complete card in row-major order; never jump an unverified gap."""
    W,H=size;s=selected;tol=max(5,round(s.h*.05));xtol=max(5,round(s.w*.05))
    require(sum(c==s for c in cards)==1,'红框卡片不唯一。')
    row=sorted([c for c in cards if abs(c.y-s.y)<=tol],key=lambda c:c.x)
    require(all(row[i+1].x-row[i].x>=s.w-xtol for i in range(len(row)-1)),'同一行卡片重叠或识别歧义。')
    idx=row.index(s)
    if idx+1<len(row):
        nxt=row[idx+1];gap=nxt.x-(s.x+s.w)
        require(-xtol<=gap<=s.w*.42,'红框右侧疑似存在未识别卡片，不能跳过。')
        return nxt
    if W-(s.x+s.w)>s.w*.35:return None
    below=sorted([c for c in cards if c.y>=s.y+s.h-tol],key=lambda c:(c.y,c.x))
    if not below:return None
    y0=below[0].y
    require(s.h-tol<=y0-s.y<=2.35*s.h,'下一行距离异常或中间行未识别。')
    candidates=sorted([c for c in below if abs(c.y-y0)<=tol],key=lambda c:c.x)
    left=row[0];first=candidates[0]
    require(left.x<=s.w*.35 and first.x<=s.w*.35 and abs(first.x-left.x)<=xtol,'无法确定下一行的第一件商品。')
    require(all(-xtol<=row[i+1].x-row[i].x-row[i].w<=s.w*.42 for i in range(len(row)-1)),'本行布局不连续。')
    return first

def price_anchored(rows,width):
    """Trust only leading USD amount in the small band below the card."""
    import re,unicodedata
    for box,text,score in rows or []:
        t=unicodedata.normalize('NFKC',str(text)).strip()
        if float(score)<.84 or len(box)!=4:continue
        if min(p[0] for p in box)>width*.28:continue
        if re.match(r'^\$?\s*\d[\d,]*\.\d{2}(?:\s|$|\+)',t):return True
    return False

def tile_bytes(frame,card):
    import hashlib
    x,y,w,h=card.x,card.y,card.w,card.h
    im=frame.crop((x+6,y+6,x+w-6,y+h-6)).convert('RGB')
    return hashlib.sha256(im.tobytes()).hexdigest()

def blue_price(frame,c):
    """Look for the short blue glyph run at the leading edge of a price band."""
    import numpy as np
    y=c.y+c.h
    if y<0 or frame.height-y<15:return False
    a=np.asarray(frame.crop((c.x,y,c.x+c.w,min(frame.height,y+round(c.h*.20)))).convert('RGB'),dtype='int16')
    r,g,b=a.transpose(2,0,1)
    mask=(b>=115)&(b-r>=68)&(b-g>=50)&(r<139)
    rows,cols=np.where(mask)
    if len(cols)<26:return False
    w,h=int(cols.max()-cols.min()+1),int(rows.max()-rows.min()+1)
    if not (cols.min()<=max(5,c.w*.045) and .15*c.w<=w<=.72*c.w and
            .04*c.h<=h<=.16*c.h and .08<len(cols)/(w*h)<.74):return False
    # Reject single blue bars/icons, even when they are left aligned.
    strokes=(mask.sum(axis=0)>=2).astype('int8')
    return int((np.diff(np.r_[0,strokes,0])==1).sum())>=3

def clipped_row(frame,anchor):
    """Recognize the two-column EGallery after the top of the selected row scrolls out.
    The right-hand U and its grey peer must both terminate above the next row.
    """
    import numpy as np
    w,h=anchor.w,anchor.h
    if not (w>=90 and h>=75 and 2*w<frame.width<2.36*w and
            w<=anchor.x<=w*1.24 and 0<=frame.width-anchor.x-w<=w*.26):return
    a=np.asarray(frame.convert('RGB'),dtype='int16')
    r,g,b=a.transpose(2,0,1)
    red=(r>=217)&(g<=62)&(b<=62)
    x=anchor.x
    ends=np.flatnonzero(red[:,x:x+w].mean(axis=1)>.93)
    if not len(ends) or ends[-1]-ends[0]>3:return
    bottom=int(ends[-1])+1
    if not max(12,.08*h)<=bottom<h:return
    if not (red[:bottom,x:x+3].any(axis=1).mean()>.94 and
            red[:bottom,x+w-3:x+w].any(axis=1).mean()>.94):return
    # Edge must start at the exact selected column, not a red photo strip.
    if red[bottom-1,x-3:x].any() or red[bottom-1,x+w:x+w+3].any():return
    selection,cards=_outlines(frame,anchor,allow_missing=True)
    if selection is not None:return
    cards=[c for c in cards if abs(c.w-w)<=3 and abs(c.h-h)<=3]
    left=[c for c in cards if c.x<=.10*w and .14*h<=c.y-bottom<=.90*h]
    if len(left)!=1:return
    target=left[0]
    if not 2<=x-target.x-target.w<=.20*w:return
    if any(c.y<target.y-4 for c in cards):return
    other=[c for c in cards if abs(c.y-target.y)<=3 and abs(c.x-x)<=3]
    if len(other)!=1 or target.y+target.h+15>frame.height:return
    gray=(a.max(axis=2)-a.min(axis=2)<=35)&(a.min(axis=2)>=80)&(a.max(axis=2)<=222)
    if gray[max(0,bottom-2):bottom+1,target.x:target.x+target.w].mean(axis=1).max()<.89:return
    current=Card(x,bottom-h,w,h)
    if not all(blue_price(frame,c) for c in (current,target,other[0])):return
    if not similar_tile(frame,target,frame,target):return
    return current,target,other[0]

def matches_clipped_anchor(old,card,frame,visible):
    """Compare only the visible bottom of the old product, never the whole moving grid."""
    import numpy as np
    if old.size!=frame.size or (card.x,card.w,card.h)!=(visible.x,visible.w,visible.h):return False
    end=visible.y+visible.h
    if card.y<0 or card.y+card.h>old.height or end<12:return False
    def strip(im,c):
        bottom=c.y+c.h
        return np.asarray(im.crop((c.x+4,bottom-end,c.x+c.w-4,bottom-3)).convert('RGB'),dtype='int16')
    d=np.abs(strip(old,card)-strip(frame,visible))
    return d.mean()<=5 and (d>30).mean()<=.05

@dataclass(frozen=True)
class Plan:
    product_id:str
    window:tuple
    grid:tuple
    selected:Card
    target:object
    target_hash:object
    size:tuple
    selected_hash:object=None

class GridNavigator:
    def __init__(self,root,sleep=time.sleep,clock=time.monotonic,diagnostic_dir=None):
        self.root=Path(root);self.sleep=sleep;self.clock=clock
        self.diagnostic_dir=Path(diagnostic_dir) if diagnostic_dir is not None else None
        self.progress=lambda **kw:None
        self.stop=lambda:False
        self._planned=None
        self._slot_binding=None
        self._expected_neighbor=None
        self.arrival_check={}
        self._price_proofs=set()
        self._style_ready=None
    def _control(self,erp,aid,typ=None):
        erp.guard();g=erp.g;hs=[];g.EnumChildWindows(erp.h,lambda h,_:hs.append(h) or True,None)
        controls=[]
        for h in dict.fromkeys(hs):
            if not g.IsWindowVisible(h) or not g.IsWindowEnabled(h):continue
            try:inf=erp.wrap(h).element_info
            except Exception:continue
            if erp.attr(inf,"automation_id")==aid and (typ is None or erp.attr(inf,"control_type")==typ):controls.append(h)
        require(len(controls)==1,"没有唯一可见控件："+aid)
        return {"hwnd":controls[0],"rect":list(g.GetWindowRect(controls[0]))}
    def _grab(self,erp,node,label):
        from task03_capture import checked_grab
        from PIL import ImageGrab
        return checked_grab(erp.g,node,node["rect"],erp.guard,lambda b:ImageGrab.grab(bbox=b,all_screens=True),{},label,attempts=3,on_obstructed=lambda:erp.park_pointer("grid_obstructed")).convert("RGB")
    def _read(self,erp):
        from adaptive_wait import is_hung
        erp.guard();require(not is_hung(erp.h),'智赢窗口正在加载或无响应。')
        erp.park_pointer('batch_grid')
        if erp.product_id is not None:erp.nodes()
        grid=self._control(erp,'grid','ZYing.UI.EGallery')
        frame=self._grab(erp,grid,'batch_product_grid')
        if erp.product_id is not None:erp.nodes()
        return grid,frame
    def _price(self,frame,card):
        from adaptive_wait import get_ocr_engine
        import numpy as np
        x,y,w,h=card.x,card.y,card.w,card.h
        bottom=y+h;end=min(frame.height,bottom+max(20,int(h*.28)))
        if end-bottom<15:return False
        band=frame.crop((x,bottom,x+w,end))
        engine=get_ocr_engine()
        # Some selected cards render the blue price at a slightly different
        # size; the adjacent gray cost can also confuse OCR. Keep the same
        # confidence/left-anchor gate, but try the leading price alone.
        leading=band.crop((0,0,min(w,max(65,round(w*.52))),min(band.height,max(18,round(h*.16)))))
        for part,scale in ((band,2),(leading,3),(band,3)):
            enlarged=part.resize((part.width*scale,part.height*scale))
            rows,_=engine(np.asarray(enlarged)[:,:,::-1].copy())
            if price_anchored(rows,enlarged.width):return True
        return False
    def _price_key(self,frame,c):
        # The red selection outline is outside the hash. Include any visible
        # portion of the price as well as the full interior and row position.
        y=c.y+c.h
        return (frame.size,c,tile_bytes(frame,c),frame.crop((c.x,y,c.x+c.w,min(y+25,frame.height))).tobytes())

    def _priced(self,frame,c):
        if frame.height-c.y-c.h<25 and self._price_key(frame,c) in self._price_proofs:return True
        # The amount is not used to choose the item. On the known two-column
        # layout, two aligned blue price bands are stronger than one OCR hit.
        if 2*c.w<frame.width<2.36*c.w and blue_price(frame,c):
            _,cards=_outlines(frame,c,allow_missing=True)
            row=sorted([t for t in cards if abs(t.y-c.y)<=3 and abs(t.w-c.w)<=3
                        and abs(t.h-c.h)<=3],key=lambda t:t.x)
            if (len(row)==2 and c in row and row[0].x<=.10*c.w and
                2<=row[1].x-row[0].x-row[0].w<=.20*c.w and
                all(blue_price(frame,t) for t in row)):return True
        return self._price(frame,c)

    def _ensure_price(self,e,frame,c,stop):
        if self._priced(frame,c):return True
        if not 0<=frame.height-c.y-c.h<25:return False
        # On a short gallery one whole wheel notch can move the card top
        # out of view before exposing its price. Read the actual price band
        # across the measured overlap, then restore the exact original view.
        self.progress(detail='价格位于列表下沿，正在滚动核对并还原位置')
        self._check_page(e)
        grid,old=self._read(e)
        require(old.tobytes()==frame.tobytes(),'核对价格前列表发生变化。')
        self._wheel(e,grid,-1,stop)
        other,down=self._read(e)
        require(other==grid and self.total(e)==self.list_total,'查看价格时列表已改变，未点击。')
        shift=_scroll_offset(old,down)
        shifted=Card(c.x,c.y-shift,c.w,c.h)
        require(shifted.y+c.h>=30,'商品图片与价格重叠区域不足。')
        valid=self._price(down,shifted)
        self._wheel(e,grid,1,stop)
        again,restored=self._read(e)
        require(again==grid and restored.tobytes()==frame.tobytes(),'核实价格后列表未回到原位，未点击。')
        self._check_page(e)
        if valid:self._price_proofs.add(self._price_key(frame,c))
        return valid

    def _detail_photo(self,erp):
        """Read the first image belonging to this verified native Sale only."""
        try:
            sale,children,scroll=erp.nodes()
            if sale['aid']!=erp.product_id or sale['hwnd']!=erp.sale_hwnd:return None
            panels=[n for n in children if n['aid']=='epic' and n['type']=='ZYing.UI.EPic' and n['enabled']]
            if len(panels)!=1:return None
            panel=panels[0]
            photos=sorted((n for n in children if n['type']=='ZYing.UI.EImage' and n['enabled']
                           and erp.g.GetParent(n['hwnd'])==panel['hwnd']),key=lambda n:(n['rect'][1],n['rect'][0]))
            if len(photos)<2:return None
            pic=photos[0];x,y,r,b=pic['rect']
            if not (55<=r-x<=650 and 55<=b-y<=650):return None
            for node in (panel,scroll):
                l,t,u,v=node['rect']
                if not (l<=x<r<=u and t<=y<b<=v):return None
            image=self._grab(erp,pic,'arrival_first_photo')
            erp.nodes()
            return image
        except (RuntimeError,ValueError,KeyError,TypeError,AttributeError,OSError):return None

    def _prove(self,erp,plan,before,frame,marker,check):
        a,t=plan.selected,plan.target
        # A rectangle detector can clip the top banner even though the outer
        # four strokes are present. Verify the actual painted perimeter first.
        direct=(before is not None and a and t and a.y>=0 and t.y>=0 and
                frame.size==plan.size==before.size and _covers_slot(marker,t) and
                a.x>=0 and 0<=t.x-a.x-a.w<=a.w*.42 and abs(a.y-t.y)<=4 and
                t.x+t.w<=frame.width and max(a.y+a.h,t.y+t.h)<=frame.height and
                plan.target_hash!=plan.selected_hash and min(_edge_support(frame,t))>=85)
        if direct:
            check.update(reference_available=True,slot_verified=False,reason='reference')
            proof=_registered_pair(plan,before,frame,marker,check,lambda:self._detail_photo(erp))
            if proof:return proof
        alternative={}
        proof=_resolve_slot(plan,before,frame,marker,alternative)
        if not direct or proof:check.update(alternative)
        if proof or direct or not check.get('reference_available'):return proof
        return _registered_pair(plan,before,frame,marker,check,lambda:self._detail_photo(erp))

    def _snapshot(self,erp,*,verify_prices=True,need_next=True):
        grid,frame=self._read(erp)
        bound=self._slot_binding if self._slot_binding and self._slot_binding[0]==erp.product_id else None
        try:s,cards,partial=_selection_for_plan(frame,bound[1] if bound else None)
        except SelectionNotVisible as exc:
            exc.view=(grid,frame)
            raise
        check={}
        if bound:
            _,prior,before=bound
            if frame.size==prior.size and _covers_slot(s,prior.target):
                proof=self._prove(erp,prior,before,frame,s,check)
                require(proof is not None,'当前位置的两张商品图片未能再次核实，未点击。')
                s,cards=proof
        if need_next and check.get('slot_mode') in ('pair','detail'):
            _,peers=_outlines(frame,reference=prior.target,allow_missing=True)
            cards=[s]+[c for c in peers if not _covers_slot(c,s)]
            target=_registered_next(before,prior.target,frame,s,cards,check['offset_y'])
        else:target=choose_next(s,cards,frame.size) if need_next else None
        if target and target.y>s.y+s.h//2 and target.y+target.h+15>frame.height:
            target=None
        if verify_prices:
            require(self._priced(frame,s),'红框下方价格锚点未核实，停止。')
            if target is not None:require(self._priced(frame,target),'下一卡片下方价格锚点未核实，停止。')
        plan=Plan(erp.product_id,(erp.h,erp.pid),(grid['hwnd'],tuple(grid['rect'])),s,target,tile_bytes(frame,target) if target else None,frame.size,
                  tile_bytes(frame,s) if need_next else None)
        return plan,frame
    def total(self,erp):
        from task02b import parse_count
        n=self._control(erp,'lblTotal','ZYing.UI.ELoader')
        return parse_count(erp.attr(erp.wrap(n['hwnd']).element_info,'name'))
    def page_size(self,erp):
        import re
        try:
            nodes=erp.uia.window(handle=erp.h).wrapper_object().descendants()
            sizes={int(m.group(1)) for n in nodes if erp.attr(n.element_info,'automation_id')=='PSize'
                   for m in [re.search(r'每页\s*(\d+)\s*条',erp.attr(n.element_info,'name'))] if m}
            if len(sizes)==1:return sizes.pop()
        except Exception:pass
        return None
    def _paging(self,erp):
        from adaptive_wait import get_ocr_engine
        import numpy as np
        node=self._control(erp,'PTurn','ZYing.UI.ETurn')
        frame=self._grab(erp,node,'batch_paging')
        engine=get_ocr_engine()
        img=frame.resize((frame.width*3,frame.height*3))
        rows,_=engine(np.asarray(img)[:,:,::-1].copy())
        try:current,points=page_numbers(frame,rows,3)
        except NavigationStopped:
            rows=[]
            for c in pager_boxes(frame):
                # Read each exact bordered button independently when OCR
                # groups adjacent numbers into a single text run.
                part=frame.crop(c.box);part=part.resize((part.width*4,part.height*4))
                rr,_=engine(np.asarray(part)[:,:,::-1].copy())
                for box,word,score in rr or []:
                    rows.append(([(x/4+c.x,y/4+c.y) for x,y in box],word,score))
            current,points=page_numbers(frame,rows)
        return node,current,points
    def _act(self,erp,node,point,stop,action,before=lambda:None,*,revalidate=None):
        """One click/wheel dispatch. Wait only before any intent or click.
        Revalidate the original target after a transient mouse/window pause.
        """
        from erp_hover import mouse_buttons_down
        from adaptive_wait import is_hung
        g=erp.g;deadline=self.clock()+15;waited=False
        while True:
            require(not stop(),'已请求停止，未操作。')
            erp.guard()
            held=mouse_buttons_down();hung=is_hung(erp.h)
            if not held and not hung:break
            reason='鼠标按键仍处于按下状态' if held else '智赢窗口正在加载或无响应'
            require(self.clock()<deadline,reason+'，等待15秒仍未恢复，未点击。')
            waited=True;self.sleep(.25)
        if waited and revalidate is not None:revalidate()
        if erp.product_id is not None:erp.nodes()
        require(tuple(g.GetWindowRect(node['hwnd']))==tuple(node['rect']),'目标控件位置变化，未操作。')
        hit=g.WindowFromPoint(point)
        require(hit and (hit==node['hwnd'] or g.IsChild(node['hwnd'],hit)),'目标位置被遮挡，未操作。')
        # Do not wait or click after recording intent if anything changes.
        require(not stop(),'已请求停止，未操作。')
        require(not mouse_buttons_down(),'操作前鼠标按键被按下，未点击。')
        require(not is_hung(erp.h),'操作前智赢窗口再次无响应，未点击。')
        before();erp.guard()
        if erp.product_id is not None:erp.nodes()
        require(not stop(),'已请求停止，未点击。')
        require(not mouse_buttons_down(),'已记录意图但鼠标被按下，未点击。')
        require(not is_hung(erp.h),'已记录意图但智赢窗口无响应，未点击。')
        require(g.WindowFromPoint(point)==hit and tuple(g.GetWindowRect(node['hwnd']))==tuple(node['rect']),'操作前目标位置改变，未点击。')
        action();erp.park_pointer('after_batch_navigation')
    def _wheel(self,erp,grid,amount,stop):
        l,t,r,b=grid['rect'];point=(r-12,(t+b)//2)
        self._act(erp,grid,point,stop,lambda:erp.mouse.scroll(coords=point,wheel_dist=amount))
        self.sleep(.45)
    def _check_page(self,e):
        require(self.total(e)==self.list_total,'商品总数已变化，未切换。')
        if self.per_page and self.list_total<=self.per_page:return
        _,idx,_=self._paging(e)
        require(idx==self.page_index,'当前页码已改变，未切换。')

    def _visible_plan(self,e,stop,*,need_next=True):
        """Find the bound Sale's red card. Never click to recover a selection."""
        previous=None;seen=set();last_grid=None;missing=0;last_empty=None
        deadline=self.clock()+25
        for _ in range(22):
            require(not stop(),'已请求停止，未操作商品列表。')
            if self.clock()>=deadline:break
            try:
                plan,frame=self._snapshot(e,verify_prices=False,need_next=need_next)
            except SelectionNotVisible as exc:
                previous=None
                grid,frame=exc.view
                red,gray=_outlines(frame,allow_missing=True)
                if red or not gray:
                    last_empty=None;self.sleep(.35);continue
                # Do not scroll during a redraw or on an empty/loading list.
                import hashlib
                key=(grid['hwnd'],tuple(grid['rect']),hashlib.sha256(frame.tobytes()).digest())
                if key!=last_empty:
                    last_empty=key;self.sleep(.30);continue
                require(key not in seen and missing<8,
                        '回找红框时列表已到顶或位置重复，未点击。请让当前商品红框完整显示。')
                seen.add(key);missing+=1;last_empty=None
                self._check_page(e)
                self.progress(detail='正在左侧列表向上找回当前商品红框（第 '+str(missing)+' 次）')
                self._wheel(e,grid,1,stop);last_grid=grid
                continue
            except NavigationStopped as exc:
                if '多个完整红框' not in str(exc):raise
                previous=None;last_empty=None;self.sleep(.45);continue
            last_empty=None
            if plan==previous:
                if last_grid is not None:
                    require(plan.grid[0]==last_grid['hwnd'],'回找期间商品列表控件改变。')
                    self._check_page(e)
                return plan,frame
            previous=plan;self.sleep(.30)
        raise NavigationStopped('商品列表未稳定或未找到当前商品红框，未点击。')

    def _remember(self,plan,frame):
        self._planned=(plan,frame)
        # Only the most recent navigation frame per batch is needed. It is
        # never trusted without its saved product, coordinates and tile hash.
        if self.diagnostic_dir is not None and plan.selected_hash:
            try:
                self.diagnostic_dir.mkdir(parents=True,exist_ok=True)
                p=self.diagnostic_dir/'navigation_grid.png'
                tmp=p.with_suffix('.tmp')
                frame.save(tmp,format='PNG');tmp.replace(p)
            except OSError:pass

    def _prior_frame(self,checkpoint,plan,*,include_click=False):
        import re
        from PIL import Image
        from workflow_integrated import read
        uid=checkpoint.get('run_id');seen=set()
        while isinstance(uid,str) and re.fullmatch('[a-f0-9]{32}',uid) and uid not in seen and len(seen)<24:
            seen.add(uid);folder=self.root/'data'/'batch_history'/uid
            if folder.is_symlink():break
            paths=[folder/'navigation_grid.png',folder/'first_grid.png']
            if include_click:paths.insert(0,folder/'click_grid.png')
            for p in paths:
                try:
                    if p.is_symlink() or not p.is_file() or p.stat().st_size>12*1024*1024:continue
                    with Image.open(p) as im:
                        if im.size!=tuple(plan['size']) or im.width*im.height>=16000000:continue
                        f=im.convert('RGB')
                    pairs=[(plan[k],plan[k+'_hash']) for k in ('selected','target') if plan.get(k+'_hash')]
                    if pairs and all(tile_bytes(f,Card(**c))==want for c,want in pairs):return f
                except (OSError,KeyError,TypeError,ValueError):pass
            try:uid=read(folder/'report.json').get('resumed_from')
            except (OSError,ValueError,AttributeError):break
        return None

    def _restore_slot(self,checkpoint,expected):
        """Restore a verified transition after relaunch without re-clicking."""
        if self._slot_binding:return
        for row in reversed(checkpoint.get('products',[])[-2:]):
            if (row.get('navigation_verified') is not True or row.get('next_product_id')!=expected or
                    not (row.get('arrival_check') or {}).get('slot_verified')):continue
            prior=row.get('click_plan') or row.get('plan') or {}
            if prior.get('product_id')!=row.get('product_id') or not prior.get('target_hash'):return
            old=self._prior_frame(checkpoint,prior,include_click=True)
            saved=Plan(prior['product_id'],tuple(prior['window']),(prior['grid'][0],tuple(prior['grid'][1])),
                       Card(**prior['selected']),Card(**prior['target']),prior['target_hash'],tuple(prior['size']),prior.get('selected_hash'))
            if old is not None:self._slot_binding=(expected,saved,old)
            return

    def recover_arrival(self,checkpoint,stop):
        from copy_native_v39 import ERP
        rows=checkpoint['products'];prior=rows[-1].get('click_plan') or rows[-1]['plan']
        if not prior.get('target_hash') or not prior.get('target'):return None
        old=self._prior_frame(checkpoint,prior)
        target=Card(**prior['target'])
        if prior.get('product_id')!=rows[-1]['product_id']:return None
        saved=Plan(prior['product_id'],tuple(prior['window']),(prior['grid'][0],tuple(prior['grid'][1])),
                   Card(**prior['selected']),target,prior['target_hash'],tuple(prior['size']),prior.get('selected_hash'))
        if old is None and rows[-1].get('click_plan'):
            import re
            from PIL import Image
            uid=checkpoint.get('run_id','')
            if not re.fullmatch('[a-f0-9]{32}',uid):return None
            file=self.root/'data'/'batch_history'/uid/'click_grid.png'
            if file.is_file():
                if file.is_symlink() or file.stat().st_size>12*1024*1024:return None
                with Image.open(file) as im:
                    if im.size!=saved.size or im.width*im.height>=16000000:return None
                    old=im.convert('RGB')
                if tile_bytes(old,target)!=prior['target_hash']:return None
                if target not in _outlines(old,target,allow_missing=True)[1]:return None
        else:
            if old is None:return None
            S,C=detect_cards(old)
            if S!=Card(**prior['selected']) or choose_next(S,C,old.size)!=target:return None
        prior_check=rows[-1].get('arrival_check') or checkpoint.get('arrival_check') or {}
        previous=None
        for _ in range(2):
            if stop():return None
            e=ERP(self.root)
            if (prior_check.get('gate')=='resume_position' and prior_check.get('candidate_product_id')
                    and prior_check['candidate_product_id']!=e.product_id):return None
            if e.product_id in {r['product_id'] for r in rows}:return None
            if self.total(e)!=checkpoint['list_total']:return None
            self.list_total=checkpoint['list_total'];self.per_page=self.page_size(e)
            if not self.per_page or len(rows)%self.per_page==0:return None
            self.page_index=len(rows)//self.per_page+1;self.page_start=(self.page_index-1)*self.per_page
            self._check_page(e)
            grid,frame=self._read(e);sel,cards,partial=_selection_for_plan(frame,saved)
            same_view=((e.h,e.pid)==saved.window and (grid['hwnd'],tuple(grid['rect']))==saved.grid)
            exact=same_view and not partial and same_slot_arrival(saved,frame,sel,cards)
            self.arrival_check=dict(candidate_product_id=e.product_id,observed=vars(sel),same_grid=same_view,
                                    target_hash_match=tile_bytes(frame,sel)==saved.target_hash,gate='resume_position')
            proof=None
            if partial:self.arrival_check['partial_marker']=True
            if not exact and (partial or sel!=target) and (same_view or old is not None):
                proof=self._prove(e,saved,old,frame,sel,self.arrival_check)
            if proof:
                sel,cards=proof
            elif not exact and (partial or old is None or not verified_grid_target(old,target,frame,sel)):return None
            self.arrival_check['gate']='resume_price'
            if not self._priced(frame,sel):return None
            current=(e.product_id,tile_bytes(frame,sel),e.h,e.pid,grid['hwnd'],sel,e.sale_hwnd,tuple(grid['rect']))
            if previous and current!=previous:return None
            previous=current
            self.sleep(.25)
        if stop():return None
        self._slot_binding=(e.product_id,saved,old) if proof else None
        self.arrival_check['gate']='resume_verified'
        return current[:2]

    def resume_boundary(self,checkpoint,stop):
        """Resume a completed row without sending images/copy or clicking it again."""
        from copy_native_v39 import ERP
        rows=checkpoint['products'];last=rows[-1]
        arrived=last.get('navigation_verified') is True
        expected=last['next_product_id'] if arrived else last['product_id']
        require(not stop(),'已请求停止。')
        e=ERP(self.root)
        require(e.product_id==expected,'请保持中断商品 '+expected+' 的详情打开，未切换商品。')
        self.list_total=checkpoint['list_total'];self.per_page=self.page_size(e)
        require(type(self.per_page) is int and self.per_page>0,'无法核实每页数量。')
        offset=len(rows) if arrived else len(rows)-1
        self.page_index=offset//self.per_page+1;self.page_start=(self.page_index-1)*self.per_page
        self._check_page(e)
        self._style_ready=None
        self._restore_slot(checkpoint,expected)
        prior=last.get('plan') or {}
        if (not arrived and not last.get('navigation_intent') and not last.get('next_product_id')
                and prior.get('product_id')==expected and prior.get('selected_hash')
                and prior.get('selected') and self._right_column(len(rows))):
            grid,frame=self._read(e)
            anchor=Card(**prior['selected'])
            if list(frame.size)==list(prior.get('size') or ()) and clipped_row(frame,anchor):
                reference=self._prior_frame(checkpoint,prior)
                # With no saved frame, bind the outline to the same original
                # window, list control and detail ID. Never infer a new column.
                same_view=(tuple(prior.get('window',()))==(e.h,e.pid) and
                           prior.get('grid') and prior['grid'][0]==grid['hwnd'])
                if reference is not None or same_view:
                    plan=self._style_plan(e,grid,frame,anchor,reference)
                    if plan:
                        if prior.get('target_hash'):
                            self._expect_neighbor(expected,prior['target_hash'],reference,Card(**prior['target']))
                            self._verify_neighbor(plan,frame)
                        self._check_page(e)
                        self.progress(detail='断点仍在右列，已识别下排左侧商品，准备单击',navigation_mode='two_column_resume')
                        return plan
        plan,frame=self._visible_plan(e,stop)
        self._check_page(e)
        require(self._ensure_price(e,frame,plan.selected,stop),'当前红框的价格尚未核实，未点击。')
        require(prior.get('product_id')==last['product_id'],'原导航记录商品编号不一致。')
        if arrived:
            want=last.get('arrival_hash') or prior.get('target_hash')
            # A stroke over the photo can disappear between arrival and resume.
            # Accept a redraw only after re-proving both photos from the saved click.
            same_photo=bool(want and plan.selected_hash==want)
            if want and not same_photo and self._slot_binding:
                pid,source,before=self._slot_binding
                if (pid==expected and source.product_id==last['product_id'] and before is not None
                        and source.target_hash==(last.get('click_plan') or prior).get('target_hash')):
                    marker,_,_=_selection_for_plan(frame,source)
                    proof=self._prove(e,source,before,frame,marker,{})
                    same_photo=bool(proof and proof[0]==plan.selected)
            require(same_photo,'已切换商品的图片与原记录不一致，不再次点击。')
            return None
        # New plans record the current image. In V1.03 use the preceding
        # verified click's target, including a resize-aware historical match.
        old=None
        if prior.get('selected_hash') and plan.selected_hash!=prior['selected_hash']:
            old=self._prior_frame(checkpoint,prior)
        if prior.get('selected_hash'):
            require(plan.selected_hash==prior['selected_hash'] or
                    (old is not None and similar_tile(old,Card(**prior['selected']),frame,plan.selected)),
                    '红框缩略图与完成时的商品不一致，未点击。')
        elif len(rows)>1:
            prev=rows[-2];want=prev.get('arrival_hash') or (prev.get('plan') or {}).get('target_hash')
            if want!=plan.selected_hash:
                earlier,_,tile=self.predecessor_snapshot(checkpoint,prev,expected)
                require(similar_tile(earlier,tile,frame,plan.selected),
                        '红框商品与上一件已核实的目标不一致，未点击。')
        else:
            require(prior.get('target_hash') and prior['target_hash']==plan.target_hash,
                    '旧版首件缺少可核实的相邻商品图像，未点击。')
        if prior.get('target_hash') and prior['target_hash']!=plan.target_hash:
            if old is None:old=self._prior_frame(checkpoint,prior)
            self._expect_neighbor(expected,prior['target_hash'],old,Card(**prior['target']))
            if plan.target:self._verify_neighbor(plan,frame)
        self._remember(plan,frame)
        return plan

    def _expect_neighbor(self,pid,want,frame,card):
        # Preserve the original proof even when a resize pushes the target
        # below the fold. Never accept a later observation as its own proof.
        if self._expected_neighbor is None:
            self._expected_neighbor=(pid,want,frame,card)

    def _verify_neighbor(self,live,frame):
        if self._expected_neighbor is None:return
        pid,want,old,old_card=self._expected_neighbor
        require(pid==live.product_id and live.target is not None and
                (live.target_hash==want or (old is not None and similar_tile(old,old_card,frame,live.target))),
                '下一商品与原记录不一致。请恢复上次列表宽度后继续，未点击。')

    def _before_move(self,e,plan,stop):
        require(e.product_id==plan.product_id,'当前商品已变化，未操作。')
        if hasattr(self,'list_total'):require(self.total(e)==self.list_total,'当前筛选列表商品总数变化。')
        live,frame=self._visible_plan(e,stop)
        if live!=plan:
            require(live.window==plan.window and live.grid[0]==plan.grid[0] and
                    self._planned is not None and self._planned[0]==plan,
                    '智赢窗口或列表已改变，未点击。')
            old=self._planned[1]
            require(similar_tile(old,plan.selected,frame,live.selected),'布局变化后当前商品图片不一致。')
            if plan.target is not None:
                self._expect_neighbor(plan.product_id,plan.target_hash,old,plan.target)
                if live.target:self._verify_neighbor(live,frame)
            self._check_page(e)
        require(self._ensure_price(e,frame,live.selected,stop),'红框下方价格锚点未核实，停止。')
        if live.target:require(self._ensure_price(e,frame,live.target,stop),'下一卡片下方价格锚点未核实，停止。')
        return live,frame
    def _change_page(self,erp,target,stop,before):
        from copy_native_v39 import ERP
        page,cur,points=self._paging(erp)
        require(target in points and target!=cur,'无法唯一定位目标页码，未翻页。')
        again,cur2,pts2=self._paging(erp)
        require((page,cur,points)==(again,cur2,pts2),'页码显示未稳定。')
        x,y=points[target];l,t,_,_=page['rect'];point=(l+x,t+y)
        def revalidate():
            require(self._paging(erp)==(page,cur,points),'等待期间分页状态变化，未翻页。')
        self._act(erp,page,point,stop,lambda:erp.mouse.click(coords=point),before,revalidate=revalidate)
        deadline=self.clock()+45;prev=None
        while self.clock()<deadline:
            erp.guard()
            try:
                q=ERP(self.root,bind_product=False)
                require((q.h,q.pid)==(erp.h,erp.pid),'翻页后智赢窗口改变。')
                _,idx,_=self._paging(q)
                if idx==target and self.total(q)==self.list_total:
                    grid,frame=self._read(q)
                    try:first,_=first_card_rect(frame)
                    except NavigationStopped as err:
                        self._first_diag(frame,grid,'page_first_not_ready',error=str(err));raise
                    sig=(idx,grid['hwnd'],tuple(grid['rect']),first,tile_bytes(frame,first))
                    if prev==sig:return q
                    prev=sig
                else:prev=None
            except RuntimeError:prev=None
            self.sleep(.5)
        raise NavigationStopped('翻页后未核实目标页和第一件，禁止重试。')
    def _top(self,erp,stop):
        # Scroll up to a stable viewport; wheel targets only the native list.
        # Repeat while the list is moving, no coordinate hardcoding.
        import hashlib
        seen=set();unchanged=0;deadline=self.clock()+90
        while True:
            require(self.clock()<deadline,'90秒内未确认列表顶部。')
            grid,frame=self._read(erp)
            h=hashlib.sha256(frame.tobytes()).hexdigest()
            self._wheel(erp,grid,3,stop)
            newgrid,new=self._read(erp)
            require(grid==newgrid and self.total(erp)==self.list_total,'列表位置/数量改变，停止。')
            z=hashlib.sha256(new.tobytes()).hexdigest()
            if h==z:
                unchanged+=1
                if unchanged>=2:return
            else:
                require(z not in seen,'向上滚动出现循环，停止。')
                seen.add(h);unchanged=0
    def _first_diag(self,frame,grid,status,attempt=0,error='',card=None,red=None,pid=None,evidence=None):
        """Keep the actual gallery crop and last reason, even if selection fails.
        Diagnostic filenames are fixed inside the current batch, not user data.
        """
        if self.diagnostic_dir is None:return
        try:
            from core import write_json
            self.diagnostic_dir.mkdir(parents=True,exist_ok=True)
            if frame is not None:
                frame.save(self.diagnostic_dir/'first_grid.png')
                if status=='first_click_prepared':frame.save(self.diagnostic_dir/'first_before_click.png')
            record={
                'status':status,'attempt':attempt,'error':error,
                'grid':grid,'image_size':list(frame.size) if frame is not None else None,
                'candidate':list(card.box) if card else None,
                'red_selection':list(red.box) if red else None,
                'product_id':pid,'capture':'native_gallery_only','evidence':evidence}
            write_json(self.diagnostic_dir/'first_locator.json',record)
            if status=='first_click_prepared':write_json(self.diagnostic_dir/'first_before_click.json',record)
        except OSError:pass
    def _wait_first_ready(self,erp,stop,progress=lambda **kw:None):
        """Wait for two matching captures of a loaded, price-verified first card.
        No click is allowed while loading, geometry, or adjacent layout is uncertain.
        """
        deadline=self.clock()+30;attempt=0;previous=None;last_error='第一件尚未显示'
        while self.clock()<deadline:
            require(not stop(),'已请求停止，未点击第一件。')
            erp.guard()
            frame=None;grid=None
            attempt+=1
            try:
                grid,frame=self._read(erp)
                require(self.total(erp)==self.list_total,'商品列表数量变化。')
                card,red=first_card_rect(frame)
                require(self._price(frame,card),'第一件商品的价格文字未核实。')
                sig=(grid,card,red,tile_bytes(frame,card))
                if previous==sig:
                    self._first_diag(frame,grid,'first_card_verified',attempt,card=card,red=red)
                    return grid,frame,card,red
                previous=sig
                self._first_diag(frame,grid,'first_card_candidate',attempt,card=card,red=red)
            except NavigationStopped as e:
                last_error=str(e);previous=None
                self._first_diag(frame,grid,'waiting_first_card',attempt,last_error)
            progress(detail='定位首件：等待图片及价格稳定（第 '+str(attempt)+' 次）')
            self.sleep(.45 if previous else 1.0)
        raise NavigationStopped('等待第一件商品30秒仍未核实：'+last_error+'；请查看批次内 first_grid.png 和 first_locator.json。')
    def _first(self,erp,visited,stop,before,progress=lambda **kw:None):
        from copy_native_v39 import ERP,NoCurrentProductDetail
        grid,frame,card,red=self._wait_first_ready(erp,stop,progress)
        old=None;current=None
        try:current=ERP(self.root);old=current.product_id
        except NoCurrentProductDetail:
            # Empty selection is an expected list-only state. Distinguish it
            # from ambiguous multiple details or an identity/focus failure.
            self._first_diag(frame,grid,'no_detail_before_first_click',card=card,red=red)
        # When the user or a prior attempt has already selected the first item,
        # do not toggle it, reopen it, or click any other card.
        if old and red and near(red,card,5):
            require(old not in visited,'第一件已在本轮处理过，停止。')
            require((current.h,current.pid)==(erp.h,erp.pid),'智赢窗口身份变化。')
            current.nodes();self.sleep(.35)
            grid2,f2=self._read(current);c2,r2=first_card_rect(f2)
            require(grid2==grid and r2 and near(c2,r2,5) and similar_tile(frame,card,f2,c2) and self._price(f2,c2),'已打开的首件与红框不一致，未重复点击。')
            current.nodes()
            self._first_diag(f2,grid2,'reused_first_detail',card=c2,red=r2,pid=old)
            progress(detail='第一件商品已打开，直接继续：'+old)
            return old
        x,y=card.center;l,t,_,_=grid['rect'];point=(l+x,t+y)
        require(self.total(erp)==self.list_total,'商品列表数量变化。')
        # Reacquire the gallery after checking for a current detail: activating
        # a window can change the layout and the original card coordinates.
        again,fresh=self._read(erp);c3,r3=first_card_rect(fresh)
        require(again==grid and c3==card and r3==red and tile_bytes(fresh,c3)==tile_bytes(frame,card),'点击前首件位置变化，未点击。')
        self._first_diag(fresh,grid,'first_click_prepared',card=card,red=red)
        def revalidate():
            q,img=self._read(erp);c,r=first_card_rect(img)
            require(q==grid and c==c3 and r==r3 and tile_bytes(img,c)==tile_bytes(fresh,c3) and self.total(erp)==self.list_total,'等待期间首件商品或列表变化，未点击。')
        self._act(erp,grid,point,stop,lambda:erp.mouse.click(coords=point),before,revalidate=revalidate)
        progress(detail='已点击第一件，等待核对红框与商品编号')
        deadline=self.clock()+45;previous=None;attempt=0;last_reason='详情未稳定'
        while self.clock()<deadline:
            require(not stop(),'已请求停止，未处理商品。')
            erp.guard()
            attempt+=1
            try:
                q=ERP(self.root)
                require((q.h,q.pid)==(erp.h,erp.pid),'智赢窗口改变。')
                require(q.product_id not in visited,'点击第一件后出现已处理商品。')
                g,f=self._read(q);c,r=first_card_rect(f)
                # The first-item click may legitimately keep the current ID if
                # the detail was already open but the selection was not visible.
                # It is accepted only with the now visible matching red frame,
                # matching photo, live price, and two stable Sale identities.
                photo=tile_evidence(fresh,c3,f,c)
                evidence={'red_match':bool(r and near(c,r,5)),
                          'photo_match':photo['matched'],'photo':photo,
                          'price_match':self._price(f,c),
                          'same_grid_control':g['hwnd']==grid['hwnd'],
                          'same_list_total':self.total(q)==self.list_total}
                if all(evidence[k] for k in ('red_match','photo_match','price_match','same_grid_control','same_list_total')):
                    sig=(q.product_id,q.sale_hwnd,g['hwnd'],tuple(g['rect']),c,tile_bytes(f,c))
                    if previous==sig:
                        self._first_diag(f,g,'first_detail_verified',attempt,card=c,red=r,pid=q.product_id,evidence=evidence)
                        return q.product_id
                    previous=sig;last_reason='红框、缩略图、价格和商品编号已核实，等待第二帧稳定'
                    self._first_diag(f,g,'checking_first_detail',attempt,card=c,red=r,pid=q.product_id,evidence=evidence)
                else:
                    names={'red_match':'红框','photo_match':'缩略图','price_match':'价格','same_grid_control':'列表控件','same_list_total':'商品总数'}
                    last_reason='、'.join(names[k] for k in names if not evidence[k])+'未核实'
                    self._first_diag(f,g,'first_detail_not_matched',attempt,last_reason,c,r,q.product_id,evidence)
                    previous=None
            except (NoCurrentProductDetail,RuntimeError) as exc:
                last_reason=str(exc);previous=None
            progress(detail='核对首件：'+last_reason+'（第 '+str(attempt)+' 次）')
            self.sleep(.5)
        raise NavigationStopped('已点击第一件，但45秒内未核实：'+last_reason+'；不会再次点击，请查看批次首件定位报告。')
    def start(self,stop,before,progress):
        from copy_native_v39 import ERP
        e=ERP(self.root,bind_product=False)
        self.list_total=self.total(e);self.per_page=self.page_size(e);self.page_index=1
        if self.list_total==0:return None,0
        progress(detail='已识别列表共 '+str(self.list_total)+' 件；定位第一页')
        try:_,cur,points=self._paging(e)
        except RuntimeError:
            # On a single page the pager can be hidden; otherwise never guess.
            require(self.per_page is not None and self.list_total<=self.per_page,'无法核实当前页码，请提供分页控件报告；未点击商品。')
            cur=1
        if cur!=1:e=self._change_page(e,1,stop,lambda:before('返回第一页'))
        self._top(e,stop)
        pid=self._first(e,set(),stop,lambda:before('第一件商品'),progress)
        self.page_start=0
        return pid,self.list_total
    def _resume_current_once(self, expected, total, target, completed, previous_plan, stop):
        from copy_native_v39 import ERP
        require(not stop(),'已请求停止。')
        e=ERP(self.root)
        require(e.product_id==expected,'当前商品与中断任务不一致，未自动切换。')
        self.list_total=self.total(e)
        require(self.list_total==total,'筛选列表商品总数已变化，不能自动续跑。')
        self.per_page=self.page_size(e)
        try:_,cur,_=self._paging(e)
        except RuntimeError:
            require(self.per_page is not None and total<=self.per_page,'无法核实中断时的页码。')
            cur=1
        require(self.per_page is not None and self.per_page>0,'无法核实每页数量。')
        self.page_index=cur;self.page_start=(cur-1)*self.per_page
        require(self.page_start<=completed<self.page_start+self.per_page,'当前页与中断进度不一致。')
        need_next=completed+1<target
        b,_=self._visible_plan(e,stop,need_next=need_next)
        require(b.product_id==expected,'当前红框商品未稳定，不能续跑。')
        # When continuing through other products, keep the same next-card
        # fingerprint as the pre-interruption list checkpoint.
        if need_next:
            if isinstance(previous_plan,dict) and previous_plan.get('selected_hash'):
                require(previous_plan['selected_hash']==b.selected_hash,
                        '筛选列表或下一商品位置已变化，不能自动续跑。')
                if previous_plan.get('target') is None and previous_plan.get('target_hash') is None:
                    return expected,total
            require(isinstance(previous_plan,dict) and previous_plan.get('target_hash') and
                    b.target_hash==previous_plan['target_hash'],
                    '筛选列表或下一商品位置已变化，不能自动续跑。')
        return expected,total
    def resume_current(self,expected,total,target,completed,previous_plan,stop):
        # Re-bind a transiently recreated detail window for read-only checks.
        # No retry of a click is performed here.
        for attempt in range(6):
            try:return self._resume_current_once(expected,total,target,completed,previous_plan,stop)
            except ValueError as e:
                if attempt==5 or not any(x in str(e) for x in ('当前商品编号或详情已改变','尚未打开商品详情')):raise
                require(not stop(),'已请求停止。');self.sleep(.5)

    def checkpoint_snapshot(self,checkpoint,done):
        from workflow_integrated import read
        from PIL import Image
        import re
        plan=done.get('plan') or {};want=plan.get('target_hash')
        require(isinstance(want,str) and len(want)==64,'中断记录缺少下一商品图像校验。')
        uid=checkpoint.get('run_id');visited=set()
        while isinstance(uid,str) and re.fullmatch(r'[a-f0-9]{32}',uid) and uid not in visited and len(visited)<24:
            visited.add(uid);folder=self.root/'data'/'batch_history'/uid
            # Resumed runs store navigation_grid instead of first_grid.
            try:
                record=read(folder/'report.json')
                grid=folder/'navigation_grid.png'
                if (record.get('run_id')==uid and not folder.is_symlink()
                        and checkpoint.get('list_total')==record.get('list_total') and record.get('list_total')
                        and record.get('first_product_id')==checkpoint.get('first_product_id')==done['product_id']
                        and plan.get('product_id')==done['product_id']
                        and any(row.get('index')==1 and row.get('product_id')==done['product_id']
                                and row.get('plan')==plan for row in record.get('products',[]))
                        and not grid.is_symlink() and grid.is_file() and grid.stat().st_size<=10485760):
                    with Image.open(grid) as img:
                        if list(img.size)==plan['size']:
                            frame=img.convert('RGB')
                            a,b=Card(**plan['selected']),Card(**plan['target'])
                            if (tile_bytes(frame,a)==plan.get('selected_hash') and tile_bytes(frame,b)==want):
                                return frame,a,b
            except (OSError,ValueError,KeyError,TypeError,AttributeError):pass
            try:
                hist=read(folder/'report.json');meta=read(folder/'first_locator.json');p=folder/'first_grid.png'
                if (not p.is_symlink() and p.is_file() and p.stat().st_size<=10*1024*1024
                    and meta.get('status') in ('reused_first_detail','first_detail_verified')
                    and meta.get('product_id')==done['product_id']
                    and meta.get('grid',{}).get('hwnd')==plan['grid'][0]
                    and meta.get('grid',{}).get('rect')==plan['grid'][1]
                    and meta.get('image_size')==plan['size']):
                    with Image.open(p) as im:im.load();frame=im.convert('RGB')
                    old_selected=Card(**plan['selected']);old_target=Card(**plan['target'])
                    if (list(frame.size)==plan['size'] and meta.get('red_selection') in (list(old_selected.box),[old_selected.x,old_selected.y,old_selected.w,old_selected.h])
                        and tile_bytes(frame,old_target)==want):
                        return frame,old_selected,old_target
            except (OSError,ValueError,KeyError,TypeError,AttributeError):pass
            try:hist=read(folder/'report.json');uid=hist.get('resumed_from')
            except (OSError,ValueError,TypeError):break
        raise NavigationStopped('未找到可核实的原商品列表快照，不能自动切回待处理商品。')

    def predecessor_snapshot(self,checkpoint,previous,expected):
        """Find an independently bound image of the verified next card."""
        try:return self.checkpoint_snapshot(checkpoint,previous)
        except NavigationStopped:pass
        from workflow_integrated import read
        want=(previous.get('plan') or {}).get('target_hash')
        require(isinstance(want,str) and len(want)==64,'缺少上一商品的下一件图片记录。')
        base=self.root/'data'/'batch_history'
        for path in sorted(base.glob('*/report.json')):
            if path.is_symlink() or path.parent.is_symlink():continue
            try:
                r=read(path)
                if (r.get('run_id')!=path.parent.name or r.get('first_product_id')!=checkpoint.get('first_product_id')
                        or r.get('list_total')!=checkpoint.get('list_total')):continue
                for row in r.get('products') or []:
                    if (verified_predecessor(row) and row.get('product_id')==previous.get('product_id')
                            and row.get('navigation_verified') is True and row.get('next_product_id')==expected
                            and (row.get('plan') or {}).get('target_hash')==want):
                        try:return self.checkpoint_snapshot(r,row)
                        except NavigationStopped:continue
            except (OSError,ValueError,TypeError,AttributeError):continue
        raise NavigationStopped('找不到可核实的上一商品图片快照，不能自动续跑。')

    def resume_checkpoint(self,expected,total,target,completed,previous_plan,stop,checkpoint,intent):
        from copy_native_v39 import ERP,NoCurrentProductDetail
        require(not stop(),'已请求停止。')
        no_detail=False
        for attempt in range(6):
            try:e=ERP(self.root);break
            except NoCurrentProductDetail:
                if attempt==5:
                    no_detail=True;break
                require(not stop(),'已请求停止。');self.sleep(.5)
            except ValueError as ex:
                if attempt==5 or not any(x in str(ex) for x in ('当前商品编号或详情已改变','尚未打开商品详情')):raise
                require(not stop(),'已请求停止。');self.sleep(.5)
        if no_detail:
            # Only the first item can be safely reopened without an existing
            # detail, and only after comparing the actual historical photo.
            require(completed==0 and checkpoint.get('first_product_id')==expected,
                    '当前没有商品详情，无法核实中断商品位置。')
            require(not checkpoint.get('resume_navigation_intent') or checkpoint.get('resume_navigation_verified') is True,
                    '上次恢复点击结果未核实；禁止再次点击。')
            previous={'product_id':expected,'plan':previous_plan}
            old,old_selected,_=self.checkpoint_snapshot(checkpoint,previous)
            e=ERP(self.root,bind_product=False)
            require(self.total(e)==total,'筛选列表商品总数已变化，不能自动续跑。')
            self.list_total=total;self.per_page=self.page_size(e)
            require(self.per_page is not None and self.per_page>0,'无法核实每页数量。')
            try:_,cur,_=self._paging(e)
            except RuntimeError:
                require(total<=self.per_page,'无法核实页码。');cur=1
            require(cur==1,'当前不在中断任务的第一页。')
            self.page_index=1;self.page_start=0
            _,frame,card,_=self._wait_first_ready(e,stop)
            require(tile_evidence(old,old_selected,frame,card)['matched'],
                    '第一件商品与中断前的图片不一致，未点击。')
            def reopen_intent():
                _,fresh=self._read(e);fresh_card,_=first_card_rect(fresh)
                require(self.total(e)==total and tile_evidence(old,old_selected,fresh,fresh_card)['matched'],
                        '点击前第一件商品已变化，未点击。')
                intent()
            selected=self._first(e,set(),stop,reopen_intent)
            require(selected==expected,'恢复点击后商品编号不一致，禁止继续。')
            e=ERP(self.root)
            require(e.product_id==expected,'恢复后当前商品编号变化。')
        if e.product_id==expected:
            self._restore_slot(checkpoint,expected)
            try:return self.resume_current(expected,total,target,completed,previous_plan,stop)
            except NavigationStopped as ex:
                if str(ex)!='筛选列表或下一商品位置已变化，不能自动续跑。':raise
                if isinstance(previous_plan,dict) and previous_plan.get('selected_hash'):
                    old=self._prior_frame(checkpoint,previous_plan)
                    live,frame=self._visible_plan(e,stop)
                    require(old is not None and similar_tile(old,Card(**previous_plan['selected']),frame,live.selected),
                            '当前商品与中断时的缩略图不一致。')
                    if previous_plan.get('target_hash'):
                        self._expect_neighbor(expected,previous_plan['target_hash'],old,Card(**previous_plan['target']))
                        if live.target:self._verify_neighbor(live,frame)
                    return expected,total
                # A page-edge checkpoint can legitimately have no next card.
                # Bind the current red card to the preceding verified click;
                # a fresh plan will locate the next card after this item.
                if isinstance(previous_plan,dict) and previous_plan.get('target') is None and previous_plan.get('target_hash') is None:
                    rows=checkpoint.get('products') or []
                    require(completed>0 and len(rows)>1 and len(rows[:-1])==completed,'无法核实中断前的上一件商品。')
                    prev=rows[-2];want=(prev.get('plan') or {}).get('target_hash')
                    require(verified_predecessor(prev) and prev.get('navigation_verified') is True
                            and prev.get('next_product_id')==expected and isinstance(want,str) and len(want)==64,
                            '上一件商品的导航记录不完整。')
                    first,_=self._snapshot(e,verify_prices=False,need_next=True);self.sleep(.3)
                    second,frame=self._snapshot(e,verify_prices=False,need_next=True)
                    require(first==second and second.product_id==expected,'当前商品或红框未稳定。')
                    if tile_bytes(frame,second.selected)!=want:
                        old,_,old_target=self.predecessor_snapshot(checkpoint,prev,expected)
                        require(tile_evidence(old,old_target,frame,second.selected)['matched'],
                                '当前红框商品与上次导航图片不一致，不能续跑。')
                    return expected,total
                # Small layout resizes can alter the exact thumbnail hash.
                # Both original cards must still match the saved checkpoint.
                old,old_selected,old_target=self.checkpoint_snapshot(checkpoint,{'product_id':expected,'plan':previous_plan})
                first,_=self._snapshot(e,verify_prices=False,need_next=True);self.sleep(.3)
                second,frame=self._snapshot(e,verify_prices=False,need_next=True)
                require(first==second and second.product_id==expected and second.target is not None,
                        '当前商品或下一商品未稳定，不能续跑。')
                require(tile_evidence(old,old_selected,frame,second.selected)['matched']
                        and tile_evidence(old,old_target,frame,second.target)['matched'],
                        '当前列表与中断时的商品图片不一致，不能续跑。')
                return expected,total
        rows=checkpoint.get('products') or [];done=rows[:-1]
        require(len(done)==completed and completed>0 and verified_predecessor(done[-1]),
                '无法确认中断前已完成商品。')
        prev=done[-1]
        require(e.product_id==prev.get('product_id') and prev.get('navigation_verified') is True
                and prev.get('next_product_id')==expected,'当前商品不是中断前的已完成商品，不能自动切换。')
        require(not checkpoint.get('resume_navigation_intent') or checkpoint.get('resume_navigation_verified') is True,
                '上次恢复点击结果未核实；禁止再次点击。')
        require(self.total(e)==total,'筛选列表商品总数已变化，不能自动续跑。')
        self.list_total=total;self.per_page=self.page_size(e)
        require(self.per_page is not None and self.per_page>0,'无法核实每页数量。')
        try:_,cur,_=self._paging(e)
        except RuntimeError:
            require(total<=self.per_page,'无法核实页码。');cur=1
        self.page_index=cur;self.page_start=(cur-1)*self.per_page
        require(self.page_start<=completed-1<self.page_start+self.per_page,'当前页与历史进度不一致。')
        old,old_selected,old_target=self.checkpoint_snapshot(checkpoint,prev)
        one,frame=self._snapshot(e,verify_prices=False,need_next=True);self.sleep(.3)
        two,frame2=self._snapshot(e,verify_prices=False,need_next=True)
        require(one==two and two.target is not None,'当前商品或下一卡片未稳定。')
        require(tile_evidence(old,old_selected,frame2,two.selected)['matched']
                and tile_evidence(old,old_target,frame2,two.target)['matched'],
                '当前列表与中断时的两张商品图片不一致，未点击。')
        new=self.advance(prev['product_id'],two,{x['product_id'] for x in done},intent,stop)
        require(new==expected,'恢复点击后的商品编号不一致，禁止重复点击。')
        return self.resume_current(expected,total,target,completed,previous_plan,stop)

    def scroll_or_page(self,expected,plan,visited,intent,stop):
        from copy_native_v39 import ERP
        e=ERP(self.root);require(e.product_id==expected,'滚动前当前商品已改变。')
        plan,frame=self._before_move(e,plan,stop)
        if plan.target is not None:
            return self._click_next(e,plan,frame,visited,intent,stop)
        grid={'hwnd':plan.grid[0],'rect':list(plan.grid[1])}
        # A short grid may never fit two complete rows. Preserve the verified
        # red row, measure the actual scroll, then confirm the new row twice.
        if self.per_page and len(visited)==self.page_start+self.per_page and len(visited)<self.list_total:
            self._check_page(e)
            return self._turn_verified_page(e,visited,intent,stop)
        stable=0;positions=set()
        while stable<2:
            require(not stop(),'已请求停止，未滚动。')
            self.progress(detail='核对下一排商品，正在滚动左侧列表')
            self._wheel(e,grid,-1,stop)
            try:q,f=self._snapshot(e)
            except SelectionNotVisible:
                return self._cross_row(e,grid,plan,frame,visited,intent,stop)
            require(q.grid==plan.grid,'列表区域变化，停止。')
            require(tile_bytes(frame,plan.selected)==tile_bytes(f,q.selected),'滚动后原商品缩略图不一致。')
            require(q.selected.x==plan.selected.x and q.selected.y<=plan.selected.y,'滚动方向或当前商品位置异常。')
            if q.target is not None:
                return self.advance(expected,q,visited,intent,stop)
            if q.selected!=plan.selected:
                require(q.selected not in positions,'滚动位置循环，停止。');positions.add(plan.selected)
                plan=q;frame=f;stable=0
                continue
            if f.tobytes()!=frame.tobytes():raise NavigationStopped('列表仍在加载，无法确认末尾。')
            stable+=1
        return self._turn_verified_page(e,visited,intent,stop)

    def _turn_verified_page(self,e,visited,intent,stop):
        require(not stop(),'已请求停止，未翻页。')
        require(self.total(e)==self.list_total,'商品列表数量变化，未翻页。')
        # Only turn a page after all of its expected items have been verified.
        require(self._expected_neighbor is None,'未找到原下一商品，未翻页。')
        require(self.per_page is not None,'未读到每页数量，不能安全自动翻页。')
        per_page=min(self.per_page,self.list_total-self.page_start)
        require(len(visited)-self.page_start==per_page,'尚未完成当前页全部商品，不能跳页。')
        require(len(visited)<self.list_total,'已达到列表总量。')
        _,cur,_=self._paging(e);require(cur==self.page_index,'当前页码已改变。')
        next_page=cur+1
        q=self._change_page(e,next_page,stop,intent)
        self.page_start=len(visited);self.page_index=next_page;self._price_proofs.clear()
        self._top(q,stop)
        return self._first(q,visited,stop,intent)

    def _right_column(self,count):
        position=count-self.page_start
        return bool(self.per_page and 0<position<self.per_page and count<self.list_total and position%2==0)

    def _style_plan(self,e,grid,frame,anchor,reference):
        found=clipped_row(frame,anchor)
        if not found:return
        clipped,target,peer=found
        if reference is not None and not matches_clipped_anchor(reference,anchor,frame,clipped):return
        plan=Plan(e.product_id,(e.h,e.pid),(grid['hwnd'],tuple(grid['rect'])),clipped,target,
                  tile_bytes(frame,target),frame.size,tile_bytes(frame,clipped))
        self._style_ready=(plan,frame,tile_bytes(frame,peer))
        return plan

    def _click_style(self,e,plan,visited,intent,stop):
        require(self._style_ready and self._style_ready[0]==plan and self._right_column(len(visited))
                and e.product_id==plan.product_id and (e.h,e.pid)==plan.window,
                '换行前商品或窗口已改变，未点击。')
        _,frame,peer_hash=self._style_ready
        self._style_ready=None
        def revalidate():
            require(not stop(),'已请求停止，未点击。')
            self._check_page(e)
            grid,live=self._read(e)
            require((grid['hwnd'],tuple(grid['rect']))==plan.grid and live.size==plan.size
                    and e.product_id==plan.product_id,'切换前列表位置或商品已变化，未点击。')
            found=clipped_row(live,plan.selected)
            require(found and found[:2]==(plan.selected,plan.target)
                    and tile_bytes(live,plan.selected)==plan.selected_hash
                    and tile_bytes(live,plan.target)==plan.target_hash
                    and tile_bytes(live,found[2])==peer_hash,'两次识别的下一排商品不一致，未点击。')
        self.progress(detail='两列商品列表 · 右侧红框下沿已定位，复核后单击下一排左图',navigation_mode='two_column_click')
        self.sleep(.25)
        return self._click_next(e,plan,frame,visited,intent,stop,validate=revalidate)

    def _cross_row(self,e,grid,plan,before,visited,intent,stop):
        from dataclasses import replace
        require(plan.selected.x+plan.selected.w>=plan.size[0]-.35*plan.selected.w,
                '当前商品右侧仍有位置，未跳过相邻商品。')
        if self.per_page:
            require(len(visited)-self.page_start<self.per_page,'本页已到末尾，未跨页猜测下一商品。')
        red,original=detect_cards(before)
        require(red==plan.selected and any(c.x<=red.w*.30 and abs(c.y-red.y)<=5 for c in original),
                '未确认原红框所在行的第一件商品。')
        self._check_page(e)
        def capture():
            require(not stop(),'已请求停止，未点击下一排。')
            new_grid,after=self._read(e)
            require(new_grid==grid and self.total(e)==self.list_total,'滚动后列表位置或总数改变。')
            s,visible=_outlines(after,plan.selected,allow_missing=True)
            require(s is None,'滚动期间选中位置改变，未点击。')
            return after,visible
        offset=0
        for attempt in range(6):
            frame,visible=capture()
            if not attempt and self._right_column(len(visited)):
                layout=self._style_plan(e,grid,frame,red,before)
                if layout:return self._click_style(e,layout,visited,intent,stop)
            step=_scroll_offset(before,frame)
            offset+=step
            require(offset>red.y,'原红框仍应完整显示，未点击。')
            candidates=[c for c in visible if c.x<=red.w*.30 and red.h<=c.y+offset-red.y<2*red.h]
            if candidates:break
            # Smaller native wheel increments can require several scrolls.
            # Never cross the nearest possible row or lose the overlap chain.
            require(offset-red.y+step<2*red.h and offset-red.y+frame.height<3*red.h,
                    '下一排首件未完整显示，未跳过商品。请拉宽左侧商品列表后继续。')
            before=frame
            self._wheel(e,grid,-1,stop)
        else:raise NavigationStopped('小步滚动后仍无法完整显示下一排，未点击。')
        target=_adjacent_row(plan,visible,offset,frame.size)
        require(self._ensure_price(e,frame,target,stop),'未核实下一排首件的价格，未点击。')
        want=tile_bytes(frame,target)
        def revalidate():
            check,cards=capture()
            require(_scroll_offset(before,check)==step and target==_adjacent_row(plan,cards,offset,check.size)
                    and tile_bytes(check,target)==want and self._priced(check,target),'下一排商品变化，未点击。')
        self.progress(detail='已核对滚动前后重叠画面，正在复核下一排首件')
        self.sleep(.25)
        fresh=replace(plan,target=target,target_hash=want)
        return self._click_next(e,fresh,frame,visited,intent,stop,validate=revalidate)
    def plan(self,expected=None,*,need_next=True):
        for attempt in range(6):
            try:return self._plan_once(expected,need_next=need_next)
            except ValueError as e:
                if attempt==5 or not any(x in str(e) for x in ('当前商品编号或详情已改变','尚未打开商品详情')):raise
                self.sleep(.5)

    def _plan_once(self,expected=None,*,need_next=True):
        from copy_native_v39 import ERP
        erp=ERP(self.root);require(not expected or erp.product_id==expected,'当前红框商品与任务编号已不一致。')
        if hasattr(self,'list_total'):require(self.total(erp)==self.list_total,'当前筛选列表商品总数变化。')
        # Red selection and product identity were already confirmed by start/advance.
        # Do not block processing the current item on an unreadable NEXT price.
        a,frame=self._visible_plan(erp,self.stop,need_next=need_next)
        self._remember(a,frame)
        return a
    def advance(self,expected,plan,visited,before_click=lambda:None,stop=lambda:False):
        from copy_native_v39 import ERP
        erp=ERP(self.root);require(erp.product_id==expected==plan.product_id,'当前商品已改变，未点击。')
        if plan.selected.y<0:
            return self._click_style(erp,plan,visited,before_click,stop)
        fresh,frame=self._before_move(erp,plan,stop)
        if fresh.target is None:
            if plan.target is None:return None
            return self.scroll_or_page(expected,fresh,visited,before_click,stop)
        return self._click_next(erp,fresh,frame,visited,before_click,stop)

    def _click_next(self,erp,fresh,before_frame,visited,before_click,stop,*,validate=None):
        from copy_native_v39 import ERP,NoCurrentProductDetail
        expected=fresh.product_id
        self.arrival_check={}
        self._verify_neighbor(fresh,before_frame)
        x,y=fresh.target.center;l,t,_,_=fresh.grid[1];point=(l+x,t+y);g=erp.g
        node={'hwnd':fresh.grid[0],'rect':list(fresh.grid[1])}
        def revalidate():
            if validate is not None:return validate()
            q,_=self._snapshot(erp)
            require(q==fresh and self.total(erp)==self.list_total,'等待期间下一商品或列表变化，未点击。')
        require(similar_tile(before_frame,fresh.target,before_frame,fresh.target),
                '下一商品仍是空白占位图，未点击。')
        revalidate()
        self.click_plan=fresh
        try:
            if self.diagnostic_dir is not None:
                before_frame.save(self.diagnostic_dir/'click_grid.png')
            self._act(erp,node,point,stop,lambda:erp.mouse.click(coords=point),before_click,revalidate=revalidate)
        finally:self.click_plan=None
        deadline=self.clock()+45;previous=None;last_reason='等待详情编号变化'
        while self.clock()<deadline:
            if stop():raise NavigationStopped('已请求停止，点击后尚未核实，未再次点击。')
            if g.GetForegroundWindow()!=erp.h:
                # The click is already committed. Never send a second one.
                previous=None
                until=min(deadline,self.clock()+3)
                while self.clock()<until and not stop() and g.GetForegroundWindow()!=erp.h:
                    self.sleep(.2)
                if stop() or g.GetForegroundWindow()!=erp.h:
                    raise NavigationStopped('点击后智赢失去前台，结果待核实；禁止再次点击。')
            try:
                candidate=ERP(self.root)
                require((candidate.h,candidate.pid)==fresh.window,'智赢窗口已变化。')
                check=self.arrival_check=dict(candidate_product_id=candidate.product_id,gate='detail')
                if candidate.product_id==expected:
                    previous=None;last_reason='等待详情编号变化'
                else:
                    require(candidate.product_id not in visited,'下一件商品已在本轮处理过，停止避免循环。')
                    check['gate']='outline'
                    grid,frame=self._read(candidate);s,cards,partial=_selection_for_plan(frame,fresh)
                    require(grid['hwnd']==fresh.grid[0] and self.total(candidate)==self.list_total,'点击后商品列表或总数变化。')
                    identity=tile_bytes(frame,s)
                    same=tuple(grid['rect'])==fresh.grid[1] and frame.size==fresh.size
                    check.update(gate='position',observed=vars(s),same_grid=same,target_hash_match=identity==fresh.target_hash)
                    proof=None
                    if partial:check['partial_marker']=True
                    if same and (partial or s!=fresh.target):
                        proof=self._prove(candidate,fresh,before_frame,frame,s,check)
                    if proof:
                        s,cards=proof
                        identity=tile_bytes(frame,s)
                    elif partial:
                        raise SelectionNotVisible('下一商品红框与刚点击的位置不一致。缺边选框未通过双图核对。')
                    elif not (same and near(s,fresh.target,5)):
                        if not shifted_target(before_frame,fresh.target,frame,s,fresh.target_hash) and not verified_grid_target(before_frame,fresh.target,frame,s):
                            if validate is None and near(s,fresh.selected,5):
                                raise SelectionNotVisible('等待左侧红框跟随已打开的商品')
                            raise SelectionNotVisible('下一商品红框与刚点击的位置不一致。')
                    check['gate']='thumbnail'
                    if not proof and identity!=fresh.target_hash:
                        require(similar_tile(before_frame,fresh.target,frame,s),'下一商品缩略图与点击前不一致。')
                    check['gate']='price'
                    if not self._priced(frame,s):raise SelectionNotVisible('等待下一商品价格显示')
                    check['gate']='stability'
                    last_reason='等待下一商品编号、红框和缩略图连续两次一致。'
                    signature=(candidate.product_id,candidate.sale_hwnd,s,identity,tuple(grid['rect']))
                    if signature==previous:
                        check['gate']='verified'
                        self._slot_binding=(candidate.product_id,fresh,before_frame) if proof else None
                        self.arrival_hash=identity
                        self._expected_neighbor=None
                        self._price_proofs.intersection_update([self._price_key(frame,s)])
                        return candidate.product_id
                    previous=signature
            except SelectionNotVisible as exc:previous=None;last_reason=str(exc)
            except NavigationStopped as exc:
                if '商品列表出现多个完整红框' not in str(exc):raise
                # The click has already happened. Observe only until the existing deadline.
                previous=None;last_reason=str(exc)
            except (NoCurrentProductDetail,RuntimeError) as exc:previous=None;last_reason=str(exc)
            self.sleep(.50)
        raise NavigationStopped('点击下一商品后45秒未核实，未再次点击。'+last_reason)

def first_card_rect(frame):
    """Find the first complete card from the grid itself, with or without a red border."""
    red,cards=_outlines(frame,allow_missing=True)
    candidates=[]
    for c in cards:
        if c.x>c.w*.30 or c.y>c.h*.38:continue
        peers=[d for d in cards if abs(d.w-c.w)<=max(5,c.w*.065) and abs(d.h-c.h)<=max(5,c.h*.065)]
        # A left anchored, top anchored rectangle. If others are present,
        # require a repeated layout, not a random rectangle inside a photo.
        if len(peers)>1 or len(cards)==1 or c==red:candidates.append(c)
    require(len(candidates)==1,'未识别到唯一完整的左上第一件商品；可能列表未滚动到顶部或图片尚未加载。')
    return candidates[0],red

def tile_evidence(frame_a,a,frame_b,b):
    """Compare interiors, allowing only the small resize/translation caused by
    opening the detail pane. Preserve the original strict pixel thresholds.
    Blank or near-uniform loading placeholders cannot prove identity.
    """
    import numpy as np
    def interior(frame,c):
        m=max(6,int(min(c.w,c.h)*.04))
        return frame.crop((c.x+m,c.y+m,c.x+c.w-m,c.y+c.h-m)).convert('RGB')
    def sample(im):
        return np.asarray(im.resize((64,64)),dtype='float32')
    def compare(x,y):
        d=np.abs(x-y)
        return float(d.mean()),float((d>25).mean())
    def ok(score):return score[0]<=4.0 and score[1]<=.045
    def result(score,mode,matched):
        return {'matched':bool(matched),'mode':mode,'mean_difference':round(score[0],3),'large_difference_fraction':round(score[1],5),'before_size':[a.w,a.h],'after_size':[b.w,b.h]}
    x,y=interior(frame_a,a),interior(frame_b,b)
    xx,yy=sample(x),sample(y);score=compare(xx,yy)
    if min(float(xx.std(axis=(0,1)).max()),float(yy.std(axis=(0,1)).max()))<5:
        return result(score,'blank_or_uniform',False)
    if ok(score):return result(score,'normalized',True)
    # The thumbnail may keep its native pixel scale when the card width
    # changes by a few pixels. Align the common interior instead of stretching
    # the photo; try only tiny offsets, not arbitrary image similarity.
    if max(abs(a.w-b.w)/max(a.w,b.w),abs(a.h-b.h)/max(a.h,b.h))>.12:
        return result(score,'size_change_too_large',False)
    w=min(x.width,y.width)-8;h=min(x.height,y.height)-8
    if min(w,h)<35:return result(score,'insufficient_overlap',False)
    ax=(x.width-w)//2;ay=(x.height-h)//2
    bx=(y.width-w)//2;by=(y.height-h)//2
    ref=sample(x.crop((ax,ay,ax+w,ay+h)))
    best=score
    for dx in range(-4,5):
        for dy in range(-4,5):
            px=bx+dx;py=by+dy
            if px<0 or py<0 or px+w>y.width or py+h>y.height:continue
            q=compare(ref,sample(y.crop((px,py,px+w,py+h))))
            if q[0]+100*q[1]<best[0]+100*best[1]:best=q
            if ok(q):return result(q,'aligned_native_interior',True)
    # Native gallery sometimes changes from fit to center-fill when the
    # detail pane opens. Do not loosen the existing error thresholds: allow
    # only bounded uniform center zoom for a card whose geometry changed.
    # The new path compares most of the visible image, not a tiny feature.
    if (a.w,a.h)!=(b.w,b.h):
        evidence=_center_fill_evidence(frame_a,a,frame_b,b)
        if evidence is not None and evidence['matched']:
            return result(evidence['score'],'aligned_center_fill',True)|{'center_fill':evidence['transform']}
    return result(best,'unmatched',False)

def _center_fill_evidence(frame_a,a,frame_b,b):
    """Compare a narrowly bounded uniform fit/fill transform using Pillow.
    No rotation, aspect warping, arbitrary feature matches or large crop.
    The same strict whole-image error limits plus quadrant limits apply.
    A 2-stage search avoids a large fine-grid search on every retry.
    """
    import numpy as np
    ca=frame_a.crop(a.box).convert('RGB')
    cb=frame_b.crop(b.box).convert('RGB')
    best=None
    for source,target,direction in ((ca,cb,'before_to_after'),(cb,ca,'after_to_before')):
        m=max(8,round(min(target.size)*.055))
        w,h=target.width-2*m,target.height-2*m
        if min(w,h)<40:continue
        ref=np.asarray(target.crop((m,m,m+w,m+h)).resize((64,64)),dtype='float32')
        if float(ref.std(axis=(0,1)).max())<5:continue
        candidates=[]
        def evaluate(scale,dx,dy):
            nonlocal best
            sw,sh=w*scale,h*scale
            if not .88<=scale<=.98 or abs(dx)>4 or abs(dy)>4:return
            if sw*sh<.60*source.width*source.height:return
            x=(source.width-sw)/2+dx;y=(source.height-sh)/2+dy
            if min(x,y)<4 or x+sw>source.width-4 or y+sh>source.height-4:return
            v=np.asarray(source.resize((64,64),box=(x,y,x+sw,y+sh)),dtype='float32')
            if float(v.std(axis=(0,1)).max())<5:return
            d=np.abs(v-ref);score=(float(d.mean()),float((d>25).mean()))
            cost=score[0]+100*score[1]
            passed=score[0]<=4.0 and score[1]<=.045 and all(
                float(q.mean())<=7.0 and float((q>25).mean())<=.085
                for q in (d[:32,:32],d[:32,32:],d[32:,:32],d[32:,32:]))
            candidate=(cost,scale,dx,dy)
            if passed and (best is None or cost<best[0]):
                best=(cost,{'matched':True,'score':score,'transform':{'direction':direction,'scale':round(scale,3),'dx':round(dx,2),'dy':round(dy,2),'target_inset':m}})
            return candidate
        for i in range(88,99):
            for dx in (-4,-2,0,2,4):
                for dy in (-4,-2,0,2,4):
                    c=evaluate(i/100,dx,dy)
                    if c is not None:candidates.append(c)
        # Refine two most promising centered alignments.
        for _,scale,dx,dy in sorted(candidates)[:2]:
            for i in range(-5,6):
                for j in range(-2,3):
                    for k in range(-2,3):
                        evaluate(round(scale+i*.002,3),dx+j*.5,dy+k*.5)
    return best[1] if best is not None else None

def similar_tile(frame_a,a,frame_b,b):
    return tile_evidence(frame_a,a,frame_b,b)['matched']

def parse_limit(value):
    s=str(value).strip()
    if s in ('全部','0'):return 0
    require(s.isascii() and s.isdecimal() and int(s)>0,'数量请输入“全部”或正整数。')
    return int(s)

def page_numbers(frame,rows,scale=1):
    """OCR exact integer page labels; the active page has a blue button outline.
    Color evidence must extend outside the numeral, not just blue text."""
    import re,numpy as np
    a=np.asarray(frame.convert('RGB'),dtype='int16');H,W=a.shape[:2]
    points={};selected=[]
    for box,word,score in rows or []:
        t=str(word).strip()
        if float(score)<.86 or not re.fullmatch(r'[1-9]\d*',t) or len(box)!=4:continue
        n=int(t);x=round(sum(p[0] for p in box)/(4*scale));y=round(sum(p[1] for p in box)/(4*scale))
        if n in points or not (0<=x<W and 0<=y<H):raise NavigationStopped('分页数字歧义。')
        points[n]=(x,y)
        # Inspect horizontal outline above/below digit; selected page has
        # sustained blue border unlike gray inactive buttons.
        half=max(5,round(H*.36))
        p=a[:,max(0,x-half):min(W,x+half+1)]
        r,g,b=p[:,:,0],p[:,:,1],p[:,:,2]
        blue=(b-r>=25)&(g-r>=8)&(b>=95)&(r<180)
        if blue.shape[0]:
            top=max(0,int(min(p[1] for p in box)/scale)-1);bottom=min(H,int(max(p[1] for p in box)/scale)+2)
            blue[top:bottom]=False
            if (blue.sum(axis=1)>=max(5,round(blue.shape[1]*.70))).any():selected.append(n)
    require(len(selected)==1,'未识别唯一蓝框当前页码。')
    return selected[0],points

def pager_boxes(frame):
    """Small bordered controls in the native page strip, excluding unbordered text."""
    import numpy as np
    a=np.asarray(frame.convert('RGB'),dtype='int16');H,W=a.shape[:2];r,g,b=a[:,:,0],a[:,:,1],a[:,:,2]
    mask=((a.max(axis=2)-a.min(axis=2)<=18)&(a.min(axis=2)>=65)&(a.max(axis=2)<=205))|((b-r>=25)&(g-r>=8)&(b>=95)&(r<180))
    out=[]
    for y in range(H-7):
        runs=np.flatnonzero(np.diff(np.r_[False,mask[y],False]))
        for x,end in zip(runs[::2],runs[1::2]):
            w=int(end-x)
            if not 12<=w<=max(70,H*2):continue
            for by in range(y+10,min(H,y+max(14,H))):
                p=mask[y:by+1,x:end];h=p.shape[0]
                if w/h<.45 or w/h>2.6:continue
                if min(p[0,:].mean(),p[-1,:].mean(),p[:,0].mean(),p[:,-1].mean())<.80:continue
                c=Card(int(x),y,w,h)
                if not any(near(c,old,4) for old in out):out.append(c)
    return sorted(out,key=lambda c:c.x)
