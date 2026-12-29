"""Visible attachment cards in the verified Doubao composer, not arbitrary pixel changes.
Only read screenshot pixels; no server upload or attachment identity is inferred.
"""
import numpy as np

def inspect_attachments(rgb, placeholder_rect, toolbar_rect):
    """Locate the observed rounded thumbnail row above an empty composer placeholder.
    The long blue composer border and closed card outlines are independent anchors.
    Coordinates are local to the browser client. Unknown layout stops, never guesses.
    """
    a=np.asarray(rgb,dtype=np.int16)
    if a.ndim!=3 or a.shape[2]!=3:return []
    H,W=a.shape[:2];px,py,pw,ph=map(int,placeholder_rect);tx,ty,tw,th=map(int,toolbar_rect)
    s=tw/328
    if not (.6<=s<=2.1 and 0<=tx<W and 0<=py<ty<H and abs(tx-px)<=35*s):return []
    # In the observed UI the top border is 14px above the thumbnail row.
    left=max(0,tx+round(20*s)); right=min(W,tx+round(540*s))
    y0=max(0,py-round(230*s)); y1=max(y0,py-round(49*s))
    if right-left<round(200*s) or y1<=y0:return []
    edge=a[y0:y1,left:right]; rr,gg,bb=edge.transpose(2,0,1)
    border=np.where(((bb-rr>12)&(gg-rr>4)).mean(axis=1)>=.60)[0]+y0
    if not len(border):return []
    gray=a.mean(axis=2)
    def score_box(x,y,w,h):
        if not(0<=x<x+w<W and 0<=y<y+h<py-round(3*s)):return None
        m=max(3,round(10*s)); tol=max(1,round(s))
        # Ignore rounded corners; local screen scaling permits one-pixel tolerance.
        def line(q,axis):
            if not q.size:return 0.
            return float((q<248).any(axis=axis).mean())
        sides=(line(gray[max(0,y-tol):y+tol+1,x+m:x+w-m],0),
               line(gray[y+h-tol:y+h+tol+1,x+m:x+w-m],0),
               line(gray[y+m:y+h-m,max(0,x-tol):x+tol+1],1),
               line(gray[y+m:y+h-m,x+w-tol:x+w+tol+1],1))
        if min(sides)<.63:return None
        q=a[y+m:y+h-m,x+m:x+w-m]
        if not q.size:return None
        content=((q.mean(axis=2)<225)|((q.max(axis=2)-q.min(axis=2))>20)).mean()
        if content<.018:return None
        return sum(sides)/4
    # Evaluate first thumbnail in the known narrow range relative to toolbar.
    xs=range(max(0,tx-round(20*s)),min(W,tx+1))
    ys=sorted({int(b)+dy for b in border for dy in range(round(8*s),round(22*s)+1)})
    sizes=sorted(set(round(k*s) for k in (52,54,56,58,60,62)))
    first=[]
    for y in ys:
        for x in xs:
            for w in sizes:
                for h in sizes:
                    sc=score_box(x,y,w,h)
                    if sc is not None:first.append((sc,x,y,w,h))
    if not first:return []
    # Collapse equivalent edges of the same card; a second distinct first row is ambiguous.
    first.sort(reverse=True);best=first[0]
    if any(abs(q[2]-best[2])>10*s and q[0]>=best[0]-.03 for q in first):return []
    _,x,y,w,h=best;cards=[(x,y,w,h)]
    # Search each following contiguous thumbnail in order; a changed layout can undercount.
    for _ in range(30):
        choices=[]
        for nx in range(cards[-1][0]+round(58*s),cards[-1][0]+round(74*s)+1):
            for ny in range(max(0,y-round(2*s)),y+round(2*s)+1):
                for nw in sizes:
                    for nh in sizes:
                        sc=score_box(nx,ny,nw,nh)
                        if sc is not None:choices.append((sc,nx,ny,nw,nh))
        if not choices:break
        _,nx,ny,nw,nh=max(choices);cards.append((nx,ny,nw,nh))
    # A later row or another visible object cannot be taken for the current first row.
    return cards

def preview_evidence(cards, expected):
    return {'visible_thumbnail_count':len(cards),'expected_attachment_count':expected,
            'attachment_preview_verified':type(expected) is int and expected>0 and len(cards)==expected,
            'attachment_count_verified':False,'upload_completion_verified':False}

