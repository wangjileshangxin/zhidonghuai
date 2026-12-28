"""Find Doubao's jump-to-latest control using the existing composer anchor.
The cue is navigation only; it is never proof of a generated reply.
"""
from functools import lru_cache
from pathlib import Path
import numpy as np
from PIL import Image
from generation_vision import grayscale, match
from generation_watch import refs
from reply_viewport import below_view_cue

@lru_cache(maxsize=8)
def reference(folder):
    return np.asarray(Image.open(Path(folder)/'copy_latest_arrow.png').convert('L'))

def find_cue(rgb, templates):
    gray=grayscale(rgb); H,W=gray.shape
    if H<300 or W<500:return None
    toolbar=refs(str(templates))['toolbar']; candidates=[]
    for s in (.75,.85,.9,1.,1.1,1.15,1.25,1.4,1.5):
        top=int(H*.65); a=match(gray[top:,:],toolbar,s)
        if not a or a[0]<.86:continue
        score,(x,y,w,h)=a; y+=top
        candidates.append((score,s,x,y,w,h))
    if not candidates:return None
    _,s,x,y,w,h=max(candidates)
    cue=below_view_cue(gray,(x,y,w,h),s,templates,allow_marker=False)
    if cue:return cue
    # Doubao's newer copy-chat control is a plain arrow, not the older
    # circled icon. Search only the narrow area above the verified composer.
    l=max(0,round(x+470*s));r=min(W,round(x+605*s))
    t=max(0,round(y-180*s));b=min(H,round(y-80*s))
    region=gray[t:b,l:r]
    if not region.size:return None
    ref=reference(str(templates)); a=match(region,ref,s)
    if not a or a[0]<.97:return None
    score,(rx,ry,aw,ah)=a
    masked=region.copy()
    masked[max(0,ry-ah):min(region.shape[0],ry+2*ah),max(0,rx-aw):min(region.shape[1],rx+2*aw)]=255
    other=match(masked,ref,s)
    if other and other[0]>=.97:return None
    ax,ay=l+rx,t+ry
    return {'scroll_method':'latest_reply_arrow','scroll_rect':(ax,ay,aw,ah),
            'scroll_point':(round(ax+aw/2),round(ay+ah/2)),'scroll_score':round(float(score),3)}
