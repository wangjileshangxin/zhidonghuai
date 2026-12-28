"""Visual gallery bounds and hover proof; no DOM or fixed screen positions.
The actual 6-image screenshot has a single horizontal row of cards. Only
verified full-card hover overlays and original-download tooltips authorize clicks.
"""
from functools import lru_cache
from pathlib import Path
import numpy as np
from PIL import Image
from generation_vision import grayscale,match
from image_stage import require

@lru_cache(maxsize=8)
def refs(folder):
    p=Path(folder)
    return {n:np.asarray(Image.open(p/(n+'.png')).convert('L')) for n in ('gallery_right_arrow','mic','download_tooltip','download')}

def gallery_content_evidence(gray,info,templates):
    x,y,w,h=info['result_marker_rect'];s=info['scale'];ay=info['result_actions_rect'][1]
    # Content in a second column in the picture strip, not caption/toolbar.
    r=gray[max(0,round(y+65*s)):min(gray.shape[0],round(ay-75*s)),max(0,round(x+305*s)):min(gray.shape[1],round(x+780*s))]
    return bool(r.size and np.mean(r<230)>.025)

def layout(frame,info,templates):
    require('result_marker_rect' in info and 'result_actions_rect' in info,'批量图片必须先识别同一回复的完成标志及反馈栏。')
    x,y,w,h=info['result_marker_rect'];s=info['scale'];ay=info['result_actions_rect'][1]
    H,W=frame.shape[:2];gray=grayscale(frame)
    l=max(0,round(x+600*s));t=max(0,round(ay+90*s));r=min(W,round(x+1250*s));b=min(H,round(ay+205*s))
    mic=match(gray[t:b,l:r],refs(str(templates))['mic'],s) if l<r and t<b else None
    require(mic and mic[0]>=.86,'轮播下载前未核实空闲输入框。')
    _,(mx,my,mw,mh)=mic
    right=min(W,round(l+mx+mw/2+5*s));top=round(y+h+27*s);bottom=round(ay-64*s)
    require(175*s<=bottom-top<=325*s and 370*s<=right-x<=1250*s and 0<=top<bottom<H,'轮播图片区域尺寸不符合已确认布局。')
    return {**info,'strip':(x,top,right,bottom),'hover_y':round((top+bottom)/2)}


def _compact_arrow(zone,scale,left):
    # Compact Doubao chevron. Restrict correlation to the existing edge ROI.
    import base64,zlib
    icon=Image.frombytes('L',(15,21),zlib.decompress(base64.b64decode('eJxNz01qw0AMBeDxgKE5kxdtoHcKNMRk0wN1VVIohKxymrYeM5b0Bo1qOwpEu09/8AD+NRMvAAkQnstpWvSBk17qA5XbbrARawtge4+d2uis+HtrXtXu0yJ2bLrB7+dzyD68gATORIfwTD+Jb7RM/aZbtxdyzde4VZppyJryR2j7UpZfNqh8PrVH02U5D5N9tXHHTEQiqvYdwr7WtL7SfI6hB3vkUWJzKCU7Ff0JZVTnpCDOgJPKLfiKf6lpETY=')))
    best=None
    for factor in sorted({1.,scale,scale*.9,scale*1.1}):
        w,h=round(15*factor),round(21*factor)
        if w<9 or h>zone.shape[0] or w>zone.shape[1]:continue
        a=np.asarray(icon.resize((w,h)),dtype=np.float32)
        if left:a=a[:,::-1]
        a-=a.mean()
        patches=np.lib.stride_tricks.sliding_window_view(zone,(h,w))
        b=patches.astype(np.float32)
        means=b.mean((2,3))
        b-=means[:,:,None,None]
        scores=(a*b).sum((2,3))/np.maximum(1,np.sqrt((a*a).sum()*(b*b).sum((2,3))))
        scores[means<175]=0
        y,x=map(int,np.unravel_index(scores.argmax(),scores.shape))
        score=float(scores[y,x])
        if score>=.91 and (not best or score>best[0]):best=(score,(x,y,w,h))
    return best

