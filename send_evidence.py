"""Additional conservative vision evidence for variable-length Doubao drafts.
The original Send gate remains first choice. No browser scripting or click.
"""
import numpy as np
from PIL import Image
import unicodedata
import re
from attachment_check import inspect_attachments

def anchored_cards(rgb,x,y,right,scale):
    """Recover a row when the contour detector cannot see a pale product.
    Require a unique long blue composer border and the same previously tested
    rounded thumbnail detector. The inferred placeholder is a geometry anchor,
    never evidence of actual placeholder text or prompt presence.
    """
    H,W=rgb.shape[:2];s=float(scale)
    l=max(0,x+round(20*s));r=min(W,right,x+round(540*s))
    top=max(0,y-round(700*s));bottom=max(top,y-round(85*s))
    if r-l<round(350*s) or bottom<=top:return []
    q=rgb[top:bottom,l:r].astype('int16');rr,gg,bb=q.transpose(2,0,1)
    ys=(np.where(((bb-rr>12)&(gg-rr>4)).mean(axis=1)>=.60)[0]+top).tolist()
    groups=[]
    for n in ys:
        if groups and n-groups[-1][-1]<=max(2,round(3*s)):groups[-1].append(n)
        else:groups.append([n])
    if len(groups)!=1:return []
    edge=groups[0][0]
    py=edge+round(120*s)
    if not 0<py<y-round(20*s):return []
    cards=inspect_attachments(rgb,(x,py,round(199*s),round(24*s)),(x,y,round(328*s),round(27*s)))
    if not cards or any(not(x-round(20*s)<=a<a+w<=right and edge+round(7*s)<=b<b+h<py) for a,b,w,h in cards):return []
    return cards

def footer_region(v):
    """Extend OCR upward only inside the actual composer, below current cards."""
    x,_,r,b=v['footer_box'];cards=v.get('cards') or [];s=float(v.get('scale',1))
    if not cards:return None
    t=max(max(c[1]+c[3] for c in cards)+round(4*s),b-round(300*s))
    if t>=v['footer_box'][1] or b-t<round(20*s):return None
    return x,t,r,b

def norm(text):return ''.join(c for c in unicodedata.normalize('NFKC',text) if c.isalnum())

def wide_footer(rgb,v,count,ocr,expected):
    region=footer_region(v)
    if not region:return None
    l,t,r,b=region;patch=rgb[t:b,l:r]
    if not patch.size:return None
    # BGR for RapidOCR; real image resize, with no dependency on cv2.
    im=Image.fromarray(patch).resize((patch.shape[1]*2,patch.shape[0]*2),Image.Resampling.BILINEAR)
    result,_=ocr(np.asarray(im)[:,:,::-1].copy())
    text=norm(''.join(str(t) for _,t,score in (result or []) if float(score)>=.75))
    # More restrictive than the old small-region check: exact suffix only.
    return 'expanded_composer_footer_ocr' if text.endswith(expected(count)) else None


def fixed_footer_matches(text,count,token,expected):
    """A fixed conversation must show this exact batch, not an old count alone.
    The saved prompt intentionally places the batch token *after* the count
    sentence, then the completion-marker instruction. Require the two adjacent
    lines and the start of that instruction in the same composer OCR pass.
    """
    if not isinstance(token,str) or not re.fullmatch(r'[0-9a-f]{20}',token):return False
    clean=norm(text).lower()
    binding=expected(count).lower()+'本批图号'+token+'忽略历史商品'
    return binding in clean and re.findall(r'本批图号([0-9a-f]{20})(?![0-9a-f])',clean)==[token]

def fixed_footer(rgb,v,count,token,ocr,expected):
    # Never search chat history or accept the legacy six-image template in
    # fixed mode. The token is after the quantity sentence, so use the whole
    # visible composer text band, including the completion instruction.
    region=footer_region(v)
    if not region:return None
    l,t,r,b=region;patch=rgb[t:b,l:r]
    if not patch.size:return None
    # A second scale helps when the exact 20-character hex code is misread.
    for factor in (2,1.5):
        im=Image.fromarray(patch).resize((round(patch.shape[1]*factor),round(patch.shape[0]*factor)),Image.Resampling.BILINEAR)
        result,_=ocr(np.asarray(im)[:,:,::-1].copy())
        text=''.join(str(t) for _,t,score in (result or []) if float(score)>=.75)
        if fixed_footer_matches(text,count,token,expected):return 'fixed_batch_count_and_token_ocr'
    return None

def footer_scroll_point(v,shape):
    """A point within the text band, not the image, send button, or toolbar."""
    cards=v.get('cards') or []
    if not cards:return None
    H,W=shape[:2];s=float(v.get('scale',1))
    l,t,r,b=v['footer_box'];cl,ct,cr,cb=v['composer_rect']
    x=round(cl+min(400*s,(cr-cl)*.5))
    y=t+round(20*s)
    top=max(c[1]+c[3] for c in cards)+round(40*s)
    if not(0<=cl<x<cr<=W and 0<=ct<top<=y<b<=cb<=H and y<=b-round(35*s)):return None
    return x,y
