"""Preserve the ERP's actual OLE file-copy clipboard, or rebuild via Windows Shell.
No image conversion, no file-picker interaction, no additional paste action.
"""
from pathlib import Path
import time
from task04a import read,digest
from image_stage import require
from batch_paste import matching_paths

def verified_source_sequence(ctx):
    """Bind the clipboard report to the exact immutable prepared job."""
    data=ctx['root']/'data'
    copy=read(data/'task03abc_result.json');saved=read(data/'task03e_result.json');prep=read(data/'task04a_result.json')
    from task03e import verified_copy
    require(verified_copy(copy),'缺少与本批对应的智赢原始复制记录。')
    require(copy.get('product_id')==ctx['product_id'] and copy.get('clipboard_file_count')==ctx['count'],'原复制记录不是本批。')
    require(saved.get('status')=='originals_saved' and saved.get('product_id')==ctx['product_id'] and saved.get('count')==ctx['count'] and saved.get('files')==ctx['files'],'归档记录不是本批。')
    require(Path(saved['folder']).resolve()==Path(prep['source_folder']).resolve() and Path(prep['job_folder']).resolve()==ctx['job'].resolve(),'原始副本归档路径不是本批。')
    require(saved.get('clipboard_still_same') is True,'归档后原剪贴板已变更。')
    return copy['clipboard_sequence_final']

def source_files_match(paths,files):
    """Use size and SHA-256, in exact order; no assumption based on filenames."""
    if not isinstance(paths,(list,tuple)) or len(paths)!=len(files):return False
    try:
        for p,f in zip(paths,files):
            p=Path(p)
            if not p.is_absolute() or p.is_symlink() or not p.is_file() or p.stat().st_size!=f['bytes'] or digest(p)!=f['sha256']:return False
        return True
    except (OSError,TypeError,ValueError,KeyError):return False

def read_file_clipboard(a):
    """Read the exact Windows file list and advertised formats without writing."""
    a.guard();cb=a.cb;con=a.con
    deadline=time.monotonic()+2
    while True:
        a.guard()
        try:cb.OpenClipboard();break
        except Exception:
            if time.monotonic()>=deadline:raise RuntimeError('剪贴板读取被占用。')
            time.sleep(.08)
    try:
        before=a.sequence()
        require(cb.IsClipboardFormatAvailable(con.CF_HDROP),'剪贴板没有文件列表格式。')
        paths=cb.GetClipboardData(con.CF_HDROP)
        require(isinstance(paths,(tuple,list)),'剪贴板文件列表无效。')
        formats=[];fmt=0
        for _ in range(256):
            fmt=cb.EnumClipboardFormats(fmt)
            if not fmt:break
            if fmt==con.CF_HDROP:name='CF_HDROP'
            else:
                try:name=cb.GetClipboardFormatName(fmt)
                except Exception:name='format_'+str(fmt)
            formats.append(str(name))
        # Shell OLE can have no owner HWND. PID is diagnostic only here:
        # sequence, ordered paths and file hashes are verified independently.
        try:
            owner=cb.GetClipboardOwner()
            pid=a.wp.GetWindowThreadProcessId(owner)[1] if owner else None
        except Exception:
            pid=None
    finally:cb.CloseClipboard()
    a.guard();after=a.sequence()
    require(after==before,'读取期间剪贴板发生变化。')
    return {'sequence':after,'paths':tuple(paths),'formats':formats,'owner_pid':pid}

def shell_file_copy(paths, *, shell=None, com=None, ole=None):
    """Get the filesystem folder's native IDataObject and materialize it.
    This is the normal Shell file clipboard representation, not hand-built
    CF_HDROP or a raster bitmap. No Explorer or web page is opened.
    """
    ps=[Path(p) for p in paths]
    require(ps and len(set(ps))==len(ps) and all(p.is_absolute() and p.is_file() and not p.is_symlink() and p.parent==ps[0].parent for p in ps),'本批文件必须在同一已核实归档目录。')
    if ole is None:
        import ctypes
        ole=ctypes.windll.ole32
        ole.OleInitialize.argtypes=[ctypes.c_void_p];ole.OleInitialize.restype=ctypes.c_int32
        ole.OleUninitialize.argtypes=[];ole.OleUninitialize.restype=None
    require(ole.OleInitialize(None)>=0,'无法初始化 Windows OLE 文件剪贴板。')
    folder=obj=None
    try:
        if shell is None:
            from win32com.shell import shell
        if com is None:
            import pythoncom as com
        parent,_=shell.SHParseDisplayName(str(ps[0].parent),0)
        folder=shell.SHGetDesktopFolder().BindToObject(parent,None,shell.IID_IShellFolder)
        children=[]
        for p in ps:
            _,child,_=folder.ParseDisplayName(0,None,p.name,0)
            require(len(child)==1,'Shell 文件子项身份异常。')
            children.append(child)
        _,obj=folder.GetUIObjectOf(0,tuple(children),com.IID_IDataObject)
        require(obj is not None,'Windows Shell 未返回文件数据对象。')
        com.OleSetClipboard(obj)
        com.OleFlushClipboard()
        # Release COM wrappers before balancing the OLE initialization.
    finally:
        obj=folder=None
        ole.OleUninitialize()

def copy_on_sta(paths):
    """UI automation can initialize its main thread as MTA; OLE needs STA.
    Wait for the worker to finish fully before any paste/clipboard checks.
    """
    from threading import Thread
    errors=[]
    def run():
        try:shell_file_copy(paths)
        except Exception as e:errors.append(e)
    t=Thread(target=run,name='native-file-clipboard-STA')
    t.start();t.join()
    if errors:raise errors[0]

def prepare(a,ctx,paths,*,force_shell=False):
    """Select the clipboard carrier BEFORE the one and only Ctrl+V."""
    require(source_files_match(paths,ctx['files']),'待粘贴的归档文件与本批原图不一致。')
    reason=''
    try:
        if force_shell:raise ValueError('原剪贴板粘贴后一直为空，改用归档文件')
        sequence=verified_source_sequence(ctx)
        require(a.sequence()==sequence,'智赢原剪贴板序号已经变化。')
        snapshot=read_file_clipboard(a)
        require(snapshot['sequence']==sequence and source_files_match(snapshot['paths'],ctx['files']),'智赢原剪贴板路径已失效或图片与归档不一致。')
        require(a.sequence()==sequence,'原剪贴板核对期间发生变化。')
        return {**snapshot,'source':'zhiying_original_ole'}
    except Exception as e:
        # Safe to change carrier only BEFORE any paste has been dispatched.
        reason=str(e)[:200]
    a.guard()
    copy_on_sta(paths)
    a.guard();snapshot=read_file_clipboard(a)
    require(matching_paths(snapshot['paths'],paths) and source_files_match(snapshot['paths'],ctx['files']),'Windows Shell 文件剪贴板与本批原图不一致。')
    require('CF_HDROP' in snapshot['formats'],'Windows Shell 文件剪贴板缺少 CF_HDROP。')
    return {**snapshot,'source':'windows_shell_ole','original_clipboard_reason':reason}