def arrows(frame,info,templates):
    gray=grayscale(frame);l,t,r,b=info['strip'];s=info['scale'];out={}
    cy=info['hover_y']
    ref=refs(str(templates))['gallery_right_arrow']
    for direction,region,template in [('right',(max(l,r-round(68*s)),max(t,cy-round(50*s)),r,min(b,cy+round(50*s))),ref),
                                       ('left',(l,max(t,cy-round(50*s)),min(r,l+round(68*s)),min(b,cy+round(50*s))),ref[:,::-1].copy())]:
        a,c,d,e=region
        q=match(gray[c:e,a:d],template,s)
        if not q or q[0]<.89:
            q=_compact_arrow(gray[c:e,a:d],s,direction=='left')
            if not q:continue
        sc,(x,y,w,h)=q
        cx=a+x+w/2;yy=c+y+h/2
        if abs(yy-cy)>25*s:continue
        if direction=='right' and not r-42*s<=cx<=r-5*s:continue
        if direction=='left' and not l+5*s<=cx<=l+42*s:continue
        out[direction]={'point':(round(cx),round(yy)),'rect':(a+x,c+y,w,h),'score':round(float(sc),3)}
    return out

def same_layout(a,b):
    return all(k in a and k in b and len(a[k])==len(b[k]) and all(abs(x-y)<=3 for x,y in zip(a[k],b[k]))
               for k in ('strip','result_marker_rect','result_actions_rect')) and abs(a['scale']-b['scale'])<.025

def same_strip(a,b,info):
    l,t,r,d=info['strip']
    if a.shape!=b.shape:return False
    # Allow hover transitions only after the cursor has moved away.
    x=a[t:d,l:r].astype('int16');y=b[t:d,l:r].astype('int16')
    return float(np.mean(np.abs(x-y)))<1.8 and float(np.mean(np.max(np.abs(x-y),axis=2)>25))<.018

def placeholder_tile(frame,rect):
    """Detect the neutral, near-textureless loading tiles in the user's
    two screenshots, not a particular product or white background.
    Use the unhovered interior; a visible download overlay is not readiness.
    """
    l,t,r,b=map(int,rect)
    mx=round((r-l)*.12);my=round((b-t)*.18)
    a=frame[t+my:b-my,l+mx:r-mx].astype('int16')
    if a.ndim!=3 or min(a.shape[:2])<30:return False
    neutral=a.max(axis=2)-a.min(axis=2)<=9
    lum=a.mean(axis=2)
    gray=(lum>=192)&(lum<=249)&neutral
    # True white is not a skeleton. Broad gray panels with almost no
    # high-frequency edge detail, including animated shimmer, are.
    if gray.mean()<.90:return False
    edge_x=(np.abs(np.diff(lum,axis=1))>9).mean()
    edge_y=(np.abs(np.diff(lum,axis=0))>9).mean()
    return bool(max(edge_x,edge_y)<.012)

def segments(mask,gap):
    ix=np.flatnonzero(mask)
    if not len(ix):return []
    return [(int(g[0]),int(g[-1])+1) for g in np.split(ix,np.where(np.diff(ix)>gap+1)[0]+1) if len(g)]

def hover_card(before,hover,info,point):
    """Detect the broad card-local hover gradient. Does not infer geometry
    from the product shape or count white gaps as cards."""
    if before.shape!=hover.shape:return None
    l,t,r,b=info['strip'];s=info['scale'];px,py=point
    if not(l<=px<r and t<=py<b):return None
    z=before[t:b,l:r].astype(np.int16)-hover[t:b,l:r].astype(np.int16)
    dark=z.mean(axis=2)>=8
    # The gradient must span a long run of columns and a sufficiently tall
    # part of the lower image; text, cursor and arrow alone cannot qualify.
    lower=dark[round(dark.shape[0]*.40):]
    groups=segments(lower.mean(axis=0)>=.16,max(1,round(6*s)))
    valid=[(a,c) for a,c in groups if a-4*s<=px-l<c+4*s and 76*s<=c-a<=420*s]
    if len(valid)!=1:return None
    a,c=valid[0];rows=segments(dark[:,a:c].mean(axis=1)>=.27,max(1,round(4*s)))
    rows=[(u,v) for u,v in rows if v-u>=24*s and v>=dark.shape[0]-35*s]
    if len(rows)!=1:return None
    bottom=t+rows[0][1];left=l+a;right=l+c
    if not b-36*s<=bottom<=b or not left<=px<right:return None
    return (left,t,right,bottom)

