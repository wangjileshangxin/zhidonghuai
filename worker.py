import sys, os, time, subprocess, json
from datetime import datetime, timezone
from uuid import uuid4
from pathlib import Path
from core import DATA, ROOT, choose_windows, prepare, read_config, write_json
from adaptive_wait import pause

def windows():
    import psutil
    from pywinauto import Desktop
    own={os.getpid(),os.getppid()}
    out=[]
    for w in Desktop(backend='win32').windows():
        try:
            pid=w.process_id(); title=w.window_text().strip()
            if pid in own or not title or not w.is_visible() or '任务01' in title: continue
            try: exe=psutil.Process(pid).exe()
            except (psutil.Error,OSError): exe=''
            out.append(dict(title=title, pid=pid, hwnd=int(w.handle), exe=exe))
        except Exception: continue
    return out

def locate(cfg, launch=False):
    found=choose_windows(windows(), cfg['exe'],cfg['hint'])
    if not found and launch and cfg['exe']:
        path=Path(cfg['exe'])
        if not path.is_file() or path.suffix.lower()!='.exe': raise ValueError('智赢跨境 EXE 路径无效')
        subprocess.Popen([str(path)],cwd=str(path.parent))
        until=time.monotonic()+60; attempt=0
        while time.monotonic()<until:
            found=choose_windows(windows(),cfg['exe'],cfg['hint'])
            if found: break
            if not pause(until,attempt):break
            attempt+=1
    if not found: raise RuntimeError('未发现匹配的智赢窗口。请先打开智赢，或选择真实 EXE 路径；若使用启动器，请清空路径后重新检测。')
    if not cfg['exe']:
        paths={w['exe'] for w in found}
        if len(paths)!=1 or not next(iter(paths)): raise RuntimeError('窗口匹配不唯一或无法读取进程路径，请手动指定智赢 EXE。')
        cfg['exe']=next(iter(paths)); write_json(DATA/'config.json',cfg)
    return found

def scan(found):
    from pywinauto import Desktop
    report=[]
    for item in found[:8]:
        entry={'title':item['title'],'pid':item['pid'],'backends':{}}
        for backend in ('uia','win32'):
            try:
                root=Desktop(backend=backend).window(handle=item['hwnd']).wrapper_object()
                nodes=[]; stack=[(root,0)]; errors=0
                while stack and len(nodes)<800:
                    node,depth=stack.pop(); info=node.element_info
                    def attr(k):
                        try: return str(getattr(info,k,''))[:160]
                        except Exception: return ''
                    typ=attr('control_type'); cls=attr('class_name')
                    # Editable controls: do not read values or their accessible names.
                    name='' if any(x in (typ+' '+cls).lower() for x in ('edit','password','textbox','richedit','combobox')) else attr('name')
                    nodes.append({'depth':depth,'type':typ,'class':cls,'automation_id':attr('automation_id'),'name':name,'control_id':attr('control_id')})
                    if depth<12:
                        try: stack.extend((x,depth+1) for x in reversed(node.children()[:200]))
                        except Exception: errors+=1
                entry['backends'][backend]={'nodes':nodes,'truncated':bool(stack),'child_errors':errors}
            except Exception as e: entry['backends'][backend]={'error':str(e)}
        report.append(entry)
    path=DATA/'controls.json'; write_json(path,report)
    return str(path),sum(len(b.get('nodes',[])) for e in report for b in e['backends'].values())

def initialize(cfg, root=ROOT, open_pages=True, prepare_local=None, locate_local=None):
    """One initialization route for all browsers; never silently fall back."""
    from task04a import load_ai_settings, request_pages
    from task04_browser import load_browser, LABELS
    root=Path(root); data=root/'data'; report_path=data/'initialization_result.json'
    now=lambda:datetime.now(timezone.utc).isoformat()
    report={'version':'V0.12','run_id':uuid4().hex[:12],'status':'running','phase':'settings','started_at':now(),'open_pages':bool(open_pages),'local_ready':False,'browser_requests':[],'page_verified':False,'login_verified':False,'remote_submitted':False,'erp_modified':False}
    def publish():write_json(report_path,report)
    publish()
    try:
        if open_pages:
            for name in ('task04_browser_settings.json','task04_ai_settings.json'):
                if not (data/name).is_file():raise ValueError('缺少 AI / 浏览器设置，请先在总控保存设置：'+name)
            browser=load_browser(root); ai=load_ai_settings(root)
            report.update(browser_selection=browser,ai_settings=ai)
            print('指定浏览器：'+LABELS[browser['browser']]+('；EXE：'+browser['exe'] if browser['exe'] else '；自动识别'),flush=True)
        report['phase']='local';publish()
        count=(prepare_local or prepare)(cfg,root)
        print(f'本地目录、两份提示词、SQLite 检查通过；历史任务 {count} 条。',flush=True)
        found=(locate_local or locate)(cfg,launch=True)
        for w in found:print('发现智赢窗口：'+w['title'],flush=True)
        print('智赢登录状态：未验证（窗口存在不代表已登录）。',flush=True)
        report['local_ready']=True
        if open_pages:
            report['phase']='browser';publish()
            results=request_pages(ai,browser_cfg=browser);report['browser_requests']=results
            for item in results:
                print(item['platform']+'：'+('已向指定浏览器发出打开请求' if item['requested'] else '打开请求失败：'+item.get('error','未返回成功'))+'；网页加载与登录状态未验证。',flush=True)
            if not results or not all(x['requested'] for x in results):raise RuntimeError('指定浏览器打开请求未全部成功；不会自动切换至其他浏览器。请检查目标浏览器设置或已打开的 AdsPower 环境。')
            report['status']='browser_requested'
        else:
            report['status']='local_ready';print('本次仅初始化本地环境，不打开任何 AI 网页。',flush=True)
        report['phase']='done'
        print('初始化检查结束。未点击商品、未修改资料、未向 AI 提交任务。',flush=True)
        return report
    except Exception as e:
        report.update(status='stopped',error=str(e));raise
    finally:
        report['finished_at']=now();publish()


def main():
    if os.name!='nt': raise RuntimeError('此模块需要 Windows')
    cfg=read_config(); action=sys.argv[1]
    if action in ('init','init-local'):
        initialize(cfg,open_pages=action=='init')
    elif action=='scan':
        found=locate(cfg); path,count=scan(found)
        print(f'控件诊断已保存：{path}\n共记录 {count} 个控件（两个后端可能重复）。',flush=True)
        if count<3: print('控件数量过少，可能需要其他识别方式。',flush=True)
        print('报告可能含商品名称或窗口标题，发送前请检查。',flush=True)
    else: raise ValueError('未知操作')

if __name__=='__main__':
    try: main()
    except Exception as e: print('失败：'+str(e),flush=True); sys.exit(1)
