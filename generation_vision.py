"""Generation-only vision. Retain OpenCV matching where installed, with a
real normalized-correlation NumPy/Pillow backend for offline verification."""
import numpy as np
from PIL import Image
try:
    import cv2
except ImportError:
    cv2=None

def grayscale(rgb):
    rgb=np.asarray(rgb,dtype=np.uint8)
    if cv2 is not None:return cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
    return np.asarray(Image.fromarray(rgb).convert('L'))

def ocr_image(roi):
    if cv2 is not None:return cv2.cvtColor(cv2.resize(roi,None,fx=1.5,fy=1.5),cv2.COLOR_GRAY2BGR)
    h,w=roi.shape
    return np.asarray(Image.fromarray(roi).resize((round(w*1.5),round(h*1.5)),Image.Resampling.BILINEAR).convert('RGB'))

def _sum_windows(array,h,w):
    table=np.pad(array.cumsum(axis=0).cumsum(axis=1),((1,0),(1,0)))
    return table[h:,w:]-table[:-h,w:]-table[h:,:-w]+table[:-h,:-w]

def match(gray,ref,scale):
    h,w=ref.shape;w,h=round(w*scale),round(h*scale)
    H,W=gray.shape
    if min(w,h)<2 or h>H or w>W:return None
    if cv2 is not None:
        r=cv2.matchTemplate(gray,cv2.resize(ref,(w,h)),cv2.TM_CCOEFF_NORMED)
        _,score,_,(x,y)=cv2.minMaxLoc(r)
        return float(score),(x,y,w,h)
    # Valid-location zero-mean normalized cross correlation. Integral sums
    # compute local window variance; FFT computes the correlation numerator.
    t=np.asarray(Image.fromarray(ref).resize((w,h),Image.Resampling.BILINEAR),dtype='float64')
    t-=t.mean();tn=(t*t).sum()
    if tn<=1e-10:return None
    a=np.asarray(gray,dtype='float64');ss=_sum_windows(a,h,w);s2=_sum_windows(a*a,h,w)
    var=np.maximum(0,s2-ss*ss/(h*w))
    shape=(1<<(H-1).bit_length(),1<<(W-1).bit_length())
    corr=np.fft.irfftn(np.fft.rfftn(a,s=shape,axes=(0,1))*np.fft.rfftn(t[::-1,::-1],s=shape,axes=(0,1)),s=shape,axes=(0,1))[h-1:H,w-1:W]
    valid=var>1e-8;score=np.zeros_like(var);np.divide(corr,np.sqrt(var*tn),out=score,where=valid)
    y,x=np.unravel_index(score.argmax(),score.shape)
    return float(np.clip(score[y,x],-1,1)),(int(x),int(y),w,h)
