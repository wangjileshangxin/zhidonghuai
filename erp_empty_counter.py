"""Conservative recognition of the native ETextAreaMulti character counter.

This is not general OCR. A verified target's bottom-right interior contains
a small right-aligned decimal counter. Only one isolated, centred closed
oval resembling the digit zero is accepted; ambiguous imagery is rejected.
"""
from collections import deque


def zero_shape(image):
    """Return evidence for a single 0 in an *inset* counter crop.

    No character detection model is required. Refuse partial glyphs, multiple
    digits, text, non-white backgrounds, off-centre holes and broken strokes.
    """
    import numpy as np
    a=np.asarray(image.convert('L'),dtype=np.int16)
    if a.ndim!=2 or min(a.shape)<9 or max(a.shape)>300:return False
    H,W=a.shape
    if np.median(a)<237:return False
    mask=a<=215
    yy,xx=np.where(mask)
    if not len(xx):return False
    x0,x1,y0,y1=int(xx.min()),int(xx.max()),int(yy.min()),int(yy.max())
    w,h=x1-x0+1,y1-y0+1
    # The native counter is anchored at bottom right; a digit at the crop
    # edge could be clipped. Do not accept a 0 from a multi-digit number.
    if not (2<=W-1-x1<=19 and 2<=H-1-y1<=20 and x0>0 and y0>0):return False
    if not (4<=w<=17 and 6<=h<=25 and .35<=w/h<=.83):return False
    m=mask[y0:y1+1,x0:x1+1]
    density=float(m.mean())
    if not .24<=density<=.82:return False
    # Require every foreground pixel to be connected through its eight
    # neighbours; then find the enclosed white component with four neighbours.
    def components(a,diagonal):
        found=[];seen=set();H,W=a.shape
        dirs=((-1,0),(1,0),(0,-1),(0,1))
        if diagonal:dirs+=((-1,-1),(-1,1),(1,-1),(1,1))
        for y,x in zip(*np.where(a)):
            key=(int(y),int(x))
            if key in seen:continue
            q=deque([key]);seen.add(key);part=[]
            while q:
                cy,cx=q.popleft();part.append((cy,cx))
                for dy,dx in dirs:
                    ny,nx=cy+dy,cx+dx
                    if 0<=ny<H and 0<=nx<W and a[ny,nx] and (ny,nx) not in seen:
                        seen.add((ny,nx));q.append((ny,nx))
            found.append(part)
        return found
    if len(components(m,True))!=1:return False
    holes=[]
    for p in components(~m,False):
        if all(0<y<h-1 and 0<x<w-1 for y,x in p):holes.append(p)
    if len(holes)!=1:return False
    p=holes[0];ys=[y for y,x in p];xs=[x for y,x in p]
    if not (.45*h<=max(ys)-min(ys)+1<=.90*h and .20*w<=max(xs)-min(xs)+1<=.80*w):return False
    if not (.34<=sum(ys)/len(ys)/(h-1)<=.66 and .25<=sum(xs)/len(xs)/(w-1)<=.75):return False
    # Reject six/nine and asymmetric glyphs; light antialiasing may make
    # a few pixels asymmetric, but the top and bottom rings must match.
    if float(np.mean(m!=m[::-1,:]))>.28:return False
    if float(np.mean(m!=m[:,::-1]))>.45:return False
    return True


def counter_area(rect):
    l,t,r,b=rect
    # Exclude the painted frame at bottom/right. Keep the full numeric width
    # so a multi-digit number cannot be mistaken for its last zero.
    return (max(l+3,r-78),max(t+3,b-27),r-3,b-3)
