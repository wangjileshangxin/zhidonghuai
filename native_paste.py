"""Native Windows Ctrl+V, with explicit input dispatch result and focus guard."""
import ctypes as C
from image_stage import require
U32=C.c_uint32; I32=C.c_int32; U16=C.c_uint16; PTR=C.c_size_t
class KEYBDINPUT(C.Structure):
    _fields_=[('wVk',U16),('wScan',U16),('dwFlags',U32),('time',U32),('dwExtraInfo',PTR)]
class MOUSEINPUT(C.Structure):
    _fields_=[('dx',I32),('dy',I32),('mouseData',U32),('dwFlags',U32),('time',U32),('dwExtraInfo',PTR)]
class HARDWAREINPUT(C.Structure):
    _fields_=[('uMsg',U32),('wParamL',U16),('wParamH',U16)]
class EVENT(C.Union):
    _fields_=[('ki',KEYBDINPUT),('mi',MOUSEINPUT),('hi',HARDWAREINPUT)]
class INPUT(C.Structure):
    _fields_=[('type',U32),('event',EVENT)]
class RECT(C.Structure):
    _fields_=[('left',I32),('top',I32),('right',I32),('bottom',I32)]
class GUI(C.Structure):
    _fields_=[('cbSize',U32),('flags',U32)]+[(n,C.c_void_p) for n in ('hwndActive','hwndFocus','hwndCapture','hwndMenuOwner','hwndMoveSize','hwndCaret')]+[('rcCaret',RECT)]

def keyboard_events():
    events=(INPUT*4)()
    for i,(key,flags) in enumerate(((0x11,0),(0x56,0),(0x56,2),(0x11,2))):
        events[i].type=1;events[i].event.ki=KEYBDINPUT(key,0,flags,0,0)
    return events

def focused_control(a,user):
    info=GUI();info.cbSize=C.sizeof(info)
    thread=a.wp.GetWindowThreadProcessId(a.h)[0]
    require(user.GetGUIThreadInfo(thread,C.byref(info)),'无法核对实际键盘焦点，未粘贴。')
    h=info.hwndFocus
    require(h and a.g.GetAncestor(h,2)==a.h,'键盘焦点不在目标浏览器，未粘贴。')
    cls=a.g.GetClassName(h)
    require(cls not in ('Edit','ComboBox','ComboBoxEx32'),'键盘焦点位于原生编辑框而非网页，未粘贴。')
    return {'focused_hwnd':int(h),'focused_class':cls}

def press_sequence(a,user,sleep):
    """Paced physical-style keystrokes, each with a dispatch count."""
    events=keyboard_events();n=0
    try:
        for i in range(4):
            require(a.g.GetForegroundWindow()==a.h and not a.g.IsIconic(a.h),'粘贴按键途中焦点离开目标浏览器，禁止重试。')
            accepted=int(user.SendInput(1,C.pointer(events[i]),C.sizeof(INPUT)))
            require(accepted==1,'系统未接受完整 Ctrl+V 按键，禁止自动重试。')
            n+=1
            if i<3:sleep(.06)
    finally:
        if n!=4:
            # Release modifiers potentially held by our partial dispatch.
            if n==2:user.SendInput(1,C.pointer(events[2]),C.sizeof(INPUT))
            if n>=1:user.SendInput(1,C.pointer(events[3]),C.sizeof(INPUT))
    return n

def dispatch(a):
    import time
    user=C.windll.user32
    user.GetGUIThreadInfo.argtypes=[U32,C.POINTER(GUI)];user.GetGUIThreadInfo.restype=C.c_int
    user.SendInput.argtypes=[U32,C.POINTER(INPUT),C.c_int];user.SendInput.restype=U32
    a.guard();evidence=focused_control(a,user)
    require(not any(user.GetAsyncKeyState(k)&0x8000 for k in (0x10,0x11,0x12,0x5b,0x5c)),'检测到修饰键仍按下，未粘贴。')
    a.guard();n=press_sequence(a,user,time.sleep)
    evidence.update(native_events_accepted=n,dispatch_mode='paced_ctrl_v')
    return evidence
