# -*- coding: utf-8 -*-
"""Local-only collector for troubleshooting the Zhiying gallery. Python 3.8+."""
import sys
import os
import re
import json
import hashlib
import zipfile
from datetime import datetime
from pathlib import Path

SELF = Path(__file__).resolve()
MIB = 1024 * 1024
MAX_CODE = 14 * MIB
SKIP = re.compile(
    r"^(?:[._].*|venv.*|env|site-packages|__pycache__|lib|scripts_env|"
    r"data|logs?|report[s]?|assets|download[s]?|cache|dist|build|"
    r"backups?.*|bak.*|历史.*|备份.*|旧版.*|prompts?|browser.*|user[ _-]?data.*|"
    r"chrome.*|profiles?.*|sunbrowser.*|adspower.*|node_modules|third_party|vendor|"
    r"runtime|python[0-9.]*|local_settings|credentials?|private|secrets?)$", re.I)
SECRET_FILE = re.compile(
    r"(?:^|[_.-])(?:auth|token|password|passwd|api_?key|credential[s]?|cookie[s]?|"
    r"secrets?|user_?config|local_?settings|accounts?|login|private|backup|bak|prompts?)(?:[_.-]|$)", re.I)
PROJ = re.compile(r"智赢|zhiying|zying|EGallery|PTurn|lblTotal|分类开发|商品红框|下一个商品|下一件商品|下一个产品|下一张商品|下一商品|下一件|开始.{0,6}继续全流程", re.I)
TOPIC = re.compile(
    r"EGallery|PTurn|lblTotal|红框|选中.{0,5}(商品|产品)|商品.{0,5}(卡片|选中|列表|网格|切换)|"
    r"下(?:一个|一件|一张|一行|一页|一项|个|一)(?:产品|商品|卡片)?|全流程|"
    r"gallery|advance[_a-z0-9]*|(?:next|first|select(?:ed)?|current|visible|find|detect|click|scroll|switch)[_a-z0-9]{0,14}(?:item|prod|goods|row|page|card|tile|grid|cell|red|sku)|"
    r"(?:card|grid|red|row|page|goods|product)_(?:rect|box|border|frame|selected|click|index|advance|position|scan)|"
    r"batch_?(?:runner|flow|state|resume)|auto_?(?:run|flow|next|batch)|release_manifest|check_before_test|start_workbench",
    re.I)
SECRET = re.compile(
    r"(?i)(?:password|passwd|api[_-]?key|secret(?:_key)?|token|access[_-]?token|"
    r"refresh[_-]?token|authorization|cookie|client[_-]?secret|session[_-]?id|密码|密钥)"
    r"""['"]?\s*[:=]\s*(?:[rubf]{0,2})?['"][^'"\n]+['"]|"""
    r"\bbearer\s+[a-zA-Z0-9_.-]{8,}|"
    r"-----BEGIN [^-]{0,12}PRIVATE KEY-----|(?:sk-|AKIA)[A-Za-z0-9_-]{16,}|"
    r"https?://[^/\s@]+:[^/\s@]+@|[?&](?:token|key|password|sign|access_token)=[A-Za-z0-9_-]{5,}")
EXCLUDE = re.compile(r"(?:prompt|dialog_url|conversation|browser|cookie|secre|credential|password|passwd|auth|api[_-]?key|token|keywor|title|description|bullet|message_text|raw|clipboard|image_url|caption|copy_text|payload|account|profile|login|content|html|text|user|email|url|path|base64|标题|文案内容|关键词|账号|原文|提示词|链接|密码)",re.I)
META = re.compile(r"(?:gallery|grid|card|row|col|rect|coord|bound|navig|select|active|first|current|last|next|target|product|item|goods|sku|pid|page|red|box|filter_count|scroll|step|stage|action|result|ok|state|status|error|reason|fail|code|done|submit|saved|confirm|complete|phase|count|total|view|visible|image_done|copy_done|height|width|number|index|attempt|retry|version|time|batch|left|right|top|bottom|^[xywh]$|^id$|商品|红框|下一|数量|状态|结果|选中|定位|失败|页码)", re.I)
REPORT = re.compile(r"(?:auto|next|nav|grid|gallery|batch|full|flow|runner|run|workbench|card|queue|product|resume|progress|checkpoint|roll|step|scroll|status|diagnos|error|latest|result|version|全流程|自动|商品|报告|进度|日志|列表|识别)", re.I)
def plain(p):
    # Ignore Windows junctions and symlinks, including individual files.
    try:
        return not p.is_symlink() and not (getattr(p.lstat(), "st_file_attributes", 0) & 0x400)
    except OSError:
        return False

