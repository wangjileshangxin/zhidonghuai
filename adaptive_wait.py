"""Bounded, adaptive polling. Native hung indication is advisory, not readiness."""
import time
FAST_DELAYS=(.25,.5,1.,2.,3.)
DETAIL_TIMEOUT=180
ARCHIVE_TIMEOUT=420
BROWSER_TIMEOUT=180

def delay_for(attempt):
    return FAST_DELAYS[attempt] if 0<=attempt<len(FAST_DELAYS) else 4.

def pause(deadline,attempt,*,verified=False,clock=time.monotonic,sleep=time.sleep):
    remaining=deadline-clock()
    if remaining<=0:return False
    sleep(min(.35 if verified else delay_for(attempt),remaining))
    return clock()<deadline

def is_hung(hwnd):
    # IsHungAppWindow is only a hint: a responsive message loop can still have a slow network request.
    import ctypes,os
    if os.name!='nt':return False
    try:
        fn=ctypes.windll.user32.IsHungAppWindow
        fn.argtypes=[ctypes.c_void_p];fn.restype=ctypes.c_int
        return bool(fn(hwnd))
    except (AttributeError,OSError):return False

def wait_responsive(hwnd,guard,timeout=30,*,hung=is_hung,clock=time.monotonic,sleep=time.sleep):
    deadline=clock()+timeout; attempt=0
    while clock()<deadline:
        guard()
        if not hung(hwnd):return True
        if not pause(deadline,attempt,clock=clock,sleep=sleep):break
        attempt+=1
    return False

def wait_value(read,guard,timeout=15,*,clock=time.monotonic,sleep=time.sleep):
    deadline=clock()+timeout;attempt=0
    while clock()<deadline:
        guard();value=read()
        if clock()>=deadline:return None
        if value is not None:return value
        if not pause(deadline,attempt,clock=clock,sleep=sleep):break
        attempt+=1
    return None

_ocr_engine=None
def get_ocr_engine():
    global _ocr_engine
    if _ocr_engine is None:
        from rapidocr_onnxruntime import RapidOCR
        _ocr_engine=RapidOCR()
    return _ocr_engine
