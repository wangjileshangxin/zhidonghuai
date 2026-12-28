"""Guarded visual detection for a scrolled-up Doubao result area.
A scroll cue is not generation completion or download proof.
"""
from functools import lru_cache
from pathlib import Path
import numpy as np
from PIL import Image
from result_card_vision import references,unique_match
from generation_vision import match

@lru_cache(maxsize=8)
def arrow_reference(folder):
    return np.asarray(Image.open(Path(folder)/'latest_reply_arrow.png').convert('L'))

def below_view_cue(gray,toolbar,s,templates,allow_marker=True):
    """Only search the narrow center immediately ABOVE the verified composer.
    A separate optional cue is a completed-tool marker close to the composer,
    without a fully visible result. It authorizes a wheel scroll, not a click."""
    H,W=gray.shape;x,y,_,_=toolbar
    l=max(0,round(x+445*s));r=min(W,round(x+625*s))
    t=max(0,round(y-210*s));b=min(H,round(y-65*s))
    ref=arrow_reference(str(templates))
    region=gray[t:b,l:r]
    a=match(region,ref,s) if l<r and t<b else None
    if a and a[0]>=.92:
        score,(rx,ry,aw,ah)=a
        masked=region.copy()
        masked[max(0,ry-ah//2):min(region.shape[0],ry+ah+ah//2),max(0,rx-aw//2):min(region.shape[1],rx+aw+aw//2)]=255
        other=match(masked,ref,s)
        if other and other[0]>=.92:return None
        ax,ay=l+rx,t+ry
        cx,cy=ax+aw/2,ay+ah/2
        if 470*s<=cx-x<=605*s and 80*s<=y-cy<=180*s:
            return {'scroll_method':'latest_reply_arrow','scroll_rect':(ax,ay,aw,ah),
                    'scroll_point':(int(cx),int(cy)),'scroll_score':round(float(score),3)}
    if not allow_marker:return None
    # No arrow: only a near-bottom single completion badge is enough for a
    # bounded wheel-down in the conversation (not the input field). A full
    # completion candidate takes precedence over this weaker cue.
    marker_ref,_=references(str(templates))
    a=unique_match(gray,(max(0,round(x-24*s)),max(0,round(y-340*s)),
                        min(W,round(x+188*s)),max(0,round(y-95*s))),marker_ref,s)
    if not a:return None
    (mx,my,mw,mh),score=a
    px,py=round(x+530*s),round(y-190*s)
    if 0<px<W and 0<py<H and 100*s<=y-my<=340*s:
        return {'scroll_method':'conversation_wheel','scroll_rect':(mx,my,mw,mh),
                'scroll_point':(px,py),'scroll_score':round(float(score),3)}
    return None

def stable_cue(first,second):
    return (first.get('state')==second.get('state')=='result_below_view'
            and first.get('scroll_method')==second.get('scroll_method')
            and all(abs(a-b)<=3 for a,b in zip(first['scroll_rect'],second['scroll_rect']))
            and all(abs(a-b)<=3 for a,b in zip(first['scroll_point'],second['scroll_point'])))