def empty_composer(rgb,placeholder_rect,toolbar_rect):
    """Positive empty layout: blue top edge lies just above the placeholder."""
    a=np.asarray(rgb,dtype=np.int16)
    if a.ndim!=3 or a.shape[2]!=3:return False
    H,W=a.shape[:2];px,py,pw,ph=map(int,placeholder_rect);tx,ty,tw,th=map(int,toolbar_rect)
    s=tw/328
    l=max(0,tx+round(20*s));r=min(W,tx+round(540*s))
    t=max(0,py-round(37*s));b=max(t,py-round(5*s))
    if not (.6<=s<=2.1 and 0<=px<W and 0<=py<ty<H and r-l>=200*s and b>t):return False
    q=a[t:b,l:r];rr,gg,bb=q.transpose(2,0,1)
    return bool(((bb-rr>12)&(gg-rr>4)).mean(axis=1).max()>=.6)

def progress_ring(rgb,card):
    """Detect the observed centered bright/grey upload ring inside a thumbnail.
    A circular product detail can conservatively look like progress. A clear UI
    result is not a guarantee of a server-side upload.
    """
    try:
        x,y,w,h=map(int,card)
        H,W=rgb.shape[:2]
        if not (30<=w<=160 and 30<=h<=160 and .85<=w/h<=1.15 and 0<=x<x+w<=W and 0<=y<y+h<=H):
            return {'state':'unknown'}
        # Work only on the thumbnail plus a small margin to keep multi-image polling cheap.
        m=max(4,round(.12*max(w,h)))
        l,t=max(0,x-m),max(0,y-m)
        r,b=min(W,x+w+m),min(H,y+h+m)
        gray=np.asarray(rgb[t:b,l:r],dtype=np.float32).mean(axis=2)
        size=(w+h)/2
        cx,cy=x-l+w/2,y-t+h/2
        offsets=np.linspace(-.09,.09,7)*size
        radii=np.linspace(.32,.44,11)*size
        theta=np.arange(72)*2*np.pi/72
        ox,oy,rr,angle=np.meshgrid(offsets,offsets,radii,theta,indexing='ij')
        co,si=np.cos(angle),np.sin(angle)
        def sample(X,Y):
            X=np.clip(X,0,gray.shape[1]-1.001);Y=np.clip(Y,0,gray.shape[0]-1.001)
            ix=X.astype(int);iy=Y.astype(int);dx=X-ix;dy=Y-iy
            return gray[iy,ix]*(1-dx)*(1-dy)+gray[iy,ix+1]*dx*(1-dy)+gray[iy+1,ix]*(1-dx)*dy+gray[iy+1,ix+1]*dx*dy
        def ring(off):
            rad=rr+off*size
            return sample(cx+ox+rad*co,cy+oy+rad*si)
        peak=np.maximum.reduce([ring(i) for i in (-.018,0,.018)])
        contrast=peak-np.maximum(ring(-.065),ring(.065))
        # A pale track may remain before the bright progress arc develops.
        ridge=(peak>=110)&(contrast>=15)
        bright=(peak>=190)&(contrast>=30)
        coverage=ridge.mean(axis=-1);bright_fraction=bright.mean(axis=-1)
        quadrants=ridge.reshape(*ridge.shape[:-1],4,18).mean(axis=-1).min(axis=-1)
        # Evaluate both metrics on the SAME candidate circle, never combine
        # unrelated arcs from different centers/radii.
        detected=bool(((coverage>=.60)&(quadrants>=.28) | ((coverage>=.48)&(bright_fraction>=.30)&(quadrants>=.11))).any())
        best=np.unravel_index(np.argmax(coverage),coverage.shape)
        return {'state':'progress_visible' if detected else 'no_progress_visible',
                'ring_coverage':round(float(coverage[best]),3),
                'bright_arc_fraction':round(float(bright_fraction[best]),3),
                'minimum_quadrant_coverage':round(float(quadrants[best]),3)}
    except (TypeError,ValueError,IndexError,ZeroDivisionError):
        return {'state':'unknown'}

def upload_evidence(rgb,cards,expected):
    """Count actual visible cards and distinguish progress from clear UI."""
    ev=preview_evidence(cards,expected)
    tiles=[progress_ring(rgb,c) for c in cards]
    loading=sum(t['state']=='progress_visible' for t in tiles)
    unknown=sum(t['state']=='unknown' for t in tiles)
    clear=sum(t['state']=='no_progress_visible' for t in tiles)
    ready=ev['attachment_preview_verified'] and loading==0 and unknown==0 and clear==expected
    state=('uploading' if loading else 'preview_uncertain' if unknown else
           'clear_candidate' if ready else 'awaiting_preview' if not cards else 'count_mismatch')
    return {**ev,'upload_ui_state':state,'upload_ui_clear':ready,'loading_thumbnail_count':loading,
            'unknown_thumbnail_count':unknown,'clear_thumbnail_count':clear,'upload_indicator_tiles':tiles}
