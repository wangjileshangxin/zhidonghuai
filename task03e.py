"""Save only verified CF_HDROP files from ZYing; no external upload or product writes."""
import hashlib, json, os, re, shutil, sys, tempfile, time, uuid
from pathlib import Path
from datetime import datetime
ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data'


def clipboard_owner(cb):
    # pywin32 may surface a null HWND as error 0. Unknown never proves ERP ownership.
    try:return cb.GetClipboardOwner()
    except Exception as exc:
        if exc.args[:2]==(0,'GetClipboardOwner'):return None
        raise

def verified_copy(r):
    return (r.get('status')=='clipboard_file_count_matched'
            and isinstance(r.get('product_id'),str) and re.fullmatch(r'\d{9}',r['product_id']) is not None
            and type(r.get('clipboard_file_count')) is int and 0<r['clipboard_file_count']<=200
            and r.get('visible_image_candidates')==r['clipboard_file_count']
            and r.get('clipboard_owner_matches') is True
            and type(r.get('clipboard_sequence_final')) is int
            and r.get('clipboard_sequence_before')!=r['clipboard_sequence_final']==r.get('clipboard_sequence_after')
            and any(f.get('id')==15 for f in r.get('clipboard_formats',[])))


def message_matches(title, texts, count):
    return title.strip()=='信息' and any(re.fullmatch(r'成功复制'+str(count)+r'张图片到剪贴板[!！。]?',re.sub(r'\s+','',t)) for t in texts)


