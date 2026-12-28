"""Product-independent result location using Doubao UI landmarks.
Only read-only visual evidence; the mouse click still requires the download tooltip.
"""
from functools import lru_cache
from pathlib import Path
import numpy as np
from PIL import Image
from generation_vision import match

@lru_cache(maxsize=8)
def references(folder):
    return tuple(np.asarray(Image.open(Path(folder)/name).convert('L'))
                 for name in ('result_complete_marker.png','result_actions.png'))

def unique_match(gray,rect,ref,s,threshold=.94):
    l,t,r,b=rect
    if l>=r or t>=b:return None
    roi=gray[t:b,l:r]
    found=match(roi,ref,s)
    if not found or found[0]<threshold:return None
    score,(x,y,w,h)=found
    # An overlapping detection is the same landmark, not a second response.
    masked=roi.copy();masked[max(0,y-h//2):min(roi.shape[0],y+h+h//2),:]=255
    other=match(masked,ref,s)
    if other and other[0]>=threshold:return None
    return (l+x,t+y,w,h),round(score,3)

@lru_cache(maxsize=8)
def marker_references(folder,allow_thinking=False):
    old,_=references(folder)
    result=[('standard',old)]
    names=['result_complete_marker_image.png','result_complete_marker_light.png']
    if allow_thinking:names.append('result_complete_marker_thinking.png')
    for name in names:
        path=Path(folder)/name
        if path.is_file():
            kind='thinking' if name=='result_complete_marker_thinking.png' else 'standard'
            result.append((kind,np.asarray(Image.open(path).convert('L'))))
    return tuple(result)

def result_landmarks(gray,toolbar,s,templates,allow_thinking=False):
    """The completed-tool badge and the latest assistant action row must both
    uniquely occur in the same visible assistant column above the composer."""
    H,W=gray.shape;x,y,_,_=toolbar
    marker_ref,actions_ref=references(str(templates))
    l=max(0,x-round(24*s));r=min(W,x+round(188*s))
    # Doubao can show an image-complete badge or a thinking-complete badge
    # over a result. Neither alone is proof: the idle composer, image area,
    # action row, and exact current-turn footer are independently checked.
    # Reject distinct positions across all templates, not just duplicates.
    t=max(0,round(60*s));b=max(0,y-round(145*s))
    if l>=r or t>=b:return None
    roi=gray[t:b,l:r];hits=[]
    for kind,ref in marker_references(str(templates),allow_thinking):
        found=match(roi,ref,s)
        if not found or found[0]<.94:continue
        score,(u,v,w,h)=found
        masked=roi.copy();masked[max(0,v-h//2):min(roi.shape[0],v+h+h//2),:]=255
        other=match(masked,ref,s)
        if other and other[0]>=.94:return None
        hits.append(((l+u,t+v,w,h),round(score,3),kind))
    if not hits:return None
    if any(abs(a[0][0]-hits[0][0][0])>5*s or abs(a[0][1]-hits[0][0][1])>5*s for a in hits):return None
    (mx,my,mw,mh),ms,kind=max(hits,key=lambda a:a[1])
    # Real Doubao 4-image reply: icons in its action row can differ slightly
    # in antialiasing (observed score 0.930). Keep unique-position, geometry,
    # idle-composer and exact current-turn marker checks intact.
    a=unique_match(gray,(l,my+mh+round(100*s),r,max(0,y-round(75*s))),actions_ref,s,threshold=.92)
    if not a:return None
    (ax,ay,aw,ah),ascore=a
    if abs(ax-mx)>12*s or not 100*s<=y-ay<=195*s or not 150*s<=ay-my<=850*s:return None
    return {'result_marker_rect':(mx,my,mw,mh),'result_actions_rect':(ax,ay,aw,ah),
            'marker_score':ms,'action_score':ascore,'scale':s,'marker_kind':kind}

def interior_point(info,shape):
    x,y,_,_=info['result_marker_rect'];s=info['scale'];ay=info['result_actions_rect'][1]
    H,W=shape[:2]
    p=(round(x+84*s),round(y+105*s))
    if 0<p[0]<W and 0<p[1]<min(H,ay-35*s):return p
    return None

def overlay_bottom(before,hover,info):
    """The hover gradient darkens the bottom of the image card. Find the last
    broad, contiguous changed row. No product template or fixed screen pixels."""
    if before.shape!=hover.shape:return None
    x,y,_,_=info['result_marker_rect'];s=info['scale'];ay=info['result_actions_rect'][1]
    H,W=before.shape[:2];l=max(0,round(x+10*s));r=min(W,round(x+180*s));t=max(0,round(y+78*s));b=min(H,round(ay-40*s))
    if l>=r or t>=b:return None
    diff=before[t:b,l:r].astype(np.int16)-hover[t:b,l:r].astype(np.int16)
    if diff.ndim==3:diff=diff.mean(axis=2)
    rows=np.mean(diff>=10,axis=1)>=.32
    # Reject a small cursor-shaped or text-shaped difference.
    idx=np.where(rows)[0];groups=np.split(idx,np.where(np.diff(idx)>1)[0]+1)
    candidates=[g for g in groups if len(g)>=round(25*s)]
    if len(candidates)!=1:return None
    bottom=t+int(candidates[0][-1])+1
    if not y+100*s<=bottom<=ay-45*s:return None
    return bottom

def button_candidates(info,shape,bottom=None):
    x,y,_,_=info['result_marker_rect'];s=info['scale'];ay=info['result_actions_rect'][1];H,W=shape[:2]
    pts=[]
    # Gradient edge first. If not visible (e.g. dark image), derive candidate
    # rows from the assistant action bar and possible caption line heights.
    for cy in ([bottom-24*s,bottom-20*s,bottom-28*s] if bottom is not None else [])+[ay-(96+dy)*s for dy in (0,5,-5,24,29,19,48,53,43,72,77,67)]:
        p=(round(x+62*s),round(cy))
        if 0<p[0]<W and y+73*s<=p[1]<min(H,ay-40*s) and p not in pts:pts.append(p)
    return pts

def same_landmarks(a,b):
    return (all(k in a and k in b and all(abs(x-y)<=2 for x,y in zip(a[k],b[k]))
                for k in ('result_marker_rect','result_actions_rect')) and abs(a['scale']-b['scale'])<.025)
