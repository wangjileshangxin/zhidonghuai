"""Local persistent page-opening settings. No AI submission."""
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from task04a import ROOT, load_ai_settings, save_ai_settings, request_pages
from task04_browser import LABELS, EXES, load_browser, save_browser, resolve_browser


def main():
    win=tk.Tk(); win.title('智赢跨境 · 任务04 AI平台设置'); win.resizable(False,False)
    try: cfg=load_ai_settings()
    except Exception as e:
        messagebox.showwarning('设置读取失败',str(e),parent=win)
        cfg={'mode':'doubao','primary':'豆包'}
    mode=tk.StringVar(value=cfg['mode']); primary=tk.StringVar(value=cfg['primary'])
    frame=ttk.Frame(win,padding=20); frame.pack(fill='both',expand=True)
    ttk.Label(frame,text='AI 网页打开设置',font=('Microsoft YaHei UI',16,'bold')).pack(anchor='w',pady=(0,12))
    for value,label in [('doubao','仅打开豆包（默认）'),('chatgpt','仅打开 ChatGPT'),('both','同时打开豆包和 ChatGPT')]:
        ttk.Radiobutton(frame,text=label,variable=mode,value=value,command=lambda: sync()).pack(anchor='w',pady=4)
    row=ttk.Frame(frame); row.pack(fill='x',pady=12)
    ttk.Label(row,text='主修图平台：').pack(side='left')
    combo=ttk.Combobox(row,textvariable=primary,values=['豆包','ChatGPT'],state='readonly',width=15); combo.pack(side='left')
    def sync():
        if mode.get()=='both': combo.configure(state='readonly')
        else:
            primary.set('豆包' if mode.get()=='doubao' else 'ChatGPT'); combo.configure(state='disabled')
    sync()
    try: bc=load_browser(ROOT)
    except Exception as e:
        messagebox.showwarning('浏览器设置读取失败',str(e),parent=win)
        bc={'browser':'edge','exe':''}
    reverse={v:k for k,v in LABELS.items()}
    browser=tk.StringVar(value=LABELS[bc['browser']]); exe=tk.StringVar(value=bc['exe'])
    ttk.Separator(frame).pack(fill='x',pady=5)
    ttk.Label(frame,text='指定浏览器',font=('Microsoft YaHei UI',12,'bold')).pack(anchor='w',pady=4)
    bcombo=ttk.Combobox(frame,textvariable=browser,values=list(LABELS.values()),state='readonly',width=42); bcombo.pack(anchor='w')
    ttk.Label(frame,text='浏览器 EXE 路径（留空自动识别）：').pack(anchor='w',pady=(8,2))
    brow=ttk.Frame(frame); brow.pack(fill='x')
    ent=ttk.Entry(brow,textvariable=exe,width=43); ent.pack(side='left',fill='x',expand=True)
    def browse():
        p=filedialog.askopenfilename(parent=win,title='选择浏览器 EXE',filetypes=[('EXE','*.exe')])
        if p: exe.set(p)
    bb=ttk.Button(brow,text='浏览…',command=browse); bb.pack(side='left',padx=(5,0))
    def browser_sync(event=None):
        if event is not None:
            import json
            key=reverse[browser.get()]
            saved=ROOT/'data'/('browser_previous_'+key+'.json')
            try:
                selected=load_browser(ROOT)
                cached=selected if selected['browser']==key else json.loads(saved.read_text(encoding='utf-8'))
                exe.set(cached['exe'] if cached['browser']==key else '')
            except (OSError,ValueError,KeyError,TypeError):exe.set('')
        enabled=reverse[browser.get()]!='default'
        ent.configure(state='normal' if enabled else 'disabled'); bb.configure(state='normal' if enabled else 'disabled')
    bcombo.bind('<<ComboboxSelected>>',browser_sync); browser_sync()
    ttk.Label(frame,text='同时打开时仅建立主平台的修图任务，不会重复处理。\n保存后，工作台自动使用设置，无需再次选择。\nAdsPower：先打开唯一目标 SunBrowser 环境；留空识别 sunbrowser.exe，识别不到时指定真实内核 EXE。不会直接启动内核。\nEdge：打开两个窗口，分别选中固定修图和文案对话，首次保存后关闭工作台，运行 pair_zy.bat 配对扩展。',justify='left',wraplength=400).pack(anchor='w',pady=(0,12))
    status=tk.StringVar(value='尚未修改设置。')
    def save(open_now=False):
        try:
            bc=save_browser(ROOT,{'browser':reverse[browser.get()],'exe':exe.get()})
            cfg=save_ai_settings(ROOT,{'mode':mode.get(),'primary':primary.get()})
            if open_now:
                from fixed_dialogs import load
                if load(ROOT):
                    status.set('固定对话模式：请保留两个原豆包对话标签，不会打开新的对话。')
                    return
                results=request_pages(cfg,browser_cfg=bc)
                status.set('；'.join(x['platform']+(' 已请求打开' if x['requested'] else ' 打开请求失败') for x in results))
            else: status.set('设置已保存：'+browser.get()+'；下次运行自动生效。')
        except Exception as e: messagebox.showerror('操作失败',str(e),parent=win)
    buttons=ttk.Frame(frame); buttons.pack(fill='x')
    ttk.Button(buttons,text='保存设置',command=save).pack(side='left',padx=(0,8))
    ttk.Button(buttons,text='保存并打开网页',command=lambda:save(True)).pack(side='left')
    ttk.Label(frame,textvariable=status,wraplength=400).pack(anchor='w',pady=(12,0))
    win.mainloop()

if __name__=='__main__': main()
