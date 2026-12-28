"""Prove input focus with browser accessibility or the visible text caret."""
import numpy as np
from image_stage import require

def caret_in_placeholder(rgb,rect):
    """Look for the tall dark insertion caret just inside the gray placeholder.
    The gray placeholder glyphs alone are not accepted as a caret.
    """
    a=np.asarray(rgb);x,y,w,h=map(int,rect);H,W=a.shape[:2]
    if a.ndim!=3 or not (h>=12 and w>=80 and 0<=x<W and 0<=y<y+h<=H):return False
    s=h/24
    l=max(0,x-round(5*s));r=min(W,x+round(14*s))
    t=max(0,y-round(3*s));b=min(H,y+h+round(3*s))
    q=a[t:b,l:r].astype(np.int16).mean(axis=2)
    if q.shape[1]<3:return False
    dark=q<125
    for col in range(1,q.shape[1]-1):
        hits=dark[:,col]
        if hits.sum()<max(9,round(h*.62)):continue
        # Letters/colored controls aren't a tall thin isolated dark bar.
        neighbors=np.maximum(q[:,col-1],q[:,col+1])
        if (neighbors[hits]-q[hits,col]>=65).mean()<.75:continue
        runs=np.split(np.where(hits)[0],np.where(np.diff(np.where(hits)[0])>1)[0]+1)
        if max(map(len,runs),default=0)>=max(9,round(h*.60)):return True
    return False

def focused_editable(a,pt):
    """Positive UIA evidence only; address bar/native edits are not accepted."""
    try:
        from pywinauto.uia_defines import IUIA
        uia=IUIA().iuia;el=uia.GetFocusedElement()
        if not el or not el.CurrentHasKeyboardFocus or el.CurrentControlType not in (50004,50025):return False
        from task04b import address_name
        if address_name(el.CurrentName):return False
        rect=el.CurrentBoundingRectangle
        l,t,r,b=rect.left,rect.top,rect.right,rect.bottom
        if not (l<=pt[0]<=r and t<=pt[1]<=b and 0<b-t<=350 and 0<r-l<=1800):return False
        walker=uia.RawViewWalker;node=el;doc=False
        for _ in range(60):
            if node is None:break
            if node.CurrentControlType==50030:doc=True
            if node.CurrentNativeWindowHandle==a.h:return doc
            node=walker.GetParentElement(node)
    except Exception:pass
    return False

def focus_input(a,pt):
    """Click the verified placeholder and wait for actual text focus evidence."""
    import time
    from PIL import ImageGrab
    g=a.last_composer_geometry;x,y,w,h=g['placeholder_rect'];ox,oy=g['screen_origin']
    # Click the beginning of the text area, never the attachment or toolbar.
    p=(ox+x+max(7,min(14,w//5)),oy+y+h//2)
    require(abs(pt[1]-p[1])<=max(3,h//2),'文本输入位置与最新截图不符。')
    a.hit(p);a.click(p)
    l=max(0,x-round(h/3));t=max(0,y-round(h/3))
    r=x+round(h*1.1);b=y+h+round(h/3)
    observed={'click_point':list(p),'method':'unverified','samples':0}
    if not hasattr(a,'focus_proofs'):a.focus_proofs=[]
    a.focus_proofs.append(observed)
    for _ in range(10):
        time.sleep(.14)
        a.guard();a.hit(p)
        if focused_editable(a,p):
            observed['method']='uia_document_editable';return observed
        im=ImageGrab.grab(bbox=(ox+l,oy+t,ox+r,oy+b),all_screens=True).convert('RGB')
        a.guard();observed['samples']+=1
        a.focus_probe=im.copy()
        # The capture is deliberately narrow; extend the logical placeholder
        # width for the guard since only the start is inspected.
        q=np.asarray(im);rect=(x-l,y-t,max(80,w),h)
        if caret_in_placeholder(q,rect):
            observed['method']='visible_text_caret';return observed
    raise RuntimeError('已点击输入框，但未核实文本插入光标或网页编辑焦点，未执行 Ctrl+V。')
