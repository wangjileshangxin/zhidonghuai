"""Small, live-checked detail header captures. Never allow unrelated windows."""
import time

class RegionObstructed(RuntimeError):
    pass


def detail_header(panel, scroll, category):
    """Derive the header from current control rectangles, not desktop coordinates."""
    l,t,r,b=panel['rect']; sl,st,sr,sb=scroll['rect']; cl,ct,cr,cb=category['rect']
    offset=st-t
    if not (20<=offset<=100 and l<=sl<sr<=r and st<sb and
            sl<=cl<cr<=sr and st<=ct<cb<=min(sb,b)):
        raise RuntimeError('详情标签或分类控件位置异常')
    end=cb+min(4, max(0,min(sb,b)-cb))
    if not (20<=end-st<=180 and end<=b):
        raise RuntimeError('详情头部范围异常')
    return (l,t,r,end),offset


def samples(rect):
    l,t,r,b=rect
    if r-l<10 or b-t<10: raise RuntimeError('截图区域太小')
    return [(x,y) for x in (l+3,(l+r)//2,r-4) for y in (t+3,(t+b)//2,b-4)]


def checked_grab(g, node, rect, foreground, grab, report, label, attempts=3, sleep=time.sleep, on_obstructed=None):
    """Recheck target geometry, ownership and visibility before/after capture.
    A transient overlay can be retried; no foreground switching or clicks here.
    """
    h=node['hwnd']; rect=tuple(rect)
    l,t,r,b=node['rect']; a,c,d,e=rect
    if not (l<=a<d<=r and t<=c<e<=b): raise RuntimeError('截图范围超出目标控件')
    pts=samples(rect)
    def describe(hh):
        if not hh: return {'hwnd':0}
        out={'hwnd':hh}
        for key,fn in [('title',g.GetWindowText),('class',g.GetClassName),('rect',g.GetWindowRect),('parent',g.GetParent)]:
            try: out[key]=fn(hh)
            except Exception: pass
        return out
    def check(attempt,phase):
        foreground()
        if not g.IsWindow(h) or not g.IsWindowVisible(h) or tuple(g.GetWindowRect(h))!=tuple(node['rect']):
            raise RuntimeError('控件位置或可见状态已变化')
        for pt in pts:
            hit=g.WindowFromPoint(pt)
            if hit!=h and not (hit and g.IsChild(h,hit)):
                report.setdefault('capture_obstructions',[]).append(dict(label=label,attempt=attempt,phase=phase,point=list(pt),region=list(rect),target=describe(h),hit=describe(hit)))
                raise RegionObstructed('控件被遮挡：'+label)
    for attempt in range(1,attempts+1):
        try:
            check(attempt,'before')
            image=grab(rect).convert('RGB')
            if image.size!=(d-a,e-c): raise RuntimeError('截图尺寸不一致')
            check(attempt,'after')
            return image
        except RegionObstructed:
            if attempt==attempts: raise
            if on_obstructed is not None:
                on_obstructed()  # pointer-only recovery; next iteration fully rechecks geometry
            sleep(.45)