def full_card(rect,info,nav,offset):
    l,t,r,b=info['strip'];x,_,right,bottom=rect;s=info['scale']
    # A fully visible tile must not be clipped at a horizontal boundary.
    if 'right' in nav and right>=r-7*s:return False
    if offset>0 and x<=l+7*s:return False
    if right-x<110*s or right-x>380*s:return False
    return True

def card_points(rect,info,hover,templates):
    x,t,r,b=rect;s=info['scale'];pts=[]
    # Existing successful single-image UI places the download icon near the
    # left edge, 24px above the bottom. Also inspect the icon template.
    l=max(x,round(x+35*s));rr=min(r,round(x+95*s));tt=max(t,round(b-46*s));bb=min(b,round(b-8*s))
    found=match(grayscale(hover[tt:bb,l:rr]),refs(str(templates))['download'],s) if l<rr and tt<bb else None
    if found and found[0]>=.88:
        _,(u,v,w,h)=found;pts.append((round(l+u+w/2),round(tt+v+h/2)))
    for dx,dy in ((62,24),(62,20),(62,28),(57,24),(67,24),(62,16),(62,32)):
        pts.append((round(x+dx*s),round(b-dy*s)))
    return list(dict.fromkeys(p for p in pts if x+35*s<=p[0]<=min(r-8*s,x+95*s) and b-46*s<=p[1]<b-8*s))

def tooltip(frame,rect,point,info,templates):
    x,t,r,b=rect;s=info['scale'];px,py=point;H,W=frame.shape[:2]
    if not (x+35*s<=px<=min(r-8*s,x+(108 if info.get("vertical_cards") else 95)*s) and b-46*s<=py<b-8*s):return None
    l=max(0,round(px-50*s));rr=min(W,round(px+50*s));tt=max(0,round(py-60*s));bb=min(H,round(py-8*s))
    q=match(grayscale(frame[tt:bb,l:rr]),refs(str(templates))['download_tooltip'],s)
    if not q or q[0]<.94:return None
    sc,(u,v,w,h)=q;cx=l+u+w/2;end=tt+v+h
    if abs(cx-px)>8*s or not 12*s<=py-end<=30*s:return None
    return {'tooltip_score':round(float(sc),3),'tooltip_rect':(l+u,tt+v,w,h),'point':point}

def pan_shift(before,after,info):
    """Exact horizontal translation from overlapping actual nonwhite product
    pixels. Reject no overlap, ambiguous shifts, or arbitrary scene changes."""
    l,t,r,b=info['strip'];s=info['scale'];margin=round(42*s)
    g1=grayscale(before[t:b,l:r])[::4].astype('int16');g2=grayscale(after[t:b,l:r])[::4].astype('int16')
    if g1.shape!=g2.shape:return None
    W=g1.shape[1];scores=[]
    # panning right moves images to the left. Exclude both arrow zones.
    for d in range(round(12*s), W-2*margin-round(70*s)):
        a=g1[:,margin+d:W-margin:2];c=g2[:,margin:W-margin-d:2]
        mask=(a<240)|(c<240)
        if mask.sum()<450:continue
        err=float(np.mean(np.abs(a[mask]-c[mask])))
        scores.append((err,d))
    if not scores:return None
    score,d=min(scores)
    other=min((err for err,k in scores if abs(k-d)>round(8*s)),default=999)
    if score>12 or other-score<2.5:return None
    return d