def walk(root, reports=False):
    for parent, subdirs, files in os.walk(str(root), followlinks=False):
        d = Path(parent)
        depth = len(d.relative_to(root).parts)
        candidates = [n for n in subdirs if not SECRET_FILE.search(n) and plain(d / n)]
        if reports:
            subdirs[:] = sorted(n for n in candidates if depth < 3 and not n.startswith((".", "_"))
                                and (REPORT.search(n) or n.lower() in ("reports","logs","diagnostics"))
                                and not EXCLUDE.search(n))
        else:
            subdirs[:] = sorted(n for n in candidates if depth < 6 and not SKIP.match(n))
        for n in sorted(files):
            p = d / n
            if plain(p) and not SECRET_FILE.search(n):
                yield p

def decode(raw):
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return ""

def matches(root):
    return (any((root/n).is_file() for n in
                ("start_workbench.bat", "check_before_test.bat", "release_manifest.json", "zhiying_workbench.py", "workbench.py"))
            or bool(re.search("zhiying|智赢", root.name, re.I)) and (root/'data').is_dir())

def project_sources(root):
    entries, skipped, manifest = {}, [], []
    total = 0
    for f in walk(root):
        if f == SELF or f.name in ("collect_zhiying.py", "run_collect.bat"):
            continue
        name = f.relative_to(root).as_posix()
        is_manifest = f.name.lower() == "release_manifest.json"
        if not is_manifest and f.suffix.lower() not in (".py",".pyw"):
            continue
        if f.stat().st_size > 4*MIB:
            skipped.append(name)
            continue
        raw = f.read_bytes()
        s = decode(raw)
        if not s:
            continue
        if is_manifest:
            try:
                json.loads(s)
            except ValueError:
                skipped.append(name)
                continue
            if re.search(r'(?i)"(?:token|cookie|password|authorization|api_key|session_id|account|secret)"\s*:',s):
                skipped.append(name)
                continue
        elif not (TOPIC.search(s) or TOPIC.search(f.stem)
                  or (PROJ.search(s) and re.search("workbench|main|launcher|task02|task_02|auto|resume|batch|flow|nav|grid|list|state|engine|check|verify", f.stem, re.I))):
            continue
        if SECRET.search(s):
            skipped.append(name)
            continue
        if total + len(raw)>MAX_CODE:
            raise ValueError("相关源码过大。请确认选择的是工作台自己的目录。")
        total += len(raw)
        entries["source/"+name] = raw
        if is_manifest:
            manifest.append(name)
    return entries, skipped, manifest

def safe_value(x, key="", depth=0):
    if depth > 9 or EXCLUDE.search(key):
        return None
    if isinstance(x,dict):
        out = {}
        for k,v in list(x.items())[-250:]:
            if not isinstance(k,str) or not re.fullmatch(r"[\w. -]{1,65}",k) or EXCLUDE.search(k):
                continue
            if not (META.search(k) or re.fullmatch(r"\d{1,14}",k) or k.lower() in ("image","copy","images","events","history","trace","details","records","items","tasks","steps","data","info","children","progress","navigation")):
                continue
            val = safe_value(v,k,depth+1)
            if val is not None:
                out[k] = val
        return out or None
    if isinstance(x,list):
        values = [safe_value(t,key,depth+1) for t in x[-25:]]
        return [t for t in values if t is not None] or None
    if not META.search(key):
        return None
    if isinstance(x,(int,float,bool)):
        return x
    if isinstance(x,str) and len(x)<=150 and not SECRET.search(x):
        if re.fullmatch(r"[\w .,:，。；、()（）【】\[\]！!？?\-]{1,150}",x):
            if re.search(r"error|state|reason|action|status|code|phase|step|stage|result|fail|错误|失败|状态|原因",key,re.I):
                if re.fullmatch(r"[a-zA-Z_][\w. -]{0,55}",x) or TOPIC.search(x) or PROJ.search(x):
                    return x
            if re.fullmatch(r"(?:[vV])?[\d.:, \-]{1,26}",x):
                return x
    return None

