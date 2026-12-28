"""Move the pointer away from hover previews without clicking or closing anything.

Only the verified foreground ERP main window is eligible. Choose an exposed
interior point of the native caption from live geometry (no fixed screen
coordinates). Never park in a child/editor, an image, a foreign window, the
system buttons, or while a mouse button is being held.
"""
import time

def caption_points(window,client):
    """Return points above the client, in the horizontal middle of the caption."""
    l,t,r,b=window;cl,ct,cr,cb=client
    if not (l<=cl<cr<=r and t<ct<cb<=b and r-l>=180 and ct-t>=12):
        return []
    # Between the top resize border and client top; avoid both caption ends.
    y=ct-min(10,max(5,(ct-t)//3))
    if not t+4<=y<ct-2:return []
    return [(l+int((r-l)*f),y) for f in (.40,.55,.28,.68)]

def mouse_buttons_down():
    import ctypes
    key=ctypes.windll.user32.GetAsyncKeyState
    return any(key(v)&0x8000 for v in (1,2,4,5,6))

class PointerHeld(RuntimeError):
    pass

class HoverParking:
    def __init__(self,g,hwnd,guard,*,sleep=time.sleep,held=None):
        self.g=g;self.hwnd=hwnd;self.guard=guard;self.sleep=sleep
        self.held=held or mouse_buttons_down
        self.events=[];self.moves=0
    def note(self,reason,state,**extra):
        event={'reason':reason,'state':state,**extra}
        if not self.events or self.events[-1]!=event:
            self.events=(self.events+[event])[-40:]
        return state
    def snapshot(self):
        return {'move_count':self.moves,'events':list(self.events)}
    def geometry(self):
        g=self.g;h=self.hwnd
        win=tuple(g.GetWindowRect(h));l,t,r,b=g.GetClientRect(h)
        a,c=g.ClientToScreen(h,(l,t));d,e=g.ClientToScreen(h,(r,b))
        return win,(a,c,d,e)
    def park_after_slots(self,container,slots,reason='read_only'):
        """Move over a verified blank part of the *same* image container.

        Only pointer movement, never a click. The candidate must be to the
        right of all visible image slots and owned directly by the container.
        """
        g=self.g;self.guard();h=container['hwnd'];rect=tuple(container['rect'])
        if self.held():raise PointerHeld('鼠标按键已按下，未移动鼠标。')
        if not (g.IsWindow(h) and g.IsWindowVisible(h) and g.IsWindowEnabled(h) and g.IsChild(self.hwnd,h)):
            return self.note(reason,'empty_area_identity_unverified')
        if tuple(g.GetWindowRect(h))!=rect or not slots:return self.note(reason,'empty_area_changed')
        l,t,r,b=rect;right=l
        for n in slots:
            nr=tuple(n['rect']);nh=n['hwnd']
            if (not g.IsWindow(nh) or g.GetParent(nh)!=h or tuple(g.GetWindowRect(nh))!=nr
                    or not (l<=nr[0]<nr[2]<=r and t<=nr[1]<nr[3]<=b)):
                return self.note(reason,'empty_area_slot_changed')
            right=max(right,nr[2])
        if r-right<24 or b-t<16:return self.note(reason,'no_empty_image_area')
        p=(right+(r-right)//2,(t+b)//2)
        if g.WindowFromPoint(p)!=h:return self.note(reason,'empty_area_covered')
        if tuple(g.GetCursorPos())==p:return 'already_parked_empty_area'
        self.guard()
        if self.held():raise PointerHeld('鼠标按键已按下，未移动鼠标。')
        if tuple(g.GetWindowRect(h))!=rect or g.WindowFromPoint(p)!=h:return self.note(reason,'empty_area_changed')
        for n in slots:
            if g.GetParent(n['hwnd'])!=h or tuple(g.GetWindowRect(n['hwnd']))!=tuple(n['rect']):return self.note(reason,'empty_area_slot_changed')
        try:g.SetCursorPos(p)
        except Exception:return self.note(reason,'move_failed')
        self.moves+=1;self.sleep(.65);self.guard()
        return self.note(reason,'parked_empty_area' if tuple(g.GetCursorPos())==p else 'pointer_moved_again',point=list(p))

    def park(self,reason='read_only'):
        g=self.g;h=self.hwnd
        self.guard()
        if not g.IsWindowEnabled(h) or g.GetForegroundWindow()!=h:
            return self.note(reason,'not_main_foreground')
        for _ in range(10):
            if not self.held():break
            self.sleep(.10);self.guard()
        else:
            self.note(reason,'mouse_button_held')
            raise PointerHeld('检测到鼠标按键持续按下；为防误拖动已安全停止，请松开鼠标后恢复任务。')
        try:geo=self.geometry();pts=caption_points(*geo)
        except Exception:
            return self.note(reason,'caption_geometry_unavailable')
        # Root itself must own the hit point, not a popup or child control.
        valid=[p for p in pts if g.WindowFromPoint(p)==h]
        if not valid:return self.note(reason,'no_exposed_caption_point')
        start=tuple(g.GetCursorPos())
        if start in valid:return 'already_parked'
        point=valid[0]
        self.guard()
        if self.geometry()!=geo or g.WindowFromPoint(point)!=h:
            return self.note(reason,'caption_changed')
        if self.held():
            self.note(reason,'mouse_button_held')
            raise PointerHeld('鼠标按键已按下，未移动鼠标；请松开后恢复任务。')
        try:g.SetCursorPos(point)
        except Exception:return self.note(reason,'move_failed')
        self.moves+=1
        # Allow the ERP MouseLeave event and transient enlarged thumbnail to
        # finish repainting. Do not move again if the user takes the pointer.
        self.sleep(.65);self.guard()
        return self.note(reason,'parked' if tuple(g.GetCursorPos())==point else 'pointer_moved_again',
                         point=list(point))
