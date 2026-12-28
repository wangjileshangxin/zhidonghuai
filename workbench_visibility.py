"""Keep the dashboard mapped; show a compact, non-activating progress overlay.
No foreground activation or input is needed for progress updates.
"""
import os,time
from pathlib import Path

class AlreadyRunning(RuntimeError):pass

class InstanceLock:
    """OS-held byte/file lock; releases automatically when process exits."""
    def __init__(self,path):self.path=Path(path);self.file=None
    def __enter__(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        f=self.path.open('a+b')
        try:
            if self.path.stat().st_size==0:
                f.write(b'0');f.flush()
            f.seek(0)
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as e:
            f.close();raise AlreadyRunning('已有同类工作台任务运行，请等待结束，禁止重复启动。') from e
        self.file=f;return self
    def __exit__(self,*_):
        if self.file is None:return
        try:
            self.file.seek(0)
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(self.file.fileno(),msvcrt.LK_UNLCK,1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(),fcntl.LOCK_UN)
        finally:self.file.close();self.file=None

def native_overlay(hwnd):
    """Make a Windows overlay non-activating and mouse-transparent.
    Return False if Win32 cannot enforce the styles; don't show unsafe overlay.
    """
    if os.name!='nt':return True
    import ctypes
    from ctypes import wintypes
    u=ctypes.WinDLL('user32',use_last_error=True)
    u.GetAncestor.argtypes=[wintypes.HWND,wintypes.UINT];u.GetAncestor.restype=wintypes.HWND
    top=u.GetAncestor(hwnd,2) or hwnd
    get=u.GetWindowLongW;get.argtypes=[wintypes.HWND,ctypes.c_int];get.restype=ctypes.c_long
    set_=u.SetWindowLongW;set_.argtypes=[wintypes.HWND,ctypes.c_int,ctypes.c_long];set_.restype=ctypes.c_long
    flags=0x08000000|0x00000080|0x00000020|0x00080000 # NOACTIVATE, TOOLWINDOW, TRANSPARENT, LAYERED
    set_(top,-20,get(top,-20)|flags)
    if get(top,-20)&flags!=flags:return False
    u.SetWindowPos.argtypes=[wintypes.HWND,wintypes.HWND,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,wintypes.UINT]
    u.SetWindowPos.restype=wintypes.BOOL
    if not u.SetWindowPos(top,-1,0,0,0,0,0x0001|0x0002|0x0010|0x0020):return False # topmost, noactivate, frame change
    # On supporting Windows versions, omit the overlay from visual recognition
    # screenshots, while it remains visible to the user. Optional, never relied on.
    try:
        u.SetWindowDisplayAffinity.argtypes=[wintypes.HWND,wintypes.DWORD]
        u.SetWindowDisplayAffinity.restype=wintypes.BOOL
        u.SetWindowDisplayAffinity(top,0x11)
    except Exception:pass
    return True

class VisibleTask:
    def __init__(self,root):
        self.root=root;self.panel=None;self.started=None;self.mode=None;self.last=''
    def begin(self,mode):
        self.mode=mode
        if self.started is None:self.started=time.monotonic()
        # Do not hide/minimize the normal dashboard or raise it over target UI.
        if self.panel is not None:return
        import tkinter as tk
        p=tk.Toplevel(self.root);p.withdraw();p.overrideredirect(True)
        p.configure(bg='#15354d');p.attributes('-topmost',True)
        if os.name=='nt':p.attributes('-alpha',.97)
        screen=p.winfo_screenwidth();w=min(460,max(300,screen-32))
        p.geometry(f'{w}x64+{max(0,screen-w-12)}+8')
        self.header=tk.StringVar(value='智赢工作台 · 正在运行')
        self.detail=tk.StringVar(value='正在准备任务，请勿抢占目标窗口')
        tk.Label(p,textvariable=self.header,fg='#ffffff',bg='#15354d',font=('Microsoft YaHei UI',10,'bold'),anchor='w').pack(fill='x',padx=10,pady=(4,0))
        tk.Label(p,textvariable=self.detail,fg='#e6f3fc',bg='#15354d',font=('Microsoft YaHei UI',9),wraplength=w-20,justify='left',anchor='w').pack(fill='x',padx=10)
        p.update_idletasks()
        try:
            # Apply before mapping, again afterward for Tk's wrapper HWND.
            if not native_overlay(p.winfo_id()):raise RuntimeError('无法启用非抢焦点状态窗')
            p.deiconify();p.update_idletasks()
            if not native_overlay(p.winfo_id()):raise RuntimeError('无法启用非抢焦点状态窗')
        except Exception:
            p.destroy();return
        self.panel=p
    def update(self,text):
        if self.panel is None:return
        elapsed=round(time.monotonic()-self.started) if self.started is not None else 0
        self.header.set(f'智赢工作台 · {self.mode} · {elapsed} 秒')
        # Bounded label to keep the overlay out of the browser content area.
        self.detail.set(str(text).replace('\n',' ')[:96])
    def finish(self):
        if self.panel is not None:
            self.panel.destroy();self.panel=None
        self.started=None;self.mode=None
