import os, sys, subprocess, threading, queue
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from core import ROOT, DATA, DEFAULT, read_config, write_json

class App:
    def __init__(self, root):
        self.root=root; root.title('智赢跨境 · 基础路径设置 V0.12'); root.geometry('880x610'); root.minsize(760,500)
        self.q=queue.Queue(); self.busy=False
        try: cfg=read_config()
        except Exception as e:
            messagebox.showwarning('配置读取失败',str(e)+'\n暂用默认配置，保存后将覆盖原配置。'); cfg=DEFAULT.copy()
        self.vars={k:tk.StringVar(value=v) for k,v in cfg.items()}
        f=ttk.Frame(root,padding=16); f.pack(fill='both',expand=True); f.columnconfigure(1,weight=1); f.rowconfigure(10,weight=1)
        ttk.Label(f,text='任务01 · 软件初始化',font=('Microsoft YaHei UI',16,'bold')).grid(row=0,column=0,columnspan=3,sticky='w',pady=(0,12))
        for i,(k,label) in enumerate([('exe','智赢 EXE（首次可留空）'),('hint','初次识别关键字'),('image_ai','修图平台'),('copy_ai','文案平台'),('download','浏览器下载目录'),('output','图片归档目录')],1):
            ttk.Label(f,text=label).grid(row=i,column=0,sticky='w',pady=4,padx=(0,10))
            if k.endswith('_ai'): w=ttk.Combobox(f,textvariable=self.vars[k],values=['豆包','ChatGPT'],state='readonly')
            else: w=ttk.Entry(f,textvariable=self.vars[k])
            w.grid(row=i,column=1,sticky='ew',pady=4)
            if k in ('exe','download','output'): ttk.Button(f,text='浏览',command=lambda key=k:self.pick(key)).grid(row=i,column=2,padx=(8,0))
        ttk.Label(f,text='首次请打开智赢跨境并登录。程序可按窗口识别真实 EXE；后续自动按该路径检测及启动。',wraplength=750).grid(row=7,column=0,columnspan=3,sticky='w',pady=8)
        bar=ttk.Frame(f); bar.grid(row=8,column=0,columnspan=3,sticky='ew',pady=6)
        self.open_ai=tk.BooleanVar(value=True)
        ttk.Checkbutton(f,text='初始化后打开 AI 网页（使用 AI / 浏览器设置，不自动切换浏览器）',variable=self.open_ai).grid(row=11,column=0,columnspan=3,sticky='w',pady=(8,0))
        self.buttons=[]
        for text,cmd in [('保存配置',self.save),('开始初始化',lambda:self.run('init' if self.open_ai.get() else 'init-local')),('只读控件检测',lambda:self.run('scan')),('打开提示词目录',lambda:self.open_dir(ROOT/'prompts')),('打开报告目录',lambda:self.open_dir(DATA))]:
            b=ttk.Button(bar,text=text,command=cmd); b.pack(side='left',padx=(0,6)); self.buttons.append(b)
        self.status=tk.StringVar(value='等待初始化 · 不操作商品、不自动提交')
        ttk.Label(f,textvariable=self.status).grid(row=9,column=0,columnspan=3,sticky='w',pady=(8,4))
        logframe=ttk.Frame(f); logframe.grid(row=10,column=0,columnspan=3,sticky='nsew'); logframe.columnconfigure(0,weight=1); logframe.rowconfigure(0,weight=1)
        self.log=tk.Text(logframe,height=12,wrap='word',state='disabled'); self.log.grid(row=0,column=0,sticky='nsew'); s=ttk.Scrollbar(logframe,command=self.log.yview); s.grid(row=0,column=1,sticky='ns'); self.log.configure(yscrollcommand=s.set)
        self.add('初始化读取总控的 AI / 浏览器设置。取消下方勾选可只检查本地环境。报告：data/initialization_result.json；网页加载及登录状态仍需确认。')
        root.after(150,self.poll)
    def add(self,t):
        self.log.configure(state='normal'); self.log.insert('end',t+'\n'); self.log.see('end'); self.log.configure(state='disabled')
    def pick(self,key):
        if self.busy:return
        value=filedialog.askopenfilename(filetypes=[('Windows 程序','*.exe')]) if key=='exe' else filedialog.askdirectory()
        if value:self.vars[key].set(value)
    def save(self):
        try: write_json(DATA/'config.json',{k:v.get().strip() for k,v in self.vars.items()}); self.add('配置已保存。'); return True
        except Exception as e: messagebox.showerror('保存失败',str(e)); return False
    def open_dir(self,path):
        try: path.mkdir(parents=True,exist_ok=True); os.startfile(str(path))
        except Exception as e: messagebox.showerror('打开失败',str(e))
    def run(self,action):
        if self.busy or not self.save(): return
        self.busy=True
        for b in self.buttons:b.configure(state='disabled')
        self.status.set('正在初始化…' if action in ('init','init-local') else '正在读取智赢控件…')
        self.add('开始：'+action)
        def work():
            try:
                p=subprocess.run([sys.executable,str(ROOT/'worker.py'),action],cwd=ROOT,capture_output=True,encoding='utf-8',errors='replace',timeout=240,env={**os.environ,'PYTHONIOENCODING':'utf-8'},creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                self.q.put((p.returncode,p.stdout+'\n'+p.stderr))
            except subprocess.TimeoutExpired:
                if action in ('init','init-local'):
                    try:
                        import json
                        from datetime import datetime,timezone
                        path=DATA/'initialization_result.json';r=json.loads(path.read_text(encoding='utf-8'))
                        if r.get('status')=='running':
                            r.update(status='watchdog_timeout',timeout_seconds=240,finished_at=datetime.now(timezone.utc).isoformat());write_json(path,r)
                    except Exception:pass
                self.q.put((1,'检测超时，已停止本次自动化操作，未重启智赢或浏览器。请查看报告。'))
            except Exception as e:self.q.put((1,str(e)))
        threading.Thread(target=work,daemon=True).start()
    def poll(self):
        try:
            code, text=self.q.get_nowait(); self.add(text.strip()); self.busy=False
            for b in self.buttons:b.configure(state='normal')
            self.status.set('检查结束 · 请查看日志' if code==0 else '检查未通过 · 请查看日志')
            try:self.vars['exe'].set(read_config()['exe'])
            except Exception:pass
        except queue.Empty:pass
        self.root.after(150,self.poll)

if __name__=='__main__':
    root=tk.Tk(); App(root); root.mainloop()