def collect_reports(root):
    files = []
    for n in ("data","reports"):
        base = root/n
        if not (base.is_dir() and plain(base)):
            continue
        for f in walk(base,True):
            if (f.suffix.lower() == ".json" and REPORT.search(f.stem)
                and not EXCLUDE.search(f.name) and not re.search("settings|config|prompt|doubao|amazon|clipboard|login|account", f.name,re.I)
                and f.stat().st_size < 4*MIB):
                files.append(f)
    out = {}
    for f in sorted(files,key=lambda p:p.stat().st_mtime, reverse=True)[:45]:
        try:
            x = safe_value(json.loads(decode(f.read_bytes())))
            if x and len(json.dumps(x))<450000:
                out[f.relative_to(root).as_posix()] = x
        except (OSError,ValueError,RecursionError):
            continue
        if len(out)>=14:
            break
    return out

def prepare(root):
    if not matches(root):
        raise ValueError("这里没有找到工作台。请选择平时双击启动程序的文件夹。")
    entries, skipped, manifest = project_sources(root)
    if not any(k.endswith((".py",".pyw")) for k in entries):
        raise ValueError("找不到相关 Python 源码，没有生成压缩包。请检查工作台目录。")
    reports = collect_reports(root)
    notice = {"type":"local_gallery_diagnostic", "source_files":{k:hashlib.sha256(v).hexdigest() for k,v in entries.items()},
              "omitted_files":skipped, "manifest":manifest, "report_count":len(reports)}
    entries['summary.json'] = json.dumps(notice, indent=2, ensure_ascii=False).encode('utf8')
    if reports:
        entries['navigation_status.json'] = json.dumps(reports, indent=2, ensure_ascii=False).encode('utf8')
    return entries, notice

def save(folder, entries):
    out = folder/("zhiying_support_"+datetime.now().strftime("%Y%m%d_%H%M%S_%f")+".zip")
    with out.open('xb') as stream:
        with zipfile.ZipFile(stream,'w',zipfile.ZIP_DEFLATED) as z:
            for name,data in entries.items():
                z.writestr(name,data)
    with zipfile.ZipFile(out) as z:
        if z.testzip() or set(z.namelist()) != set(entries):
            raise ValueError("压缩包未通过完整性检查，请勿发送。")
    return out

def main():
    import tkinter as tk
    from tkinter import filedialog, messagebox
    parent = tk.Tk()
    parent.withdraw()
    parent.attributes("-topmost",True)
    title="智赢 · 打包切换商品所需的文件"
    try:
        root = SELF.parent
        if not matches(root):
            chosen = filedialog.askdirectory(title="选中平时启动智赢工作台的文件夹，再点选择文件夹",parent=parent,mustexist=True)
            if not chosen:
                return
            root = Path(chosen).resolve()
        if not matches(root):
            raise ValueError("没有找到工作台。请选择包含 start_workbench.bat 的程序文件夹，不能只选 data 文件夹。")
        entries, info = prepare(root)
        names = list(info["source_files"])
        details = "\n".join(n[7:] for n in names[:10]) + ("\n……" if len(names)>10 else "")
        if not messagebox.askokcancel(title,
            "已选文件夹\n"+str(root)+"\n\n将打包 %d 个程序或版本文件，另有 %d 份报告的部分状态字段。\n"%(len(names),info['report_count'])+
            details+"\n\n可能包含商品编号。不会上传，不改原文件，不含截图。\n发送前请自行检查压缩包有无私密内容。\n\n点击确定，在本工具旁生成 ZIP。",parent=parent):
            return
        path = save(SELF.parent,entries)
        messagebox.showinfo(title,"已生成\n"+str(path)+"\n\n请检查文件内容。确认后把这个 ZIP 发到原聊天。",parent=parent)
        if sys.platform=='win32':
            os.startfile(str(path.parent))
    except Exception as e:
        messagebox.showerror(title,str(e),parent=parent)
    finally:
        parent.destroy()

if __name__ == '__main__':
    main()