def archive(paths, product_id, expected, output):
    from PIL import Image
    if not re.fullmatch(r'\d{9}',product_id): raise ValueError('商品编号不合法')
    if len(paths)!=expected or not 0<expected<=200: raise ValueError('文件数量不一致')
    src=[Path(p) for p in paths]
    if len({os.path.normcase(str(p.resolve())) for p in src})!=expected: raise ValueError('剪贴板存在重复文件路径')
    if any(not p.is_absolute() or not p.is_file() for p in src): raise ValueError('存在不可读取的本地文件')
    base=Path(output)
    if not base.is_absolute(): raise ValueError('归档目录必须为绝对路径')
    parent=base/product_id/'originals'; parent.mkdir(parents=True,exist_ok=True)
    run=datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]
    target=parent/run
    temp=Path(tempfile.mkdtemp(prefix='.partial-',dir=parent))
    items=[]; digests=set()
    exts={'JPEG':'.jpg','PNG':'.png','WEBP':'.webp','BMP':'.bmp','TIFF':'.tif','GIF':'.gif'}
    try:
        for i,p in enumerate(src,1):
            raw=temp/f'{i:02d}.part'
            # Preserve bytes, not a screenshot or re-encoded image.
            before=p.stat()
            if before.st_size>100*1024*1024 or before.st_size<=0: raise ValueError('图片大小异常')
            shutil.copyfile(p,raw)
            after=p.stat()
            if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns) or raw.stat().st_size!=before.st_size: raise ValueError('源文件在读取期间变化')
            with Image.open(raw) as im:
                fmt=im.format; w,h=im.size; im.verify()
            if fmt not in exts: raise ValueError('不支持的图片格式')
            with Image.open(raw) as im: im.load()
            sha=hashlib.sha256(raw.read_bytes()).hexdigest()
            if sha in digests: raise ValueError('存在内容完全重复的原图，未归档')
            digests.add(sha)
            name=f'{i:02d}'+exts[fmt]; raw.rename(temp/name)
            items.append({'index':i,'filename':name,'format':fmt,'width':w,'height':h,'bytes':before.st_size,'sha256':sha})
        manifest={'product_id':product_id,'count':len(items),'files':items,'order':'CF_HDROP list order; visual order not independently verified'}
        (temp/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
        temp.rename(target)
        return target,items
    finally:
        if temp.exists(): shutil.rmtree(temp)


def run(report):
    import ctypes, win32gui as g, win32process as wp, win32clipboard as cb, win32con, psutil
    from core import read_config, norm, write_json
    from task03_start import verified
    out={'stage':'03E','status':'started','product_id':report.get('product_id'),'dialog':'not_checked'}
    DATA.mkdir(exist_ok=True)
    try:
        if not verified_copy(report): raise RuntimeError('复制报告未通过验证')
        detail=json.loads((DATA/'task02f2_result.json').read_text(encoding='utf-8-sig'))
        if not verified(detail) or detail['product_id']!=report['product_id']: raise RuntimeError('商品详情与复制报告不一致')
        cfg=read_config(); exe=cfg['exe']
        def pid(h): return wp.GetWindowThreadProcessId(h)[1] if h else 0
        def tops():
            hs=[]; g.EnumWindows(lambda h,_: hs.append(h) or True,None)
            return [h for h in hs if g.IsWindowVisible(h)]
        roots=[]
        for h in tops():
            if g.GetWindowText(h)!='分销系统': continue
            try:
                if exe and norm(psutil.Process(pid(h)).exe())==norm(exe): roots.append(h)
            except Exception: pass
        if len(roots)!=1: raise RuntimeError('无法唯一识别智赢主窗口')
        root=roots[0]; proc=pid(root)
        # Ensure the currently visible sale detail still belongs to the report.
        from pywinauto import Desktop
        from task02b import attr
        desk=Desktop(backend='win32')
        live=[]; hs=[]
        g.EnumChildWindows(root,lambda h,_:hs.append(h) or True,None)
        for h in hs:
            if not g.IsWindowVisible(h): continue
            try:
                info=desk.window(handle=h).wrapper_object().element_info
                if attr(info,'control_type')=='ZYing.Detail.Sale': live.append(attr(info,'automation_id'))
            except Exception: pass
        if live!=[report['product_id']]: raise RuntimeError('当前商品详情与复制报告不一致')
        seq=ctypes.windll.user32.GetClipboardSequenceNumber; seq.restype=ctypes.c_uint
        expected=report['clipboard_file_count']; old=report['clipboard_sequence_final']
        def paths_now():
            if seq()!=old: raise RuntimeError('剪贴板已变化，请重新运行复制流程')
            for attempt in range(20):
                if attempt:time.sleep(.15)
                try:cb.OpenClipboard()
                except Exception:continue
                try:
                    if seq()!=old:raise RuntimeError('剪贴板已变化，请重新运行复制流程')
                    owner=clipboard_owner(cb)
                    if not owner:continue
                    if pid(owner)!=proc:raise RuntimeError('剪贴板来源已变化')
                    if not cb.IsClipboardFormatAvailable(win32con.CF_HDROP):raise RuntimeError('缺少文件列表格式')
                    paths=cb.GetClipboardData(win32con.CF_HDROP)
                    if not isinstance(paths,(list,tuple)) or len(paths)!=expected:raise RuntimeError('文件数量与报告不符')
                finally:cb.CloseClipboard()
                if seq()!=old:raise RuntimeError('剪贴板读取时变化')
                return paths
            raise RuntimeError('未能读取或核实智赢剪贴板来源，未归档。')
        paths=paths_now()
        dest,items=archive(paths,report['product_id'],expected,cfg['output'])
        out.update(status='originals_saved',folder=str(dest),files=items,count=len(items))
        # Save first: dismissing the dialog could release temporary clipboard files.
        from task03_dialog import close_copy_dialog
        out['dialog_details']={}
        out['dialog']=close_copy_dialog(expected=expected,report=out['dialog_details'])
        out['clipboard_still_same']=seq()==old
        # Optional second location. Only the verified ordered archive feeds AI.
        try:
            from original_mirror import sync
            mirror,new=sync(out,Path(cfg['output']),Path(r'D:\ZYing\image'))
            out['original_mirror']={'ordered_paths':mirror,'added':new,'status':'verified'}
            print('D盘原图核验通过，新增',new,flush=True)
        except Exception as exc:
            out['original_mirror']={'status':'failed','error':str(exc)[:300]}
            print('D盘同步失败，继续使用已校验归档：',exc,flush=True)
        print('已保存原图：' ,dest,flush=True)
        print('提示框：',out['dialog'],flush=True)
    except Exception as e:
        if out['status']!='originals_saved': out['status']='stopped'
        out['error']=str(e); raise
    finally:
        write_json(DATA/'task03e_result.json',out)
    return out

if __name__=='__main__':
    try:
        report=json.loads((DATA/'task03abc_result.json').read_text(encoding='utf-8-sig'))
        run(report)
    except Exception as e: print('停止：',e,flush=True); sys.exit(1)
