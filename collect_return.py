# -*- coding: utf-8 -*-
"""Collect only the source modules for investigating image return."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import zipfile

HERE = Path(__file__).resolve().parent
FILES = (
    'erp_return.py', 'erp_batch_dialog.py', 'return_handoff.py',
    'image_stage.py', 'erp_submit.py', 'task03_focus.py',
    'task03_capture.py', 'product_steps.py', 'core.py', 'erp_hover.py',
    'draft_flow.py', 'batch_workflow.py', 'workflow_console.py',
    'test_erp_return.py', 'test_erp_batch_dialog_v36.py',
    'test_erp_submit_v35.py', 'test_resume_return_v67.py',
    'test_return_handoff_v34.py', 'test_image_stage.py',
    'test_erp_hover_v55.py', 'release_manifest.json',
)
REQUIRED = {'erp_return.py', 'erp_batch_dialog.py', 'return_handoff.py',
            'image_stage.py', 'erp_submit.py', 'release_manifest.json'}
SECRETS = re.compile(
    r'(?i)(?:password|passwd|api[_-]?key|secret(?:_key)?|access[_-]?token|'
    r'refresh[_-]?token|authorization|cookie|client[_-]?secret|session[_-]?id|密码|密钥)'
    r'''['"]?\s*[:=]\s*(?:[rubf]{0,2})?['"][^'"\n]+['"]|'''
    r'-----BEGIN [^-]{0,12}PRIVATE KEY-----|(?:sk-|AKIA)[A-Za-z0-9_-]{16,}|'
    r'https?://[^/\s@]+:[^/\s@]+@')


def collect(root):
    root = Path(root)
    if not (root / 'start_workbench.bat').is_file():
        raise ValueError('没有找到启动文件。请选择平时双击启动工作台的文件夹。')
    entries, omitted, missing = {}, [], []
    for name in FILES:
        p = root / name
        if p.is_symlink() or not p.is_file():
            missing.append(name)
            continue
        if p.stat().st_size > 4 * 1024 * 1024:
            omitted.append(name)
            continue
        raw = p.read_bytes()
        try:
            data = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            try:
                data = raw.decode('gb18030')
            except UnicodeDecodeError:
                omitted.append(name)
                continue
        if SECRETS.search(data):
            omitted.append(name)
            continue
        entries['source/' + name] = raw
    absent = sorted(REQUIRED - {name[7:] for name in entries})
    if absent:
        raise ValueError('以下重要文件未能打包：\n' + '\n'.join(absent) +
                         '\n请确认选择正确的程序文件夹。')
    manifest = json.loads(entries['source/release_manifest.json'].decode('utf-8-sig'))
    expected = manifest.get('files', {})
    checks = {key[7:]: {'sha256': hashlib.sha256(value).hexdigest(),
                         'matches_manifest': expected.get(key[7:]) == hashlib.sha256(value).hexdigest()}
              for key, value in entries.items() if key != 'source/release_manifest.json'}
    summary = {'version': manifest.get('version'), 'files': checks,
               'missing': missing, 'omitted': omitted}
    entries['summary.json'] = json.dumps(summary, ensure_ascii=False, indent=2).encode('utf8')
    return entries, summary


def save(folder, entries):
    out = Path(folder) / ('zhiying_return_support_' +
                          datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '.zip')
    with out.open('xb') as stream:
        with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as z:
            for name, raw in entries.items():
                z.writestr(name, raw)
    with zipfile.ZipFile(out) as z:
        if z.testzip() or set(z.namelist()) != set(entries):
            raise ValueError('压缩包完整性检查失败，请勿发送。')
    return out


def main():
    import tkinter as tk
    from tkinter import filedialog, messagebox
    ui = tk.Tk()
    ui.withdraw()
    ui.attributes('-topmost', True)
    title = '智赢图片导入问题 · 打包程序文件'
    try:
        root = HERE
        if not (root / 'start_workbench.bat').is_file():
            selected = filedialog.askdirectory(
                title='选择平时启动智赢工作台的文件夹', parent=ui, mustexist=True)
            if not selected:
                return
            root = Path(selected)
        entries, summary = collect(root)
        mismatched = [name for name, item in summary['files'].items() if not item['matches_manifest']]
        note = ('\n有 %s 个文件与版本清单不同。' % len(mismatched)) if mismatched else ''
        if not messagebox.askokcancel(title,
                '已选文件夹\n' + str(root) + '\n\n将打包 %s 个图片导入相关程序文件。' %
                (len(entries)-1) + note +
                '\n不读取 data、浏览器资料或下载的图片。不会自动上传，不修改原程序。'
                '\n\n点击确定后会在本工具旁生成 ZIP。发送前请检查文件内容。', parent=ui):
            return
        result = save(HERE, entries)
        messagebox.showinfo(title, '已生成\n' + str(result) +
                            '\n\n请检查文件后，把 ZIP 发回当前聊天。', parent=ui)
        if sys.platform == 'win32':
            os.startfile(str(HERE))
    except Exception as exc:
        messagebox.showerror(title, str(exc), parent=ui)
    finally:
        ui.destroy()


if __name__ == '__main__':
    main()
