"""Read-only visual corroboration for the observed Doubao empty composer.
Never clicks, types, uploads or treats visual match as login verification.
"""
from pathlib import Path
import math

def rect4(value):
    try:
        v=list(value)
        if len(v)!=4: return None
        x,y,w,h=map(float,v)
        if not all(math.isfinite(i) for i in (x,y,w,h)) or w<=0 or h<=0: return None
        return [round(x),round(y),round(x+w),round(y+h)]
    except (ValueError,TypeError,OverflowError): return None

def spatial_match(candidates, placeholder, toolbar, origin):
    # A candidate must cover the placeholder and not just be a giant page group.
    ox,oy=origin; x,y,w,h=placeholder; tx,ty,tw,th=toolbar
    px,py=x+ox+w/2,y+oy+h/2
    hits=[]
    for c in candidates:
        r=c.get('rect')
        if not r or len(r)!=4: continue
        l,t,rr,b=r
        if (c.get('focusable') and c.get('text_pattern') and l-6<=px<=rr+6 and t-6<=py<=b+6
                and 0<rr-l<=max(1600,tw*5) and 0<b-t<=max(180,8*h)
                and b<=oy+ty+th+30): hits.append(r)
    return {'matching_candidates':len(hits),'candidate_rect':hits[0] if len(hits)==1 else None}

def visual_check(path, candidates, origin=(0,0), templates=None):
    import cv2
    import numpy as np
    from PIL import Image
    root=Path(templates or Path(__file__).resolve().parent)
    im=np.array(Image.open(path).convert('L')); H,W=im.shape
    if H<350 or W<500: return {'status':'image_too_small'}
    # Search bottom portion across varying display scales; no fixed click coordinates.
    y0=int(H*.55); region=im[y0:,:]
    refs=[np.array(Image.open(root/f).convert('L')) for f in ('doubao_placeholder.png','doubao_tools.png')]
    pairs=[]
    for scale in (.65,.75,.85,.9,1.,1.1,1.15,1.25,1.4,1.5,1.75,2.):
        mats=[]
        for ref in refs:
            hh,ww=ref.shape; w,h=round(ww*scale),round(hh*scale)
            if h>=region.shape[0] or w>=W: break
            temp=cv2.resize(ref,(w,h),interpolation=cv2.INTER_LINEAR)
            res=cv2.matchTemplate(region,temp,cv2.TM_CCOEFF_NORMED)
            mats.append((res,w,h))
        if len(mats)!=2: continue
        res,w,h=mats[0]; tool,tw,th=mats[1]
        # Collect up to three separated possible placeholder locations.
        for _ in range(3):
            _,v,_,(x,y)=cv2.minMaxLoc(res)
            if v<.78: break
            res[max(0,y-h):y+h+1,max(0,x-w):x+w+1]=-1
            # toolbar should be beneath the placeholder and start near its left edge
            l=max(0,x-round(35*scale)); r=min(tool.shape[1],x+round(35*scale)+1)
            t=max(0,y+round(24*scale)); b=min(tool.shape[0],y+round(85*scale)+1)
            if l>=r or t>=b: continue
            _,v2,_,(dx,dy)=cv2.minMaxLoc(tool[t:b,l:r])
            if v2>=.80: pairs.append((min(v,v2),[x,y+y0,w,h],[l+dx,t+dy+y0,tw,th],v,v2))
    if not pairs: return {'status':'visual_unverified'}
    pairs.sort(key=lambda p:p[0],reverse=True); best=pairs[0]; _,p,t,v,v2=best
    if any(abs(a[1][0]-p[0])>max(30,p[2]//2) or abs(a[1][1]-p[1])>max(20,p[3]) for a in pairs[1:]):
        return {'status':'visual_ambiguous'}
    cross=spatial_match(candidates,p,t,origin)
    return {'status':'visual_and_uia_candidate_aligned' if cross['matching_candidates']==1 else 'visual_composer_detected', 'placeholder_rect':p,'toolbar_rect':t,'placeholder_score':round(v,3),'toolbar_score':round(v2,3),**cross,'login_verified':False,'action_authorized':False}
