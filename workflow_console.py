"""Unified Windows dashboard; remote API calls require explicit single-image confirmation."""
import os, sys, threading, queue, subprocess
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox
from workflow_integrated import ROOT, initialize_files, run, read, STAGES, latest_report
from task04a import load_ai_settings
from task04_browser import load_browser,LABELS
from core import read_config
from product_steps import image_ref,image_request,image_step_ok,copy_request,run_request
from workbench_visibility import VisibleTask,InstanceLock,AlreadyRunning
from prompt_editor import read_rules, read_default_rules, save_rules, validate_rules, install_copy_template_once

def relevant_checkpoint(saved,local):
    if not (isinstance(saved,dict) and saved.get('stage')=='batch_workflow'
            and saved.get('status') in ('running','stopped','operator_stopped')
            and isinstance(saved.get('products'),list) and saved['products']
            and all(isinstance(x,dict) for x in saved['products'])):return False
    local=local if isinstance(local,dict) else {}
    batch_time=saved.get('updated_at') or saved.get('finished_at') or saved.get('started_at')
    local_time=local.get('finished_at') or local.get('started_at')
    if not batch_time:return False
    if not local_time:return True
    from datetime import datetime
    try:return datetime.fromisoformat(batch_time)>=datetime.fromisoformat(local_time)
    except (TypeError,ValueError):return False

def center_dialog(window,owner):
    """Anchor to the workbench monitor, including monitors left of the primary."""
    window.update_idletasks()
    left,top,right,bottom=0,0,owner.winfo_screenwidth(),owner.winfo_screenheight()
    if os.name=='nt':
        try:
            import win32api
            mon=win32api.MonitorFromWindow(owner.winfo_id(),2)
            left,top,right,bottom=win32api.GetMonitorInfo(mon)['Work']
        except Exception:pass
    w=min(window.winfo_reqwidth(),right-left-24);h=min(window.winfo_reqheight(),bottom-top-62)
    x=max(left+8,min(owner.winfo_rootx()+(owner.winfo_width()-w)//2,right-w-12))
    y=max(top+36,min(owner.winfo_rooty()+(owner.winfo_height()-h)//2,bottom-h-12))
    window.geometry(f'{w}x{h}+{x}+{y}')
    window.deiconify();window.lift();window.grab_set()
    window.bind('<Escape>',lambda e:window.destroy())

class App:
    def __init__(self,root):
        self.root=root; self.visible_task=VisibleTask(root); self.busy=False;self.q=queue.Queue();self.buttons=[];self.latest={};self.batch_id=None;initialize_files(ROOT)
        install_copy_template_once(ROOT)
        from fixed_dialogs import initialize_pending
        initialize_pending(ROOT)
        from core import migrate_confirmed_download_dir
        try:migrate_confirmed_download_dir(ROOT/'data'/'config.json')
        except Exception:pass
        # Keep enough room for the controls on high-DPI and short laptop displays.
        sw,sh=root.winfo_screenwidth(),root.winfo_screenheight()
        scale=min(float(root.tk.call('tk','scaling')),max(1.33,min((sw-30)/940,(sh-80)/700)*1.36))
        if scale<float(root.tk.call('tk','scaling')):root.tk.call('tk','scaling',scale)
        ratio=max(1,scale/1.45)
        root.title('智赢跨境 · 自动化工作台 V1.12.57')
        root.geometry(f'{min(sw-20,round(1080*ratio))}x{min(sh-72,round(770*ratio))}')
        root.minsize(min(sw-20,round(940*ratio)),min(sh-72,round(700*ratio)))
        root.configure(bg='#edf2f7');root.protocol('WM_DELETE_WINDOW',self.close)
        style=ttk.Style(root);style.theme_use('clam');style.configure('TButton',font=('Microsoft YaHei UI',10),padding=5);style.configure('TLabel',font=('Microsoft YaHei UI',10));style.configure('Treeview',rowheight=30,font=('Microsoft YaHei UI',10));style.configure('Treeview.Heading',font=('Microsoft YaHei UI',10,'bold'));style.configure('Accent.TButton',background='#1769aa',foreground='white');style.map('Accent.TButton',background=[('active','#12568c')])
        style.configure('Hold.TButton',background='#9c400f',foreground='white',padding=(12,6),font=('Microsoft YaHei UI',10,'bold'))
        style.map('Hold.TButton',background=[('disabled','#998d81'),('active','#75320f')])
        style.configure('Action.TButton',background='white',foreground='#183c57',padding=(10,6))
        top=tk.Frame(root,bg='#16354d',padx=20,pady=10);top.pack(fill='x')
        tk.Label(top,text='智赢跨境  /  自动化工作台',fg='white',bg='#16354d',font=('Microsoft YaHei UI',17,'bold')).pack(side='left')
        tk.Label(top,text='图片与文案连续处理    V1.12.57',fg='#cbdbe7',bg='#16354d',font=('Microsoft YaHei UI',10)).pack(side='right')
        body=tk.Frame(root,bg='#edf2f7',padx=18,pady=14);body.pack(fill='both',expand=True);body.columnconfigure(1,weight=1);body.rowconfigure(1,weight=1)
        sidebar=ttk.Frame(body,padding=12);sidebar.grid(row=0,column=0,rowspan=2,sticky='nsew',padx=(0,12));ttk.Label(sidebar,text='基础设置',font=('Microsoft YaHei UI',13,'bold')).pack(anchor='w',pady=(0,8))
        self.copy_platform_var=tk.StringVar(value='ChatGPT')
        cp=ttk.Frame(sidebar);cp.pack(fill='x',pady=(0,2))
        ttk.Label(cp,text='文案平台').pack(side='left')
        self.copy_platform_box=ttk.Combobox(cp,textvariable=self.copy_platform_var,values=('豆包','ChatGPT'),state='readonly',width=10)
        self.copy_platform_box.pack(side='right');self.copy_platform_box.bind('<<ComboboxSelected>>',self.change_copy_platform)
        self.add_button(sidebar,'基础路径设置',lambda:self.external('main.py'))
        self.add_button(sidebar,'AI / 浏览器设置',lambda:self.external('task04_settings.py'))
        self.add_button(sidebar,'固定豆包对话设置',lambda:self.external('fixed_dialog_settings.py'))
        ttk.Separator(sidebar).pack(fill='x',pady=12)
        self.recover_button=ttk.Button(sidebar,text='恢复图片任务',command=self.recover_images,style='Action.TButton')
        self.recover_button.pack(fill='x',pady=2);self.buttons.append(self.recover_button)
        def repair_pair():
            try:
                from pair_zy import dialog
                dialog(ROOT,self.root)
            except Exception as exc:messagebox.showerror('配对未完成',str(exc),parent=self.root)
        self.add_button(sidebar,'无图 · 重新复制',lambda:self.skip_protected(restart=True),True)
        self.add_button(sidebar,'重新配对浏览器',repair_pair)
        self.add_button(sidebar,'导出详细诊断包',self.export_diagnostics)
        # Preserve every proven standalone entry; normal work uses only the
        # full-flow button. The menu is disabled with other actions while busy.
        tools=ttk.Menubutton(sidebar,text='高级工具',width=18)
        menu=tk.Menu(tools,tearoff=False)
        tools.configure(menu=menu);tools.pack(fill='x',pady=2);self.buttons.append(tools)
        for label,command in (
            ('图片：一键精修当前商品',lambda:self.start('fresh')),
            ('图片：恢复当前任务',self.recover_images),
            ('图片：继续已归档商品',lambda:self.start('reuse')),
            ('图片：方案B 下载当前批',self.download_current),
            ('图片：批量添加精修图',self.return_images),
            ('图片：仅准备修图任务',lambda:self.start('prepare')),
            ('文案：一键处理当前商品',self.start_copy),
            ('文案：仅恢复当前商品',self.resume_copy),
            ('文案：补旧关键词',self.supplement_keywords),
            ('文案：仅采集并保存原文',self.start_source_only),
            ('文案：测试（不回填）',self.start_copy_test),
            ('仅检测AI网页',lambda:self.start('browser')),
            ('AdsPower API 连接测试',lambda:self.external('task04c.py')),
            ('打开规则文件目录',lambda:self.open_dir(ROOT/'prompts')),
            ('打开归档目录',lambda:self.open_dir(Path(read_config()['output']))),
            ('打开报告目录',lambda:self.open_dir(ROOT/'data')),
            ('提示词：使用精简默认',self.use_default_prompt),
            ('刷新状态',self.refresh)):
            menu.add_command(label=label,command=command)
        info=ttk.Frame(body,padding=(10,7));info.grid(row=0,column=1,sticky='ew',pady=(0,8))
        self.config_label=tk.StringVar();self.summary=tk.StringVar(value='尚未运行整合任务')
        self.blocked_report=None
        row=ttk.Frame(info);row.pack(fill='x')
        self.config_brief=tk.StringVar()
        ttk.Label(row,textvariable=self.config_brief,width=1).pack(side='left',expand=True,fill='x')
        ttk.Button(row,text='路径详情',command=lambda:messagebox.showinfo('当前设置',self.config_label.get(),parent=root)).pack(side='right')
        self.status_area=tk.Frame(info,bg='#edf4fa')
        self.status_area.pack(fill='x',pady=(5,0))
        self.summary_label=tk.Label(self.status_area,textvariable=self.summary,width=1,font=('Microsoft YaHei UI',11,'bold'),
            fg='#16354d',bg='#edf4fa',anchor='w',justify='left',wraplength=620,padx=10,pady=8)
        self.summary_label.pack(fill='x')
        self.status_area.bind('<Configure>',lambda e:self.summary_label.configure(wraplength=max(240,e.width-30)))
        self.alert=tk.Frame(self.status_area,bg='#fff5e5',highlightbackground='#e5b26a',highlightthickness=1,padx=12,pady=8)
        self.alert_title=tk.StringVar();self.alert_line=tk.StringVar()
        tk.Label(self.alert,textvariable=self.alert_title,fg='#8c370b',bg='#fff5e5',font=('Microsoft YaHei UI',12,'bold')).pack(anchor='w')
        tk.Label(self.alert,textvariable=self.alert_line,fg='#583416',bg='#fff5e5',font=('Microsoft YaHei UI',10)).pack(anchor='w',pady=(1,6))
        self.alert_bar=tk.Frame(self.alert,bg='#fff5e5');self.alert_bar.pack(fill='x')
        self.alert_actions={}
        for text,action,kind in [('暂存旧任务并继续','park','Hold'),('恢复旧任务','recover','Action'),('已手动上传，核对数量','manual_saved','Action'),('查看详情','details','Action')]:
            btn=ttk.Button(self.alert_bar,text=text,width=-4,command=lambda x=action:self.blocker_action(x),style=kind+'.TButton')
            self.alert_actions[action]=btn
            btn.pack(side='left',padx=(0,8));self.buttons.append(btn)
        batchbar=ttk.Frame(info);batchbar.pack(fill='x',pady=(8,0))
        self.add_inline_button(batchbar,'开始 / 继续全流程',self.start_batch,True)
        self.abort_button=tk.Button(batchbar,text='■ 立即停止',bg='#b42332',fg='white',activebackground='#8f1523',activeforeground='white',font=('Microsoft YaHei UI',10,'bold'),command=self.abort_batch,state='disabled')
        self.abort_button.pack(side='left',padx=5)
        ttk.Label(batchbar,text='数量').pack(side='left',padx=(8,4))
        initial_limit='全部';previous=None
        try:
            previous=read(ROOT/'data'/'batch_workflow_result.json')
            if (previous.get('stage')=='batch_workflow' and previous.get('products')
                    and previous.get('status') in ('running','operator_stopped','stopped')
                    and type(previous.get('limit')) is int and previous['limit']>0):
                initial_limit=str(previous['limit'])
        except (OSError,ValueError,AttributeError):pass
        self.batch_limit=tk.StringVar(value=initial_limit)
        self.batch_limit_box=ttk.Entry(batchbar,textvariable=self.batch_limit,width=8)
        self.batch_limit_box.pack(side='left',padx=(0,6))
        self.batch_stop_button=ttk.Button(batchbar,text='完成当前后停止',command=self.request_batch_stop,state='disabled')
        self.batch_stop_button.pack(side='left')
        self.protection_button(previous)
        self.pause_images=tk.BooleanVar(value=True)
        ttk.Checkbutton(batchbar,text='图片未核实即暂停',variable=self.pause_images).pack(side='left',padx=6)
        ttk.Label(info,text='复用已完成的结果 · 保留原图 · 文案可能更新 · 不发布到平台 · 运行时请勿操作键鼠').pack(anchor='w',pady=(5,0))
        main=ttk.Frame(body,padding=10);main.grid(row=1,column=1,sticky='nsew');main.columnconfigure(0,weight=1);main.rowconfigure(1,weight=3);main.rowconfigure(4,weight=2)
        category=ttk.Frame(main);category.grid(row=0,column=0,sticky='ew',pady=(0,5))
        self.category_parent=tk.StringVar(value='');self.category_child=tk.StringVar(value='')
        try:
            remembered=read(ROOT/'data'/'category_selection.json')
            self.category_parent.set(remembered.get('parent',''));self.category_child.set(remembered.get('child',''))
        except Exception:pass
        ttk.Label(category,text='左侧名称').grid(row=0,column=0,sticky='w',padx=(0,4))
        ttk.Entry(category,textvariable=self.category_parent,width=17).grid(row=0,column=1,sticky='ew',padx=(0,8))
        ttk.Label(category,text='右侧类目').grid(row=0,column=2,sticky='w',padx=(0,4))
        ttk.Entry(category,textvariable=self.category_child,width=20).grid(row=0,column=3,sticky='ew',padx=(0,8))
        category.columnconfigure(1,weight=1);category.columnconfigure(3,weight=1)
        cb=ttk.Button(category,text='选择类目',command=self.select_category,style='Accent.TButton');cb.grid(row=0,column=4);self.buttons.append(cb)
        ttk.Label(category,text='输入完整名称，自动滚动查找；选择后在智赢打开目标商品。').grid(row=1,column=0,columnspan=5,sticky='w',pady=(4,2))
        ttk.Label(category,text='提示词',font=('Microsoft YaHei UI',13,'bold')).grid(row=2,column=0,columnspan=5,sticky='w',pady=(5,0))
        self.prompt_tabs=ttk.Notebook(main);self.prompt_tabs.grid(row=1,column=0,sticky='nsew',pady=(5,2))
        self.prompt_boxes={};self.saved_prompts={}
        for kind,label in [('image','图片精修'),('copy','英文文案')]:
            editor=ttk.Frame(self.prompt_tabs);self.prompt_tabs.add(editor,text=label);editor.columnconfigure(0,weight=1);editor.rowconfigure(0,weight=1)
            box=tk.Text(editor,wrap='word',height=7,undo=True,font=('Microsoft YaHei UI',11),background='white');box.grid(row=0,column=0,sticky='nsew')
            scroll=ttk.Scrollbar(editor,orient='vertical',command=box.yview);scroll.grid(row=0,column=1,sticky='ns');box.config(yscrollcommand=scroll.set)
            self.saved_prompts[kind]=read_rules(ROOT,kind);box.insert('1.0',self.saved_prompts[kind]);box.edit_reset();box.edit_modified(False)
            self.prompt_boxes[kind]=box
            box.bind('<<Modified>>',lambda event,k=kind:self.prompt_modified(k))
        self.prompt_box=self.prompt_boxes['image']
        bar=ttk.Frame(main);bar.grid(row=2,column=0,sticky='ew',pady=(2,6))
        self.add_inline_button(bar,'保存提示词',self.save_prompt,True)
        self.prompt_status=tk.StringVar(value='可直接粘贴或编辑。保存后长期使用。');ttk.Label(bar,textvariable=self.prompt_status,wraplength=620).pack(side='bottom',anchor='w',pady=(4,0))
        self.prompt_tabs.bind('<<NotebookTabChanged>>',lambda event:self.update_prompt_status())
        ttk.Label(main,text='工作流进度 / 运行日志',font=('Microsoft YaHei UI',12,'bold')).grid(row=3,column=0,sticky='w')
        pane=ttk.Panedwindow(main,orient='vertical');pane.grid(row=4,column=0,sticky='nsew',pady=(4,0))
        table=ttk.Frame(pane);pane.add(table,weight=3);table.columnconfigure(0,weight=1);table.rowconfigure(0,weight=1)
        self.tree=ttk.Treeview(table,columns=('stage','state'),show='headings',height=4);self.tree.heading('stage',text='流程模块');self.tree.heading('state',text='状态');self.tree.column('stage',width=270);self.tree.column('state',width=200);self.tree.grid(row=0,column=0,sticky='nsew');ts=ttk.Scrollbar(table,orient='vertical',command=self.tree.yview);ts.grid(row=0,column=1,sticky='ns');self.tree.config(yscrollcommand=ts.set);self.tree.tag_configure('done',foreground='#146b42');self.tree.tag_configure('todo',foreground='#737373');self.tree.tag_configure('stop',foreground='#ad3030')
        self.log=tk.Text(pane,wrap='word',height=3,font=('Microsoft YaHei UI',10),state='disabled',background='#f7fafc',relief='flat');pane.add(self.log,weight=1);self.refresh();root.after(250,self.poll)
    def add_inline_button(self,parent,text,cmd,accent=False):
        b=ttk.Button(parent,text=text,command=cmd,style='Accent.TButton' if accent else 'TButton');b.pack(side='left',padx=(0,5));self.buttons.append(b)
    def active_prompt(self):return ('image','copy')[self.prompt_tabs.index('current')]
    def prompt_text(self,kind='image'):return self.prompt_boxes[kind].get('1.0','end-1c')
    def update_prompt_status(self):
        kind=self.active_prompt()
        self.prompt_status.set('未保存修改' if self.prompt_text(kind)!=self.saved_prompts[kind] else '已保存 · 下次自动读取')
    def prompt_modified(self,kind):
        box=self.prompt_boxes[kind]
        if box.edit_modified():
            box.edit_modified(False);self.update_prompt_status()
    def save_prompt(self,kind=None):
        if self.busy:return False
        kind=kind or self.active_prompt()
        try:
            self.saved_prompts[kind]=save_rules(ROOT,self.prompt_text(kind),kind);self.update_prompt_status();return True
        except Exception as e:messagebox.showerror('保存失败',str(e),parent=self.root);return False
    def use_default_prompt(self):
        if self.busy:return
        kind=self.active_prompt()
        if not messagebox.askyesno('使用精简默认','将当前提示词框替换为新版默认规则？点击保存后才会写入文件。',parent=self.root):return
        try:
            text=read_default_rules(ROOT,kind);box=self.prompt_boxes[kind];box.delete('1.0','end');box.insert('1.0',text);self.update_prompt_status()
        except Exception as e:messagebox.showerror('读取失败',str(e),parent=self.root)
    def allow_unsaved(self):
        changed=[k for k in ('image','copy') if self.prompt_text(k)!=self.saved_prompts[k]]
        if not changed:return True
        choice=messagebox.askyesnocancel('提示词未保存','保存修改后继续？\n否：保留编辑内容，任务使用已保存规则。',parent=self.root)
        if choice is None:return False
        return all(self.save_prompt(k) for k in changed) if choice else True
    def change_copy_platform(self,event=None):
        if self.busy:return
        try:
            from core import write_json,URLS
            value=self.copy_platform_var.get()
            if value not in URLS:raise ValueError('不支持的文案平台')
            path=ROOT/'data'/'config.json'
            current=read(path) if path.exists() else read_config(path)
            current['copy_ai']=value;write_json(path,current)
            self.refresh()
        except Exception as e:
            messagebox.showerror('文案平台设置失败',str(e),parent=self.root);self.refresh()
    def set_prompt_enabled(self,enabled):
        self.copy_platform_box.config(state='readonly' if enabled else 'disabled')
        if hasattr(self,'batch_limit_box'):self.batch_limit_box.config(state='normal' if enabled else 'disabled')
        for box in self.prompt_boxes.values():box.config(state='normal' if enabled else 'disabled')
    def add_button(self,parent,text,cmd,accent=False):
        b=ttk.Button(parent,text=text,command=cmd,style='Accent.TButton' if accent else 'TButton',width=-18);b.pack(fill='x',pady=2);self.buttons.append(b)
    def logline(self,msg):
        self.log.config(state='normal');self.log.insert('end',msg+'\n');self.log.see('end');self.log.config(state='disabled')
    def refresh(self):
        try:
            cfg=read_config(); a=load_ai_settings();b=load_browser(); self.copy_platform_var.set(cfg['copy_ai']);
            from fixed_dialogs import load
            try:fixed_status='固定豆包对话：已设置' if load(ROOT) else '固定豆包对话：已关闭'
            except Exception:fixed_status='固定豆包对话：请先设置两个网址'
            self.config_label.set('修图平台：'+a['primary']+'  |  浏览器：'+LABELS[b['browser']]+'  |  文案：'+cfg['copy_ai']+'\n浏览器下载目录：'+cfg['download']+'\n归档目录：'+cfg['output']+'\n'+fixed_status)
            self.config_brief.set('修图 '+a['primary']+'   |   '+LABELS[b['browser']].split('（')[0]+'   |   文案 '+cfg['copy_ai']+'   |   '+fixed_status)
        except Exception as e:
            self.config_label.set('设置读取失败：'+str(e));self.config_brief.set('设置读取失败，请查看路径详情')
        if not self.busy:
            try:local=latest_report(ROOT)
            except Exception:local={}
            # The image-preparation report can be much older than the batch.
            # Only display a saved checkpoint. Starting work still requires the
            # existing button, and rechecks the actual product and its reports.
            try:
                saved=read(ROOT/'data'/'batch_workflow_result.json')
                from batch_workflow import blocked_pair
                if relevant_checkpoint(saved,local) or blocked_pair(saved):
                    self.render_batch(saved)
                    self.summary.set('上次批次已暂停 · '+self.summary.get())
                    return
            except (OSError,ValueError,KeyError,TypeError,AttributeError):pass
            self.show_blocker(None)
            self.render(local if isinstance(local,dict) else {})
    def render(self,r):
        self.latest=r
        for item in self.tree.get_children():self.tree.delete(item)
        steps=r.get('steps',{}); names={'running':'运行中','complete':'本次完成','reused':'复用已归档任务','stopped':'停止'}
        for key,label,_,_ in STAGES:
            item=steps.get(key,{});s=item.get('status');text=names.get(s,'待运行');
            if key=='browser' and s=='complete':text='视觉就绪 / 操作待验' if item.get('result_status')=='visual_ready_unverified' else '前台已验证 / 操作待验'
            self.tree.insert('','end',values=(label,text),tags=('done' if s in ('complete','reused') else 'stop' if s=='stopped' else '',))
        draft_label='自动准备草稿并检测发送';return_label='完整下载后自动添加 / 不逐张查看';submit_label='添加完整后自动确认提交';generation_label='等待发送后自动检测';download_label='自动下载本批 / 1–20张轮播试运行'
        try:
            import ntpath
            prep=read(ROOT/'data'/'task04a_result.json');job=ntpath.basename(prep.get('job_folder',''))
            if (prep.get('product_id'),prep.get('count'))==(r.get('product_id'),r.get('count')) and job:
                for fn,kind in (('auto_draft_result.json','draft'),('generation_result.json','generation'),('visual_download_result.json','download'),('erp_return_result.json','return'),('erp_submit_result.json','submit')):
                    try:extra=read(ROOT/'data'/fn)
                    except Exception:continue
                    if (extra.get('job_id'),extra.get('product_id'),extra.get('count'))!=(job,prep['product_id'],prep['count']):continue
                    label={'send_dispatched_unverified':'已点击发送 / 接收待确认','send_outcome_unverified':'发送结果不明 / 禁止重复','send_intent_recorded':'发送意图已记录 / 禁止重复','draft_input_dispatched_unverified':'草稿粘贴已执行 / 未验证','auto_draft_outcome_unverified':'草稿未确认','stopped_before_paste':'粘贴前停止','addition_count_observed':'已观察到新增图槽','existing_additions_observed':'已有橙框图 / 未重复添加','stopped_before_dispatch':'添加前停止','dispatched_unverified':'已请求添加 / 未确认','added_confirmed_by_operator':'已人工确认添加'}.get(extra.get('status'),str(extra.get('status','待运行')))
                    if kind=='draft':draft_label=label
                    elif kind=='generation':generation_label={'watching':'正在等待生成','generating':'已观察到生成中','completion_observed':'已观察到完成 / 待下载','generation_unconfirmed':'生成状态未确认'}.get(extra.get('status'),label)
                    elif kind=='download':download_label={'checking':'方案B 检查中','click_dispatched_unverified':'已点击 / 等待文件','download_file_observed':'已检测到新下载图片','stopped_before_click':'未点击 / 查看报告','download_outcome_unverified':'下载未确认 / 禁止重复'}.get(extra.get('status'),label)
                    elif kind=='return':return_label=label
                    else:submit_label={'checking':'正在核对本商品','stopped_before_submit':'未提交 / 查看报告','submit_intent_recorded':'已记录点击意图 / 禁止重复','submit_dispatched_unverified':'已点击 / 等待核验','submit_outcome_unverified':'提交结果未核实 / 禁止重复','submission_ui_completed':'界面已观察到图片保存完成','submission_count_accepted':'按两倍图片数量继续 / 保存未核实'}.get(extra.get('status'),label)
                    if kind=='download' and extra.get('phase') in ('gallery_wait_tiles','gallery_wait_pan') and extra.get('status')=='checking':
                        download_label='等待轮播缩略图稳定 / 已下载 '+str(extra.get('downloaded_count',0))+'/'+str(extra.get('count',0))
                    if kind=='submit' and extra.get('status')=='submit_dispatched_unverified' and extra.get('phase')=='waiting_for_original_erp_window':
                        submit_label='已点击一次 / 等待原智赢窗口恢复'
        except Exception:pass
        self.tree.insert('','end',values=('整批粘贴与提示词',draft_label),tags=('todo',));self.tree.insert('','end',values=('生成状态检测',generation_label),tags=('todo',));self.tree.insert('','end',values=('批量添加精修图片',return_label),tags=('todo',))
        self.tree.insert('','end',values=('方案B 视觉下载',download_label),tags=('todo',));self.tree.insert('','end',values=('智赢确认提交',submit_label),tags=('todo',))
        self.tree.insert('','end',values=('亚马逊英文文案','亚马逊原文→AI→回填提交试运行'),tags=('todo',));self.tree.insert('','end',values=('商品批量循环','全流程连续处理：上方按钮'),tags=('todo',))
        pid=r.get('product_id','—');count=r.get('count','—'); status=r.get('status'); self.summary.set('商品 '+str(pid)+'   |   图片 '+str(count)+' 张   |   '+{'local_workflow_complete':'本地流程完成（AI未提交）','running':'运行中','stopped':'已停止','prepared_only':'修图任务已准备（AI未提交）'}.get(status,'等待运行'))
    def render_copy_progress(self,r):
        """Show the document pipeline, not the unrelated image stages."""
        phase=r.get('phase','');status=r.get('status','');source_only=r.get('source_only');test_only=r.get('test_only')
        current=r.get('current_erp_field','');field={'txtTitle':'产品标题','txtBrief':'短标题','txtKeys':'关键词','txtBullet':'要点说明','txtIntro':'产品描述'}.get(current,'')
        active={'locate_product':0,'fetch_amazon':1,'load_amazon_dom':1,'load_amazon_in_browser':1,'save_amazon_source':1,
                'prepare_copy_prompt':2,'prepare_ai':2,'paste_ai':2,'send_ai':2,'wait_ai_reply':3,
                'return_erp':4,'resume_return_erp':4,'inspect_erp_fields':4,'write_erp':5,'submit_erp':6,'await_save_confirmation':6}.get(phase,-1)
        done=[bool(r.get('product_id')),bool(r.get('source_saved')),bool(r.get('send_dispatched') or r.get('format_validated')),bool(r.get('format_validated')),bool(r.get('write_started') or r.get('fields_verified')),bool(r.get('fields_verified')),status in ('submission_ui_completed','already_saved')]
        names=['当前商品','Amazon 原文','豆包文案发送','本次文案识别','五框核对','文案回填','确认提交']
        if status=='already_saved':done=[True]*7
        self.tree.delete(*self.tree.get_children())
        for i,stage in enumerate(names):
            if source_only and i>=2 or test_only and i>=4:label,tag='不执行（测试）','todo'
            elif done[i]:label,tag='已完成','done'
            elif active==i and status=='running':label,tag='运行中'+(' · '+field if field and i in (4,5) else ''),'todo'
            elif i==5 and r.get('written_fields'):label,tag=str(len(r['written_fields']))+'/5 已核对','todo'
            elif i==6 and status=='erp_write_incomplete' and not r.get('submit_intent'):label,tag='程序未点击提交','stop'
            elif i==6 and r.get('submit_clicked'):label,tag='已点击，等待核实','todo'
            elif active==i and status not in ('running','copy_test_passed','amazon_source_saved'):label,tag='已暂停'+(' · '+field if field and i in (4,5) else ''),'stop'
            else:label,tag='待运行','todo'
            if i==0 and r.get('product_id'):label=str(r['product_id'])
            self.tree.insert('','end',values=(stage,label),tags=(tag,))
    def protection_button(self,report):
        self.batch_stop_button.config(text='跳过 / 解保护 / 重扫',command=self.skip_protected,state='normal')

    def export_diagnostics(self):
        if self.busy:return
        from tkinter import filedialog
        from datetime import datetime
        from zy_diagnostics import export
        source=messagebox.askyesnocancel('导出详细诊断包','是否附带相关程序源码？\n\n包含商品编号、近期任务、流程时间线、异常位置及本批扩展采样，不收集商品图片、截图、对话内容、配置或自定义提示词。只保存到本地。',parent=self.root,default='no')
        if source is None:return
        name='ZY_Diagnosis_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'.zip'
        path=filedialog.asksaveasfilename(parent=self.root,title='保存诊断包',initialfile=name,defaultextension='.zip',filetypes=[('ZIP 压缩包','*.zip')])
        if not path:return
        try:
            out=export(ROOT,path,source)
            messagebox.showinfo('诊断包已保存',path+'\n\n扩展采样 '+str(out['trace_count'])+' 次，附带源码 '+str(len(out['source_files']))+' 份。未上传。'+
                ('\n部分记录未读取，详见包内摘要。' if out['omitted'] else ''),parent=self.root)
        except FileExistsError:messagebox.showwarning('文件已存在','请另选文件名，以免覆盖原诊断包。',parent=self.root)
        except Exception as exc:messagebox.showerror('导出未完成',str(exc),parent=self.root)

    def show_blocker(self,r):
        from batch_workflow import blocked_pair
        pair=blocked_pair(r)
        if pair:
            old,cur=pair
            receipt=ROOT/'data'/'image_action_history'/(str(r.get('run_id'))+'_resolved.json')
            if receipt.is_file():
                record=read(receipt)
                if (record.get('status')=='completed' and record.get('parent')==r.get('run_id')
                        and record.get('product_id')==old and record.get('current_product_id')==cur):
                    self.summary.set(record['detail']);pair=None
            slot=ROOT/'data'/'skipped_products'/old
            if pair and not (ROOT/'data'/'task04a_result.json').exists() and (slot/'reason.json').is_file():
                try:
                    why=read(slot/'reason.json')
                    if (why.get('reason')=='operator_parked' and why.get('previous_batch')==r.get('run_id')
                            and why.get('product_id')==old and why.get('continue_product')==cur and any(slot.glob('task04a_*.json'))):
                        self.summary.set('已暂存 '+old+'，请在智赢打开 '+cur+' 后点“开始 / 继续全流程”。');pair=None
                except (ValueError,OSError,AttributeError):pass
        self.blocked_report=r if pair else None
        if not pair:
            self.alert.pack_forget()
            self.summary_label.pack(fill='x')
            self.recover_button.config(text='恢复图片任务')
            return
        self.summary_label.pack_forget()
        from auto_draft import unsent_attachment
        from batch_workflow import blocking_context
        try:unsent=bool(unsent_attachment(blocking_context(ROOT,r)))
        except Exception:unsent=False
        self.recover_button.config(text='处理未发草稿' if unsent else '恢复旧任务')
        self.alert_title.set('流程暂停    旧商品 '+old+(' 图片上传未确认' if unsent else ' 的图片任务待处理'))
        self.alert_actions['recover'].config(text='处理未发草稿' if unsent else '恢复旧任务',
            style='Accent.TButton' if unsent else 'Action.TButton',
            command=lambda:self.blocker_action('unsent' if unsent else 'recover'))
        self.alert_line.set('已完成 %s / %s 件    ·    当前商品 %s 尚未处理，进度已保留'%(
            r.get('completed_count',0),r.get('target_count') or '全部',cur))
        if unsent and (ROOT/'data'/'manual_holds'/(old+'.json')).is_file():
            self.alert_line.set('旧商品有手动跳过记录。点“开始 / 继续全流程”核实并暂存，继续 '+cur+'。')
        self.alert.pack(fill='x')

    def offer_copy(self,pid,jid):
        self.summary.set('商品 '+pid+' 图片数量已通过，正在继续文案。')
        self.start_batch(copy_after=(pid,jid))

    def recover_images(self):
        if self.busy:return
        if self.blocked_report:self.alert_actions['recover'].invoke()
        else:
            data=ROOT/'data'
            try:
                from batch_workflow import detached_return,restore_return,NativeOps,manual_image_check,REPORT
                from product_tasks import reconnect
                from image_stage import require,load_job
                from return_handoff import prepare_automatic
                ops=NativeOps(ROOT,data/'image_action_history')
                pid=ops.erp().product_id
                with InstanceLock(data/'workbench_batch.lock'):
                    from batch_workflow import stale_paste,release_paste
                    candidate=stale_paste(ROOT,pid)
                    if candidate:
                        n=candidate[1]['count']
                        if not messagebox.askyesno('恢复图片任务 · '+pid,
                            f'旧任务粘贴 {n} 张图后没有读到预览。请确认本商品未手动发送、未回传，智赢仍是这 {n} 张原图，豆包固定修图输入框已清空且没有上传中的附件。\n\n确认后保留旧记录，重新取图并继续批处理。已发送或不确定请选择否。',
                            default='no',parent=self.root):return
                        release_paste(ops,pid,candidate)
                        self.summary.set('旧粘贴记录已保留，正在继续批处理。')
                        self.root.after_idle(self.start_batch)
                        return
                    ctx=reconnect(ops,pid)
                    snapshot=None
                    if ctx is None:
                        require(not (data/'task04a_result.json').exists() and (data/'visual_download_result.json').is_file() and read(data/'visual_download_result.json').get('product_id')==pid,'当前商品 '+pid+' 没有可恢复的下载任务，请核对编号。未切换其他商品。')
                        snapshot=detached_return(ROOT);ctx=snapshot[0]
                    j=ctx['job'];n=ctx['count']
                    require(ctx['product_id']==pid,'活动商品已改变')
                    if (j/'manual_image_check.json').exists() or (j/'erp_submit.json').exists():
                        from batch_workflow import confirmed_image
                        records=[read(j/x) for x in ('manual_image_check.json','erp_submit.json') if (j/x).exists()]
                        if len(records)==1 and (j/'erp_submit.json').is_file() and ops.photo_total(pid,n)==n:
                            if records[0].get('status')!='operator_refined_only':
                                from product_tasks import confirm_refined_only
                                def ask():
                                    return messagebox.askyesno('仅保留精修图 · '+pid,
                                        f'商品 {pid} 当前有 {n} 张图片。请逐张核对。\n\n确认已手动删除原图，剩下的 {n} 张全部是本批精修图，且已在智赢保存？\n\n若仍是原图、混有原图或尚未保存，请选否。此确认仅适用于本批，不会删除、上传或提交图片。',
                                        default='no',parent=self.root)
                                receipt=confirm_refined_only(ctx,records[0],ops,ask)
                                if not receipt:
                                    self.summary.set('未确认，图片和任务记录保持不变。');return
                                records=[receipt]
                        elif len(records)==1 and records[0].get('status') in ('submit_dispatched_unverified','submit_outcome_unverified'):
                            from image_saved_recovery import recover_by_count
                            from erp_submit import NativeAdapter
                            e=ops.erp(pid);e.ensure_visible('epic','ZYing.UI.EPic')
                            try:
                                records=[recover_by_count(ctx,lambda c,_:NativeAdapter(c,dict(target_hwnd=e.h,target_pid=e.pid)))]
                            except RuntimeError:
                                if (j/'erp_return').is_dir():self.open_dir(j/'erp_return')
                                raise
                        else:ops.verify_photo_total(pid,n)
                        require(len(records)==1 and confirmed_image(records[0],pid,j.name,n),'已有提交记录但状态未确认，请核对智赢，未重复上传。')
                        self.root.after_idle(lambda:self.offer_copy(pid,j.name));return
                    d=read(j/'visual_download.json') if (j/'visual_download.json').exists() else {}
                    ready=d.get('status')=='download_file_observed' and d.get('downloaded_count')==n
                    if ready:
                        from return_handoff import automatic_paths
                        paths=automatic_paths(ctx,d)
                        total=ops.photo_total(pid,n)
                        f=j/'erp_return'/'return.json'
                        ret=read(f) if f.exists() else None
                if not ready:
                    self.resume_draft();return
                if n<total<2*n:
                    self.summary.set(f'商品 {pid} 当前 {total} 张，目标 {2*n} 张，还差 {2*n-total} 张。请核对补齐并提交保存，再点恢复图片任务。未重复添加。')
                    self.open_dir(j/'erp_return' if ret else paths[0].parent);return
                manual=total==2*n
                question=(f'当前共 {total} 张。请确认精修图逐张正确，且已在智赢提交保存。仅核对数量，不再上传。' if manual else f'当前共 {n} 张。请确认只有原图且没有正在上传的文件。使用已下载的 {n} 张精修图继续导入？')
                if not messagebox.askyesno('恢复图片 · '+pid,question,default='no',parent=self.root):return
                with InstanceLock(data/'workbench_batch.lock'):
                    ops.verify_product(pid)
                    require((read(f) if f.exists() else None)==ret and read(j/'visual_download.json')==d,'任务已变化，请重新核对。')
                    if not snapshot:require(load_job(ROOT)['job']==j,'活动任务变化')
                    if ret is not None:
                        require(ret and ret.get('product_id')==pid and ret.get('job_id')==j.name and ret.get('count')==n,'图片回填记录不匹配。')
                        if not manual:require(ret.get('upload_dispatched') is False and ret.get('save_clicked') is False and ret.get('erp_modified') is False,'已有上传操作，请人工核对，禁止重复添加。')
                    if ret is None:
                        ops.verify_photo_total(pid,n,original_only=not manual)
                        ret=prepare_automatic(ctx,d)
                    if manual and not snapshot:
                        manual_image_check(ROOT,read(data/REPORT) if (data/REPORT).exists() else None,ctx,ops)
                    elif snapshot or ret.get('status')!='prepared':
                        restore_return(ROOT,snapshot or detached_return(ROOT),ops,manual=manual)
                    else:ops.verify_photo_total(pid,n,original_only=True)
                if not manual:self.return_images(automatic=True,download_report=d)
                else:self.offer_copy(pid,j.name)
            except FileNotFoundError as exc:
                messagebox.showwarning('恢复资料不完整','缺少 '+Path(exc.filename or '归档记录').name+'，请保留原图和下载文件，导出详细诊断包。未重发。',parent=self.root)
            except Exception as exc:messagebox.showwarning('恢复未完成',str(exc),parent=self.root)

    def blocker_action(self,action):
        if self.busy or not self.blocked_report:return
        from batch_workflow import blocked_pair,blocking_context,blocker_note
        report=self.blocked_report
        old,cur=blocked_pair(report)
        ctx=None
        try:
            ctx=blocking_context(ROOT,report)
            note=blocker_note(ctx)
        except Exception as exc:
            note=str(exc)
            if action!='details':
                messagebox.showwarning('暂不能切换任务',note,parent=self.root);return
        if action=='details':
            win=tk.Toplevel(self.root);win.withdraw();win.title('图片任务详情');win.transient(self.root)
            box=ttk.Frame(win,padding=16);box.pack(fill='both',expand=True)
            ttk.Label(box,text='旧商品 '+old+'    /    当前商品 '+cur,font=('Microsoft YaHei UI',12,'bold')).pack(anchor='w')
            body=tk.Text(box,wrap='word',width=56,height=10,font=('Microsoft YaHei UI',10),padx=10,pady=8,relief='flat')
            body.pack(fill='both',expand=True,pady=10)
            body.insert('end','旧任务检查\n'+note+'\n\n'+('任务编号 '+ctx['job'].name+'\n' if ctx else '')+
                        '为避免重复修图，已暂停新商品。暂存会保留旧商品的原图和记录，从 '+cur+' 继续。'+
                        '\n\n若豆包还有草稿或正在生成，请先核对。未确认发送状态时不要重取图片。')
            body.config(state='disabled')
            if ctx:ttk.Button(box,text='打开旧任务目录',command=lambda:self.open_dir(ctx['job'])).pack(side='left',padx=(0,6))
            ttk.Button(box,text='打开报告目录',command=lambda:self.open_dir(ROOT/'data')).pack(side='left')
            ttk.Button(box,text='关闭',command=win.destroy).pack(side='right')
            center_dialog(win,self.root);return
        if action=='unsent':
            from auto_draft import unsent_attachment
            if not unsent_attachment(ctx):
                messagebox.showwarning('记录已变更','不能确认未发草稿，请刷新状态。',parent=self.root);return
            title='处理未发草稿 '+old
            msg=('请在豆包核对旧商品 '+old+' 确实没有发送、没有生成结果，且输入框已空。不能确认请取消。\n\n'+
                '请保持智赢选中 '+cur+'。确认后将备份旧草稿并继续当前批次。以后再遇到 '+old+
                ' 时，允许重新复制全部原图并核对后发送一次。若之前已手动发送，可能重复消耗额度。')
        elif action=='manual_saved':
            title='确认已手动保存 '+old
            msg=('请确认已在智赢手动提交保存商品 '+old+'，保留原图并添加本批 '+str(ctx['count'])+' 张。请重新打开该商品并关闭弹窗。\n\n仅核对商品号和 '+str(2*ctx['count'])+' 张图片数量，不验证图片内容或后台回执，不上传、不提交。保留下一件 '+cur+' 的进度。')
        elif action=='park':
            title='暂存旧任务并继续'
            msg=('请保持智赢打开 '+cur+'，并确认豆包输入框为空且没有正在生成的任务。\n\n暂存 '+old+' 的图片任务，保留文件和发送记录。再次遇到该商品时会重新核对，不授权重发。'+
                 '\n\n将从 '+cur+' 继续本批，已完成的 '+str(report.get('completed_count',0))+' 件保留。后续可能发送修图请求并保存图片与文案。')
        else:
            title='恢复旧任务'
            msg=('请先在智赢打开旧商品 '+old+'。\n\n'+note+'\n\n仅恢复旧商品已核实的图片步骤。可能继续发送未发草稿或回填保存图片。'+
                 '无法核实就停止。保留 '+cur+' 的批次断点，不自动切换商品。')
        if messagebox.askokcancel(title,msg,parent=self.root,default='cancel'):
            self.start_batch(blocker=action)

    def skip_protected(self,restart=False):
        if self.busy:return
        from batch_workflow import manual_release,REPORT,product_id,manual_candidate
        path=ROOT/'data'/REPORT
        try:report=read(path) if path.exists() else None
        except Exception as exc:
            messagebox.showerror('断点无法读取',str(exc),parent=self.root);return
        win=tk.Toplevel(self.root);win.withdraw();win.title('跳过商品 / 解除保护');win.transient(self.root)
        box=ttk.Frame(win,padding=16);box.pack(fill='both',expand=True)
        def label(t):ttk.Label(box,text=t,wraplength=460).pack(anchor='w',pady=4)
        if self.blocked_report:
            from batch_workflow import blocked_pair
            blocked,current=blocked_pair(self.blocked_report)
            ttk.Button(box,text='返回处理旧任务 '+blocked+'    ·    无需跳过 '+current,
                       style='Hold.TButton',command=win.destroy).pack(fill='x',pady=(0,6))
        label('有新商品插到前面？两栏留空，点“从头扫描”。已完成的保留，之前跳过的重新核对。')
        label('报告中的商品编号仅供参考：'+str((report or {}).get('current_product_id') or '未定位'))
        label('要跳过的九位商品编号（留空仅解除导航保护）。本轮跳过，不算完成，下轮遇到时重试。')
        holds=sorted(p.stem for p in (ROOT/'data'/'manual_holds').glob('*.json') if product_id(p.stem))
        skip=ttk.Combobox(box,values=holds);skip.pack(fill='x')
        label('单件处理时，先在智赢打开要处理的商品，再在下栏填写它的九位编号。')
        target=ttk.Entry(box);target.pack(fill='x')
        label('旧任务尚未解决。请先核对旧任务详情，避免重复修图。' if self.blocked_report else
              '“仅处理已选一件”优先找回旧结果。仅在确认旧批未成功时使用“单件重新取图”，会重新发送修图请求。原断点自动备份。')
        def apply(mode):
            if self.busy:return
            if self.blocked_report and mode=='retake':
                win.destroy();self.blocker_action('details');return
            old=skip.get().strip();new=target.get().strip()
            if mode=='reset' and old:
                messagebox.showwarning('只解除保护','请清空跳过编号，此操作不新增跳过记录。',parent=win);return
            if mode=='scan' and (old or new):
                messagebox.showwarning('从头扫描','两栏留空即可重新扫描。如要加入跳过名单，请点“跳过并自动继续”。',parent=win);return
            if mode in ('detail','retake') and not product_id(new):
                messagebox.showwarning('核对编号','请在第二栏输入智赢已打开的商品编号。',parent=win);return
            if mode not in ('detail','retake') and new:
                messagebox.showwarning('已填写下一件','请点“仅处理已选一件”，或清空第二栏。',parent=win);return
            if mode=='auto' and not product_id(old):
                messagebox.showwarning('核对编号','请输入要跳过的商品编号。',parent=win);return
            if mode=='undo':
                if not product_id(old) or not messagebox.askokcancel('取消手动跳过','恢复 '+old+' 的排队资格？保留原任务记录，不自动重做。',parent=win):return
                try:
                    with InstanceLock(ROOT/'data'/'workbench_batch.lock'):
                        hold=ROOT/'data'/'manual_holds'/(old+'.json')
                        if not hold.is_file() or read(hold).get('product_id')!=old:raise ValueError('未找到该编号的手动跳过记录。')
                        import uuid
                        dest=ROOT/'data'/'navigation_backups'/('unhold_'+uuid.uuid4().hex+'.json')
                        dest.parent.mkdir(exist_ok=True,parents=True)
                        hold.rename(dest)
                    win.destroy();self.summary.set('已取消手动跳过 '+old+'，保留原任务记录。')
                except Exception as exc:messagebox.showerror('操作未完成',str(exc),parent=win)
                return
            retake=None
            if mode=='retake':
                if old:
                    messagebox.showwarning('单件重新取图','请清空第一栏，只在第二栏填写商品编号。',parent=win);return
                try:retake=manual_candidate(ROOT,new)
                except Exception as exc:
                    messagebox.showerror('暂不能重新取图',str(exc),parent=win);return
                msg=('商品 '+new+' · 原图 '+str(retake['count'])+' 张\n原图号 '+retake['image_turn_token']+
                     '\n\n仅在确认原批未成功、没有正在生成的任务或未处理草稿时继续。网页未找到图号也可能是旧记录未加载。'+
                     '\n\n将重新核对原批，仍找不到才重新复制全部原图、写入修图提示词并发送。可能重复消耗额度。后续会按单件流程保存图片和文案。')
                if retake.get('manual_restart'):
                    msg='商品 '+new+'，原图 '+str(retake['count'])+' 张。请确认豆包中没有本批结果、没有正在生成的任务且输入框已清空。确认后直接重新复制原图并发送一次，可能重复消耗额度。只处理本件。'
                if retake.get('repair_completed'):
                    msg='商品 '+new+' 曾有提交记录。仅当您确认现在只剩原图、没有精修图，才可继续。程序将核对商品和原图数量，重新生成并添加图片，可能消耗额度。旧记录会保留。'
                if not messagebox.askokcancel('确认单件重新取图',msg,parent=win,default='cancel'):return
            else:
                action={'scan':'从第一页首件扫描当前分类全部商品','auto':'重扫当前分类并继续','detail':'只处理已打开的 '+new,'reset':'只解除保护，留在工作台'}[mode]
                if not messagebox.askokcancel('请确认',('本轮跳过 '+old if old else '不新增跳过记录')+'。'+action+'。',parent=win):return
            try:
                with InstanceLock(ROOT/'data'/'workbench_batch.lock'):
                    dest=manual_release(ROOT,report,old,new,retake=retake)
            except Exception as exc:
                messagebox.showerror('操作未完成',str(exc),parent=win);return
            win.destroy();self.show_blocker(None);self.summary.set('导航保护已解除，工作台保持打开。')
            self.logline('已备份断点 '+str(dest)+'；跳过 '+(old or '无'))
            if mode in ('auto','scan'):self.batch_limit.set('全部');self.start_batch()
            elif mode in ('detail','retake'):self.start_batch(manual_pid=new)
        if restart:
            pid=(report or {}).get('current_product_id')
            if not product_id(pid) or self.blocked_report:
                win.destroy();messagebox.showwarning('无法直接重取','请先核对暂停的商品编号和旧任务。',parent=self.root);return
            target.insert(0,pid)
            apply('retake')
            if win.winfo_exists():win.destroy()
            return
        actions=ttk.Frame(box);actions.pack(fill='x',pady=(6,0))
        for col in range(3):actions.columnconfigure(col,weight=1,uniform='actions')
        for index,(mode,text) in enumerate([('detail','仅处理已选一件'),('retake','单件重新取图'),('scan','从头扫描'),('auto','跳过并自动继续'),('reset','只解除保护'),('undo','取消跳过')]):
            if mode=='retake' and self.blocked_report:text='查看旧任务详情'
            ttk.Button(actions,text=text,command=lambda m=mode:apply(m)).grid(row=index//3,column=index%3,sticky='ew',padx=3,pady=3)
        center_dialog(win,self.root)
        skip.focus_set()

    def start_batch(self,manual_pid=None,*,blocker=None,copy_after=None):
        if self.busy:return
        import uuid,time
        try:
            from next_product import parse_limit
            args=[]
            if blocker:
                previous=self.blocked_report
                if not previous or read(ROOT/'data'/'batch_workflow_result.json')!=previous:
                    raise ValueError('原批次已变化，请刷新状态后再试。')
                limit=previous['limit'];self.batch_limit.set(str(limit) if limit else '全部')
                args=['--blocker',blocker,'--parent',previous['run_id']]
            elif copy_after:
                limit=1;args=['--copy-after',*copy_after]
            else:limit=1 if manual_pid else parse_limit(self.batch_limit.get())
            if not read_config()['exe'].strip():raise ValueError('请在基础路径设置中填写智赢 EXE。')
            if not self.allow_unsaved():return
        except Exception as e:messagebox.showwarning('连续处理设置',str(e),parent=self.root);return
        qty='全部商品' if limit==0 else f'最多 {limit} 件商品'
        uid=uuid.uuid4().hex
        if not blocker and not manual_pid and not copy_after:
            from image_stage import load_job
            from auto_draft import unsent_attachment
            from core import write_json
            try:
                prev=read(ROOT/'data'/'batch_workflow_result.json')
                c=load_job(ROOT)
                pending=unsent_attachment(c,existing=True) if (prev.get('status')=='stopped' and prev.get('current_product_id')==c['product_id']
                    and load_browser(ROOT)['browser']=='edge') else None
            except Exception:pending=None
            if pending:
                msg='商品 '+c['product_id']+'，应有 '+str(c['count'])+' 张。请核对修图输入框中的所有图片均属该商品，且没有发送过本批。确认后将检查已有附件、写入提示词并发送，不再粘贴图片。是否继续？'
                if not messagebox.askyesno('核对已有附件',msg,parent=self.root,default='no'):return
                write_json(ROOT/'data'/'attachment_confirmations'/(uid+'.json'),pending)
        stop_path=ROOT/'data'/('abort_'+uid+'.request')
        self.abort_path=stop_path
        self.abort_button.config(state='normal')
        self.batch_id=uid;self.busy=True;self.set_prompt_enabled(False)
        self.show_blocker(None)
        for b in self.buttons:b.config(state='disabled')
        self.batch_stop_button.config(text='正在恢复旧任务' if blocker in ('recover','manual_saved') else '完成当前后停止',
                                      command=self.request_batch_stop,state='disabled' if blocker in ('recover','manual_saved') else 'normal')
        self.summary.set('正在续接文案 · '+copy_after[0] if copy_after else '正在核对旧商品和当前断点' if blocker else '连续处理：正在核对上次进度，'+qty)
        self.logline('开始全流程连续处理；批次 '+uid)
        if self.pause_images.get():args=list(args)+['--pause-images']
        self.visible_task.begin('连续处理商品')
        def work():
            path=ROOT/'data'/'batch_history'/uid/'report.json'
            action_path=ROOT/'data'/'image_action_history'/uid/'report.json'
            try:
                exe=ROOT/'.venv'/'Scripts'/'python.exe'
                with (ROOT/'data'/('batch_launcher_'+uid+'.log')).open('w',encoding='utf-8') as log:
                    if stop_path.exists():raise RuntimeError('已取消启动')
                    proc=subprocess.Popen([str(exe),'-X','utf8','-B',str(ROOT/'batch_workflow.py'),'--run-id',uid,'--limit',str(limit)]+args+(['--detail',manual_pid] if manual_pid else []),cwd=ROOT,env=dict(os.environ,ZY_BATCH_ABORT=str(stop_path)),stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                    last=None
                    abort_at=None
                    while proc.poll() is None:
                        if stop_path.exists():
                            abort_at=abort_at or time.monotonic()
                            if time.monotonic()-abort_at>3:
                                # Restrict forced cancellation to this launcher's Python workers.
                                import psutil
                                try:
                                    parent=psutil.Process(proc.pid)
                                    if parent.ppid()==os.getpid() and proc.poll() is None:
                                        parent.suspend()
                                        try:
                                            children=parent.children(recursive=True)
                                            workers=[]
                                            for child in children:
                                                try:
                                                    if child.name().lower() in ('python.exe','pythonw.exe','python','python3') and child.environ().get('ZY_BATCH_ABORT')==str(stop_path):
                                                        child.kill();workers.append(child)
                                                except psutil.NoSuchProcess:pass
                                            psutil.wait_procs(workers,timeout=2)
                                            proc.kill()
                                        finally:
                                            if proc.poll() is None:
                                                try:parent.resume()
                                                except psutil.NoSuchProcess:pass
                                except psutil.NoSuchProcess:pass
                                except Exception as err:
                                    time.sleep(.5)
                                    self.q.put(('batch_progress',dict(run_id=uid,detail='停止失败，继续监控 '+str(err))))
                                continue
                        try:
                            current=action_path if blocker and not path.exists() else path
                            stamp=(current,current.stat().st_mtime_ns)
                            if stamp!=last:
                                r=read(current)
                                if r.get('run_id')==uid:self.q.put(('action_progress' if current==action_path else 'batch_progress',r));last=stamp
                        except (OSError,ValueError):pass
                        time.sleep(.7)
                if blocker and not path.exists():
                    r=read(action_path)
                    if r.get('run_id')!=uid or not r.get('finished_at'):raise RuntimeError('操作未结束，请查看报告。')
                    if blocker in ('park','unsent') and r.get('status')=='completed':
                        raise RuntimeError('旧任务已暂存，批次未启动。请点“开始 / 继续全流程”。')
                    self.q.put(('action_done',r));return
                r=read(path)
                if r.get('run_id')!=uid or not r.get('finished_at'):raise RuntimeError('未收到本批完整结束报告；可能已有操作，请核对后再启动。')
            except Exception as e:r={'run_id':uid,'status':'stopped','error':str(e),'limit':limit,'completed_count':0}
            if stop_path.exists():
                try:
                    last_report=read(path)
                    if last_report.get('run_id')==uid:r=last_report
                except Exception:pass
                r.update(status='operator_stopped',error='已停止本地批次。已发请求可能仍在执行，继续前请核对当前商品。')
            self.q.put(('action_done' if blocker and not path.exists() else 'batch_done',r))
        self.root.after(350,lambda:threading.Thread(target=work,daemon=True).start())
    def abort_batch(self):
        if not self.batch_id:return
        try:
            self.abort_path.touch()
            self.request_batch_stop()
            self.abort_button.config(state='disabled')
            self.summary.set('正在终止当前批次，请等待进程退出。保留已保存的图片和文案。')
        except OSError as exc:messagebox.showerror('停止失败',str(exc),parent=self.root)

    def request_batch_stop(self):
        if not self.batch_id:return
        try:
            path=ROOT/'data'/'batch_stop_requests'/(self.batch_id+'.request')
            path.parent.mkdir(parents=True,exist_ok=True);path.touch()
            self.batch_stop_button.config(state='disabled')
            self.logline('已请求在当前商品结束后停止。不会强行中断发送或提交。')
            self.summary.set('停止已请求：等待当前商品到达安全结束点。')
        except Exception as e:messagebox.showerror('停止请求失败',str(e),parent=self.root)
    def render_batch(self,r):
        from batch_workflow import PHASES
        total=r.get('target_count') or r.get('limit') or '全部';completed=r.get('completed_count',0);pid=r.get('current_product_id','—')
        phase=PHASES.get(r.get('phase'),r.get('phase','检查'))
        detail=r.get('error') or r.get('detail','')
        if r.get('elapsed') and r.get('status')=='running' and r.get('phase') in ('image_recheck','image_confirm','image_send','image_generate','image_download','image_return','image_submit','copy'):detail+=' · 本阶段 '+str(r['elapsed'])+' 秒'
        self.summary.set(f'连续处理 {completed}/{total} 已完成 · 商品 {pid} · {phase}'+(' | '+detail if detail else ''))
        if r.get('status')=='stopped':self.show_blocker(r)
        for item in self.tree.get_children():self.tree.delete(item)
        for row in r.get('products',[]):
            im={'completed':'完成','reused':'旧状态已核实','pending':'待处理'}.get(row.get('image'),'待处理')
            co={'paste_pending':'粘贴未通过，待补','source_missing':'缺少采集资料，跳过','completed':'完成','reused':'旧状态已核实','pending_review':'提交待复核','preserved':'保留已有文案','pending':'待处理'}.get(row.get('copy'),'待处理')
            if row.get('image')=='reused':im='已核对数量' if row.get('live_count_checked') else '沿用历史记录'
            if row.get('status') == 'skipped':
                if row.get('skip_phase')=='manual':im=co='手动跳过'
                if row.get('image') == 'pending' and str(row.get('skip_phase', '')).startswith('image'):
                    im = '跳过'
                if row.get('skip_phase') == 'copy' and co == '待处理':
                    co = '跳过'
            if row.get('product_id') == pid and r.get('status') == 'stopped':
                if str(r.get('phase', '')).startswith('image') and im == '待处理':
                    im = '暂停'
                elif r.get('phase') == 'copy' and co == '待处理':
                    co = '暂停'
            tag = {'completed': 'done', 'stopped': 'stop'}.get(row.get('status'), 'todo')
            label = f"{row.get('index')} · {row.get('product_id')}"
            self.tree.insert('', 'end', values=(label, f'图片：{im} | 文案：{co}'), tags=(tag,))
        self.tree.yview_moveto(1)
    def start_source_only(self):
        if self.busy:return
        cfg=read_config()
        if not cfg['exe'].strip():messagebox.showwarning('缺少设置','请先配置智赢 EXE 路径。');return
        self.run_copy_child(source_only=True)
    def start_copy_test(self):
        if self.busy:return
        cfg=read_config()
        if not cfg['exe'].strip():messagebox.showwarning('缺少设置','请先配置智赢 EXE 路径。');return
        if self.prompt_text('copy')!=self.saved_prompts['copy'] and not self.save_prompt('copy'):return
        self.run_copy_child(test_only=True)
    def start_copy(self):
        if self.busy:return
        cfg=read_config()
        if not cfg['exe'].strip():messagebox.showwarning('缺少设置','请先在基础路径设置中保存智赢 EXE 路径。');return
        if self.prompt_text('copy')!=self.saved_prompts['copy'] and not self.save_prompt('copy'):return
        self.run_copy_child()
    def resume_copy(self):
        if self.busy:return
        self.run_copy_child(recover_only=True)
    def manual_copy_reply(self,r):
        """Only open an input for an identified sent-but-unread task.
        Child re-identifies the selected ERP item and validates reply markers."""
        panel=tk.Toplevel(self.root);panel.title('手动恢复当前商品文案');panel.geometry('800x520');panel.transient(self.root);panel.grab_set()
        ttk.Label(panel,text='商品 '+str(r.get('product_id',''))+' / ASIN '+str(r.get('asin','')),font=('Microsoft YaHei UI',13,'bold')).pack(anchor='w',padx=12,pady=10)
        ttk.Label(panel,text='从本商品原豆包回复复制完整内容（含本次首尾核对标记），不要复制提示词，不重新发送。程序将复查当前商品后再核对标记。',wraplength=740).pack(anchor='w',padx=12)
        tb=tk.Text(panel,wrap='word');tb.pack(fill='both',expand=True,padx=12,pady=10)
        def go():
            text=tb.get('1.0','end-1c')
            if not text.strip():messagebox.showwarning('缺少回复','请粘贴完整回复。',parent=panel);return
            panel.destroy();self.run_copy_child(resume_text=text,recover_only=True)
        ttk.Button(panel,text='校验并恢复回填',command=go,style='Accent.TButton').pack(fill='x',padx=12,pady=(3,10))
    def supplement_keywords(self):
        if self.busy:return
        if messagebox.askyesno('旧商品补关键词',
            '仅适用于旧版已提交过四项文案的商品。请先在智赢关闭并重新打开同一商品，确认原产品标题、短标题、五点、产品描述均已保存，关键词为空。\n\n您是否已重新打开并核实，允许程序仅补关键词、再点击确认提交一次？',
            parent=self.root):
            self.run_copy_child(supplement_only=True)
    def run_copy_child(self,resume_text=None,test_only=False,source_only=False,recover_only=False,supplement_only=False):
        import uuid,time
        run_id=uuid.uuid4().hex;folder=ROOT/'data'/('amazon_source_history' if source_only else 'copy_test_history' if test_only else 'copy_history')/run_id
        self.busy=True;self.set_prompt_enabled(False)
        for b in self.buttons:b.config(state='disabled')
        self.summary.set(('原文采集' if source_only else '文案测试' if test_only else '亚马逊文案')+'：核对当前商品')
        self.logline('启动原文采集：只读取并保存本地 Amazon 原文，不打开AI，不回填、不提交。' if source_only else ('启动文案测试（'+read_config()['copy_ai']+'）：本地保存原文、生成和校验，不回填或提交。') if test_only else '启动独立文案任务，不调用图片流程，不换商品，回填五个英语字段。')
        self.visible_task.begin('原文采集' if source_only else '文案测试' if test_only else '文案任务')
        def work():
            try:
                folder.mkdir(parents=True,exist_ok=True)
                mode='source' if source_only else 'test' if test_only else 'resume' if resume_text is not None else 'supplement' if supplement_only else 'recover' if recover_only else ''
                if resume_text is not None and mode=='resume':(folder/'resume_request.txt').write_text(resume_text,encoding='utf-8')
                r=run_request(ROOT,copy_request(run_id,mode),progress=lambda info,elapsed:self.q.put(('copy_progress',info)) if info else None)
            except Exception as e:r={'status':'interrupted','error':str(e),'run_id':run_id,'test_only':test_only,'source_only':source_only}
            self.q.put(('amazon_source_done' if source_only else 'amazon_copy_test_done' if test_only else 'amazon_copy_done',r))
        self.root.after(400,lambda:threading.Thread(target=work,daemon=True).start())
    def show_copy_test_result(self,r):
        panel=tk.Toplevel(self.root);panel.title('亚马逊原文采集结果' if r.get('source_only') else '已保存文案（回填暂停）' if r.get('status') in ('stopped_before_erp_write','erp_write_incomplete') else '文案测试结果（未回填智赢）');panel.geometry('870x640');panel.minsize(720,500);panel.transient(self.root)
        ttk.Label(panel,text='商品 '+str(r.get('product_id',''))+' / ASIN '+str(r.get('asin','')),font=('Microsoft YaHei UI',13,'bold')).pack(anchor='w',padx=12,pady=(12,4))
        ttk.Label(panel,text='仅预览和复制；请核对商品编号及英语字段。此窗口不会执行新的写入或图片任务。').pack(anchor='w',padx=12)
        if r.get('source_saved'):
            ttk.Label(panel,text='原文已保存：'+str(r.get('source_file','')),wraplength=820).pack(anchor='w',padx=12,pady=(3,0))
        else:ttk.Label(panel,text='尚未核实原文文件保存成功。').pack(anchor='w',padx=12,pady=(3,0))
        tabs=ttk.Notebook(panel);tabs.pack(fill='both',expand=True,padx=12,pady=10)
        src=r.get('source') or {};res=r.get('result') or {}
        original='原标题：\n'+str(src.get('title') or '（未读取到原标题）')+'\n\n原五点描述：\n'+'\n'.join(str(x) for x in src.get('bullets',[]))+'\n\n原产品描述：\n'+str(src.get('description') or '（未读取到原产品描述）')
        if not src.get('bullets'):original+='\n\n提示：未读取到原五点描述。'
        if not src.get('description'):original+='\n提示：未读取到原产品描述。'
        from copy_contract_v39 import result_text,field_values
        output=result_text(res)+'\n\nKeywords:\n'+field_values(res)['txtKeys'] if res else ''
        short=str(res.get('short_title',''));long=str(res.get('long_title',''))
        if res:ttk.Label(panel,text=f'短标题 {len(short)}/75 ｜ 长标题 {len(long)}/125 ｜ 合计 {len(short)+len(long)}/200').pack(anchor='w',padx=12)
        for label,content in [('Amazon 原文',original)]+([] if r.get('source_only') else [('AI 英文文案',output if res else '尚未获得通过校验的文案。'),('本次组合提示词',str(r.get('prompt') or '尚未准备本次提示词。'))]):
            page=ttk.Frame(tabs);tabs.add(page,text=label);page.columnconfigure(0,weight=1);page.rowconfigure(0,weight=1)
            box=tk.Text(page,wrap='word',font=('Microsoft YaHei UI',11));box.grid(row=0,column=0,sticky='nsew');scroll=ttk.Scrollbar(page,orient='vertical',command=box.yview);scroll.grid(row=0,column=1,sticky='ns');box.config(yscrollcommand=scroll.set);box.insert('1.0',content);box.config(state='disabled')
        if res and not r.get('source_only'):tabs.select(1)
        def copy_output():
            panel.clipboard_clear();panel.clipboard_append(output);panel.update_idletasks()
        def copy_source():
            panel.clipboard_clear();panel.clipboard_append(original);panel.update_idletasks()
        bar=ttk.Frame(panel);bar.pack(fill='x',padx=12,pady=(0,12))
        if src:ttk.Button(bar,text='复制原文',command=copy_source).pack(side='left',padx=(0,6))
        if r.get('source_saved'):
            ttk.Button(bar,text='打开原文目录',command=lambda:self.open_dir((ROOT/r['source_file']).parent)).pack(side='left',padx=(0,6))
        if r.get('prompt'):
            def copy_prompt():
                panel.clipboard_clear();panel.clipboard_append(r['prompt']);panel.update_idletasks()
            ttk.Button(bar,text='复制本次纯文本提示词',command=copy_prompt).pack(side='left',padx=(0,6))
        if res:
            ttk.Button(bar,text='复制全部文案',command=copy_output).pack(side='left')
            fields=ttk.Frame(panel);fields.pack(fill='x',padx=12,pady=(0,8))
            def copy_field(value):
                panel.clipboard_clear();panel.clipboard_append(value);panel.update_idletasks()
            for label,value in [('复制短标题',short),('复制长标题',long),('复制关键词',field_values(res)['txtKeys']),('复制五点描述',field_values(res)['txtBullet']),('复制产品描述',res['product_description'])]:
                ttk.Button(fields,text=label,command=lambda v=value:copy_field(v)).pack(side='left',padx=(0,5))
        ttk.Button(bar,text='关闭',command=panel.destroy).pack(side='right')
    def select_category(self):
        if self.busy:return
        try:
            from task02b import category_names
            from core import write_json
            parent,child=category_names(self.category_parent.get(),self.category_child.get())
            if not read_config()['exe'].strip():raise ValueError('请先配置智赢 EXE 路径。')
            write_json(ROOT/'data'/'category_selection.json',{'parent':parent,'child':child})
        except Exception as e:
            messagebox.showwarning('类目设置',str(e),parent=self.root);return
        self.busy=True;self.set_prompt_enabled(False)
        for b in self.buttons:b.config(state='disabled')
        self.summary.set('正在查找类目：'+parent+'/'+child)
        self.logline('选择类目：'+parent+'/'+child+'；只改变列表筛选，不修改商品。')
        self.visible_task.begin('类目选择')
        def work():
            try:
                report=ROOT/'data'/'task02b_result.json'
                report.unlink(missing_ok=True)
                exe=ROOT/'.venv'/'Scripts'/'python.exe'
                with (ROOT/'data'/'category_selection.log').open('w',encoding='utf-8') as log:
                    proc=subprocess.Popen([str(exe),'-X','utf8','-u','-B',str(ROOT/'task02b.py'),parent,child],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                    try:code=proc.wait(timeout=300)
                    except subprocess.TimeoutExpired:
                        proc.kill();proc.wait();raise RuntimeError('类目搜索超时，已停止')
                result=read(report)
                if code or result.get('status')!='filter_verified_count_observed' or (result.get('parent_category'),result.get('child_category'))!=(parent,child):
                    raise RuntimeError(result.get('error','未能核实所选类目'))
                self.q.put(('category_done',result))
            except Exception as e:self.q.put(('category_done',{'status':'stopped','error':str(e)}))
        self.root.after(400,lambda:threading.Thread(target=work,daemon=True).start())
    def start(self,mode):
        if self.busy:return
        if mode=='browser' and load_browser(ROOT)['browser']=='edge':
            self.busy=True;self.set_prompt_enabled(False)
            for b in self.buttons:b.config(state='disabled')
            self.summary.set('正在核对 Edge 窗口及两个固定标签，请勿切换窗口')
            def probe():
                try:
                    result=subprocess.run([str(ROOT/'.venv'/'Scripts'/'python.exe'),'-B','-X','utf8',str(ROOT/'task04_ads.py')],cwd=ROOT,capture_output=True,encoding='utf-8',errors='replace',timeout=90,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                    text=result.stdout.strip() or result.stderr[-300:] or '未收到 Edge 检测结果'
                except Exception as e:text='网页检测失败，'+str(e)
                self.q.put(('edge_checked',text))
            self.root.after(350,lambda:threading.Thread(target=probe,daemon=True).start())
            return
        if not (ROOT/'data'/'config.json').is_file():messagebox.showwarning('缺少设置','请先在基础路径设置中保存配置。');return
        if mode=='fresh' and not read_config()['exe'].strip():messagebox.showwarning('缺少设置','请先配置智赢 EXE 路径。');return
        if mode in ('fresh','reuse','prepare'):
            # Saved rules are normally already present; silently save changed image rules
            # before the user's explicitly requested one-click run.
            if self.prompt_text('image')!=self.saved_prompts['image'] and not self.save_prompt('image'):return
        self.busy=True;self.set_prompt_enabled(False)
        for b in self.buttons:b.config(state='disabled')
        self.logline('启动 '+mode+('；仅准备本地文件。' if mode=='prepare' else '；主窗口保留在任务栏，屏幕上方显示实时进度，不抢焦点。'))
        self.visible_task.begin('准备任务' if mode=='prepare' else '修图流程')
        def work():
            try:r=run(mode=mode,emit=lambda r:self.q.put(('update',r)));self.q.put(('done',r))
            except Exception as e:self.q.put(('done',{'status':'stopped','mode':mode,'error':str(e)}))
        self.root.after(400,lambda:threading.Thread(target=work,daemon=True).start())
    def poll(self):
        try:
            while True:
                typ,r=self.q.get_nowait()
                if typ=='edge_checked':
                    self.busy=False;self.set_prompt_enabled(True)
                    for b in self.buttons:b.config(state='normal')
                    self.summary.set(r);self.logline(r);self.root.deiconify();self.root.lift()
                    continue
                if typ in ('action_progress','action_done'):
                    if r.get('run_id')!=self.batch_id:continue
                    text=r.get('error') or r.get('detail') or '正在核对旧商品'
                    self.summary.set(text)
                    if typ=='action_progress':continue
                    self.abort_button.config(state="disabled");self.busy=False;self.batch_id=None;self.protection_button(None)
                    self.set_prompt_enabled(True);self.visible_task.finish()
                    for b in self.buttons:b.config(state='normal')
                    self.refresh();self.logline(text);self.root.deiconify();self.root.lift()
                    if r.get('action')=='manual_saved' and r.get('status')=='completed':
                        messagebox.showinfo('已核对图片数量',text,parent=self.root)
                    if r.get('status')!='completed':
                        messagebox.showwarning('旧任务未处理',text+'\n\n请核对商品编号和旧记录，原批次断点已保留。',parent=self.root)
                    continue
                if typ in ('batch_progress','batch_done'):
                    if r.get('run_id')!=self.batch_id:continue
                    self.render_batch(r)
                    if typ=='batch_progress':continue
                    self.abort_button.config(state="disabled");self.busy=False;self.batch_id=None;self.protection_button(r)
                    self.set_prompt_enabled(True);self.visible_task.finish()
                    for b in self.buttons:b.config(state='normal')
                    text={'completed':'本轮连续处理完成。','visible_boundary':'已到安全边界，未确认下一商品。','operator_stopped':'已按请求停止，不再处理新商品。'}.get(r.get('status'),'连续任务安全停止，未自动重试。')
                    if r.get('manual_detail') and r.get('status')=='completed':text='本次仅处理已选商品，未自动切换。'
                    if r.get('skipped_count'):
                        text+=' 跳过 '+str(r['skipped_count'])+' 件。'
                        if r.get('manual_detail'):text+=str((r.get('products') or [{}])[-1].get('skip_reason',''))
                    self.summary.set(text+' 已完成 '+str(r.get('completed_count',0))+'/'+str(r.get('target_count') if r.get('target_count') is not None else r.get('limit') or '全部')+' 件。'+str(r.get('error','')))
                    self.logline(self.summary.get()+'\n报告：data/batch_history/'+str(r.get('run_id'))+'/report.json')
                    self.root.deiconify();self.root.lift()
                    continue
                if typ=='copy_progress':
                    labels={'fetch_amazon':'读取 Amazon 原文','load_amazon_in_browser':'在浏览器打开和读取 Amazon','load_amazon_dom':'通过 Amazon 扩展采集原文（等待目标页面）','save_amazon_source':'保存亚马逊原文文件','source_complete':'原文保存完成','prepare_copy_prompt':'组合原文和提示词','prepare_ai':'准备独立文案 AI 网页','paste_ai':'直接粘贴文案并核对当前输入框','send_ai':'发送前复核并发送AI任务','wait_ai_reply':'等待文案完成','return_erp':'核对原智赢商品','resume_return_erp':'恢复文案回填','inspect_erp_fields':'核对五个英语输入框','write_erp':'回填五个文字框','submit_erp':'确认提交','await_save_confirmation':'等待保存确认','complete':'文案完成','test_complete':'文案测试完成（未保存）'}
                    msg=('【原文采集】' if r.get('source_only') else '【文案测试】' if r.get('test_only') else '')+labels.get(r.get('phase'),r.get('phase','文案运行中'))+(' · 商品 '+str(r['product_id']) if r.get('product_id') else '')+(' · 已等 '+str(r['wait_seconds'])+' 秒' if 'wait_seconds' in r else '')
                    if r.get('phase')=='load_amazon_dom':
                        state=(r.get('browser_source_diagnostics') or {}).get('bridge_phase')
                        msg+=' | '+{'waiting_extension':'等待扩展连接','extension_connected':'扩展已连接','outdated_extension':'检测到旧扩展，请重新加载1.3.0','waiting_navigation':'等待目标商品','waiting_page_load':'等待网页加载','waiting_fields':'等待指定DOM字段','waiting_title':'等待可见商品标题','target_tab_ready':'已定位目标商品标签','ambiguous_title':'发现多个不同标题，正在等待唯一正式标题','ambiguous_sections':'五点或描述区域重复，等待唯一范围','waiting_dom':'读取网页原文','waiting_stable':'核对文案稳定','waiting_optional_sections':'已取得部分原文，短暂等待其他字段','waiting_any_field':'等待任意一个有效原文字段','dom_verified':'原文已核实'}.get(state,str(state or ''))
                        available=(r.get('browser_source_diagnostics') or {}).get('available_sections')
                        if type(available) is int:msg+=' | 已读取 '+str(available)+'/3 项'
                    if r.get('phase') in ('paste_ai','send_ai') and r.get('draft_step'):
                        msg+=' | '+{'before_paste':'核实当前草稿为空','after_paste':'核对已粘贴的全文','before_send':'发送前核对全文'}.get(r['draft_step'],r['draft_step'])
                    if r.get('phase')=='wait_ai_reply':
                        state=(r.get('doubao_reply_diagnostics') or {}).get('state')
                        msg+=' | '+{'waiting_extension':'等待回复读取扩展','waiting_tab':'等待固定文案对话','ambiguous_tab':'存在重复的文案标签','waiting_reply':'等待本次完整回复','generating':'豆包仍在生成','waiting_stable':'已找到本次回复，核对稳定性','verified':'本次回复已核实','invalid_reply':'已找到标记，核对四段格式'}.get(state,r.get('last_reply_check',''))
                    if r.get('phase') in ('inspect_erp_fields','write_erp','await_save_confirmation') and r.get('current_erp_field'):
                        field={'txtTitle':'产品标题','txtBrief':'短标题','txtKeys':'关键词','txtBullet':'要点说明','txtIntro':'产品描述'}.get(r['current_erp_field'],r['current_erp_field'])
                        state={'locating':'定位','locating_for_write':'定位待填框','reading':'读取当前内容','verified':'已核实','unreadable':'无法确认','label_verified':'英语标签已核实','label_unverified':'英语标签核对失败','pasting':'正在粘贴','paste_wait':'等待编辑器接收','paste_retry':'已确认未生效，尝试备用输入','paste_verified':'粘贴且核验成功','paste_mismatch':'实际内容不一致，已停止','paste_failed':'有限尝试仍未生效'}.get(r.get('erp_field_state'),'')
                        msg+=' | '+field+' '+state
                        fd=(r.get('erp_field_diagnostics') or {}).get(r['current_erp_field'],{})
                        if r.get('phase')=='write_erp' and fd.get('paste_attempt'):msg+=' · 第'+str(fd['paste_attempt'])+'次 · '+str(len(r.get('written_fields') or []))+'/5 框已核实'
                    if r.get('phase')=='await_save_confirmation':
                        state=(r.get('save_diagnostics') or {}).get('state')
                        msg+=' | '+{'loading':'智赢正在提交产品数据','foreground_wait':'等待智赢恢复前台','ui_completed':'已观察到保存流程完成','timeout_unverified':'保存结果尚未核实','save_error':'出现保存错误'}.get(state,'已点击一次，核对保存状态')
                    routes={'retry_unsent':'上次未发送，正常重试','ready_to_fill':'复用已生成文案','partial_write':'继续未完成字段','await_reply':'只找原回复，不重发','supplement_keywords':'仅补旧关键词，不重新生成','new':'新商品'}
                    if r.get('task_route') in routes:msg+=' | '+routes[r['task_route']]
                    moves=(r.get('hover_diagnostics') or {}).get('move_count',0)
                    if moves:msg+=' | 鼠标安全移开 '+str(moves)+' 次'
                    if r.get('platform'):msg+=' | '+r['platform']
                    self.summary.set(msg);self.render_copy_progress(r);self.logline(msg);continue
                if typ=='amazon_source_done':
                    self.render_copy_progress(r)
                    self.busy=False;self.set_prompt_enabled(True);self.visible_task.finish()
                    for b in self.buttons:b.config(state='normal')
                    self.root.deiconify();self.root.lift()
                    ok=r.get('status')=='amazon_source_saved' and r.get('source_saved')
                    missing=r.get('source_missing_sections') or []
                    text=('亚马逊原文已保存。'+(' 部分原文未读取到，已标记。' if missing else '')) if ok else '亚马逊原文采集失败：'+str(r.get('error','请查看报告。'))
                    self.summary.set(text);self.logline(text+'\n报告：data/amazon_source_result.json')
                    if r.get('source'):self.show_copy_test_result(r)
                    if not ok:messagebox.showwarning('原文未保存',text+'\n报告：data/amazon_source_result.json',parent=self.root)
                    continue
                if typ=='amazon_copy_test_done':
                    self.render_copy_progress(r)
                    self.busy=False;self.set_prompt_enabled(True);self.visible_task.finish()
                    for b in self.buttons:b.config(state='normal')
                    self.root.deiconify();self.root.lift()
                    ok=r.get('status')=='copy_test_passed'
                    text='文案测试通过：已取得并校验 AI 文案，原文已本地保存，未回填、未提交。' if ok else '文案测试未完成（'+str(r.get('platform','平台未读取'))+' / '+str(r.get('phase','阶段未知'))+'）：'+str(r.get('error','请查看报告。'))+'。未回填、未提交。'
                    if not ok and r.get('source_saved'):text+=' 亚马逊原文已保存。'
                    self.summary.set(text);self.logline(text+'\n报告：data/amazon_copy_test_result.json')
                    if ok or r.get('source'):self.show_copy_test_result(r)
                    if not ok:messagebox.showwarning('文案测试结果',text+'\n报告：data/amazon_copy_test_result.json',parent=self.root)
                    continue
                if typ=='amazon_copy_done':
                    self.render_copy_progress(r)
                    self.busy=False;self.set_prompt_enabled(True);self.visible_task.finish()
                    for b in self.buttons:b.config(state='normal')
                    self.root.deiconify();self.root.lift()
                    status=r.get('status')
                    text={'submission_ui_completed':'五项文案已核对，并观察到智赢提交界面完成；未获取服务器保存回执。','submit_dispatched_unverified':'五个文案框已核验，已点击确认提交一次；保存结果待人工核实。不要重复提交。','blocked_previous_task':'当前商品存在需核实的历史步骤，本次未重复发送/提交。','already_saved':'当前商品文案曾观察到提交界面完成，本次未重复处理。','no_recoverable_task':'当前商品暂无可恢复的已生成文案。','ai_outcome_unverified':'AI 已有发送意图或发送结果未核实；勿重发。可使用文案恢复回填。','erp_write_incomplete':'回填未全部完成；已保留原文案及已核验字段。请按具体失败原因处理，不必重新生成。','stopped_before_send':'文案任务在发送前停止。','stopped_before_erp_write':'文案已完整保存，回填前检查失败（未写入）。请按下方具体原因处理，不必重新生成。','resume_stopped':'恢复停止。'}.get(status,'文案任务停止。')
                    self.summary.set(text);self.logline(text+' '+str(r.get('error',''))+'\n报告：data/amazon_copy_result.json')
                    if "标题长度无法安全调整" in str(r.get("error","")):
                        text="已读取回复，标题超长，未回填。请核对标题，勿重新发送。"
                        self.summary.set(text)
                    if status=='erp_write_incomplete' and not r.get('submit_intent'):
                        text='商品 '+str(r.get('product_id',''))+' · 工作台尚未点击提交。若已手动保存，请勿重提。否则用“文案：仅恢复当前商品”核对并继续。'
                        self.summary.set(text)
                    report_id=r.get('resume_run_id') or r.get('run_id') or ''
                    detail=text+'\n商品 '+str(r.get('product_id','未识别'))+'\n'+str(r.get('error',''))+'\n本次报告：data/copy_history/'+str(report_id)+'/report.json'
                    if status in ('submission_ui_completed','already_saved'):
                        self.summary.set('商品 '+str(r.get('product_id',''))+(' · 五项文案已核对，智赢界面已完成提交。' if status=='submission_ui_completed' else ' · 文案已有完成记录，未重复提交。'))
                        continue
                    if r.get('can_import_reply') and status in ('blocked_previous_task','ai_outcome_unverified'):
                        if messagebox.askyesno('需要原回复',detail+'\n\n是否手动粘贴本次完整AI回复？',parent=self.root):self.manual_copy_reply(r)
                    elif status in ('stopped_before_erp_write','erp_write_incomplete') and r.get('format_validated') and r.get('result'):
                        if messagebox.askyesno('文案已保存 · 回填尚未完成',detail+'\n\n请先核对智赢当前商品与英语标签，勿连续点击重跑。是否查看本次已生成的文案（可分项复制，不重新生成）？',parent=self.root):
                            self.show_copy_test_result(r)
                    else:messagebox.showinfo('文案任务结果',detail,parent=self.root)
                    continue
                if typ=='category_done':
                    self.busy=False;self.set_prompt_enabled(True)
                    for b in self.buttons:b.config(state='normal')
                    ok=r.get('status')=='filter_verified_count_observed'
                    self.summary.set('类目已选择：'+r.get('parent_category','')+'/'+r.get('child_category','')+'，共 '+str(r.get('count',0))+' 个商品。请在智赢选择目标商品。' if ok else '类目选择停止：'+r.get('error',''))
                    self.logline(self.summary.get()+'\n报告：data/task02b_result.json')
                    if not ok:self.root.deiconify()
                    continue
                if typ=='auto_done':
                    self.busy=False;self.set_prompt_enabled(True)
                    for b in self.buttons:b.config(state='normal')
                    try:self.render(latest_report(ROOT))
                    except Exception:pass
                    self.logline('自动修图：'+str(r.get('status'))+' '+str(r.get('send_error',r.get('error','')))+'\n报告：data/auto_draft_result.json')
                    ok=image_step_ok('image_send',r)
                    if ok:self.summary.set('只读复核原结果。' if r.get('send_origin')=='external_result_verified' else '已执行发送一次，正在核对生成状态。')
                    elif r.get('phase')=='send_not_ready':
                        gate={'prompt_footer_not_matched':'提示词末行未完整显示','attachment_outline_not_matched':'附件轮廓未识别','attachment_count_mismatch':'附件数量不匹配','attachment_upload_not_clear':'附件仍在加载或状态不明','send_button_not_matched':'发送按钮未识别','send_button_not_blue':'发送按钮未就绪','toolbar_not_matched':'输入框工具栏未识别','composer_border_not_matched':'输入框边框未识别','send_button_wrong_location':'按钮位置不确定','attachment_position_invalid':'附件位置不确定','ambiguous_send_buttons':'多个按钮候选'}.get(r.get('send_failed_gate'),'发送条件未核实')
                        self.summary.set('未发送：'+gate+'。请保留原草稿；可用继续当前任务（恢复），不会重复粘贴。')
                    elif r.get('paste_dispatched') and not r.get('prompt_paste_intent'):self.summary.set('附件数量或上传状态未核实，已停止；没有粘贴提示词或发送。'+str(r.get('error','')))
                    else:self.summary.set('自动发送未确认；查看豆包及报告，勿重复粘贴或发送。')
                    if ok:self.start_generation_watch(r,resume=r.get('send_origin')=='external_result_verified')
                    else:self.root.deiconify()
                    continue
                if typ=='generation_done':
                    self.busy=False;self.set_prompt_enabled(True)
                    for b in self.buttons:b.config(state='normal')
                    try:self.render(latest_report(ROOT))
                    except Exception:pass
                    self.logline('生成检测：'+str(r.get('status'))+' '+str(r.get('error',''))+'\n报告：data/generation_result.json')
                    if image_step_ok('image_generate',r) and 1<=r.get('count',0)<=20 and r.get('platform')=='豆包':
                        self.start_visual_download(r,manual=r.get('completion_basis')=='operator_selected_current_chat');continue
                    self.summary.set('已观察到生成完成标志；超出自动下载范围或非豆包页面，请手动下载后批量添加。' if r.get('status')=='completion_observed' else '生成监控未确认（未关闭豆包）；选中原对话后点击继续当前任务（恢复），不要重发。')
                    self.root.deiconify()
                    continue
                if typ=='download_done':
                    self.busy=False;self.set_prompt_enabled(True)
                    for b in self.buttons:b.config(state='normal')
                    try:self.render(latest_report(ROOT))
                    except Exception:pass
                    self.logline('方案B 下载：'+str(r.get('status'))+' '+str(r.get('error',''))+'\n报告：data/visual_download_result.json')
                    if image_step_ok('image_download',r):
                        self.logline('下载结束，开始核对本批归档并自动添加至原商品。')
                        self.return_images(automatic=True,download_report=r)
                        continue
                    self.summary.set('方案B未完成（已归档 '+str(r.get('downloaded_count',0))+' 张）：'+str(r.get('error',''))+'。豆包保留，不重发、不自动添加。')
                    self.root.deiconify()
                    continue
                if typ=='return_done':
                    self.busy=False;self.set_prompt_enabled(True)
                    for b in self.buttons:b.config(state='normal')
                    try:self.render(latest_report(ROOT))
                    except Exception:pass
                    self.logline('智赢回传：'+str(r.get('status'))+' '+str(r.get('error',''))+'\n报告：data/erp_return_result.json')
                    if image_step_ok('image_return',r):
                        self.start_erp_submit(r);continue
                    ok=r.get('status') in ('dispatch_intent','dispatched_unverified','existing_additions_observed')
                    if r.get('status')=='stopped_before_dispatch':
                        self.summary.set('添加前安全停止：'+str(r.get('error',''))+'。已下载图片保留，修复后可继续当前任务（恢复），不用重发。')
                    else:
                        self.summary.set('发现已有橙框图或上传结果不确定；未重复添加、未提交，请查看智赢。' if ok else '回传未确认，请查看报告；不要重复上传。')
                    self.root.deiconify()
                    continue
                if typ=='submit_done':
                    self.busy=False;self.set_prompt_enabled(True)
                    for b in self.buttons:b.config(state='normal')
                    try:self.render(latest_report(ROOT))
                    except Exception:pass
                    self.logline('智赢确认提交：'+str(r.get('status'))+' '+str(r.get('error',''))+'\n报告：data/erp_submit_result.json')
                    if r.get('status')=='submission_count_accepted':self.summary.set('图片数量为原图两倍，按设置继续；图片内容及服务器保存未核实。')
                    else:self.summary.set('本商品图片保存界面核验完成，原图保留；未发布到平台。' if r.get('status')=='submission_ui_completed' else '提交未核实：'+str(r.get('error',''))+'。请查看智赢和报告，勿重复点击。')
                    self.root.deiconify()
                    if r.get('status') in ('submission_count_accepted','submission_ui_completed') and r.get('job_id') and r.get('product_id'):
                        self.offer_copy(r['product_id'],r['job_id'])
                    continue
                self.render(r)
                if typ=='update':self.logline(r.get('updated_at','')+' · '+r.get('phase','')+' · '+r.get('status',''))
                else:
                    self.busy=False;self.set_prompt_enabled(True)
                    for b in self.buttons:b.config(state='normal')
                    self.logline('结束：'+r.get('status','')+' '+r.get('error','')+'\n报告：data/workflow_integrated_result.json');self.root.title('智赢跨境 · '+('本地流程完成' if r.get('status') in ('local_workflow_complete','prepared_only') else '运行停止')+' · V1.12.57')
                    if r.get('mode')=='prepare':self.root.deiconify()
                    elif r.get('status')=='local_workflow_complete' and r.get('mode') in ('fresh','reuse'):
                        self.logline('原图及网页准备完成，进入当前修图流程。')
                        self.start_auto_draft()
                    elif r.get('status')=='stopped':self.root.deiconify()
        except queue.Empty:pass
        if self.busy and self.visible_task.mode in ('修图流程','准备任务'):
            try:
                from datetime import datetime,timezone
                r=read(ROOT/'data'/'workflow_integrated_result.json')
                if r.get('status')=='running':
                    phase=r.get('phase',''); step=r.get('steps',{}).get(phase,{})
                    name={'archive':'task03e6_run.json','browser':'task04b86_result.json'}.get(phase)
                    if name:
                        sub=read(ROOT/'data'/name)
                        if phase=='archive' and sub.get('phase') in ('detail','copy'):
                            name='task03abc_result.json' if sub.get('phase')=='copy' else 'task02f2_result.json'
                            try:sub=read(ROOT/'data'/name)
                            except Exception:pass
                        elapsed=sub.get('elapsed_seconds',0); status=sub.get('phase','')
                        self.summary.set('运行中 · '+phase+' / '+status+' · '+str(elapsed)+' 秒（查看时请勿抢占目标窗口）')
            except Exception:pass
        try:
            if self.busy:self.visible_task.update(self.summary.get())
            else:self.visible_task.finish()
            request=ROOT/'data'/'workbench_show.request'
            if request.exists():
                request.unlink(missing_ok=True)
                # Re-launch while idle brings the existing window forward.
                # During native input, leave the visible progress panel intact.
                if not self.busy:self.root.deiconify();self.root.lift()
        except Exception:pass
        self.root.after(250,self.poll)
    def start_auto_draft(self,resume=False):
        if self.busy:return
        import uuid
        from image_stage import load_job
        from batch_paste import marker
        from auto_draft import REPORT,load_state,can_resume_send
        try:
            c=load_job(ROOT)
            if c['platform']!='豆包' or load_browser(ROOT)['browser'] not in ('adspower','edge'):raise ValueError('自动草稿请使用豆包和 Edge 或 SunBrowser。')
            if resume:
                if not can_resume_send(load_state(c)):raise ValueError('没有明确未发送的草稿，禁止重复发送。')
            elif marker(c).exists() or load_state(c) is not None:
                self.root.deiconify();self.summary.set('本批已有操作记录，不重复上传或发送。请查看原豆包对话；生成图准备好后批量添加。');return
        except Exception as e:
            self.root.deiconify();self.summary.set(str(e));self.logline(str(e));return
        self.busy=True;self.set_prompt_enabled(False)
        for b in self.buttons:b.config(state='disabled')
        self.summary.set('图片对话 → 粘贴图片 → 等待全部图片上传进度消失 → 提示词 → 自动发送；无需输入数量。');self.visible_task.begin('图片草稿')
        uid=uuid.uuid4().hex
        def work():
            try:
                r=run_request(ROOT,image_request('image_send',image_ref(c,uid),resume=resume))
            except Exception as e:
                r={'version':'V1.12.57','stage':'auto_draft','run_id':uid,'job_id':c['job'].name,'product_id':c['product_id'],'count':c['count'],'status':'worker_outcome_unverified','error':str(e),'generation_submitted':False}
                # Keep the worker's on-disk durable report intact; this is a UI notification only.
            self.q.put(('auto_done',r))
        self.root.after(250,lambda:threading.Thread(target=work,daemon=True).start())
    def start_generation_watch(self,draft,resume=False):
        """Automatically continue after a fresh Send. No navigation or second Send."""
        if self.busy:return
        from generation_watch import REPORT
        self.busy=True;self.set_prompt_enabled(False)
        for b in self.buttons:b.config(state='disabled')
        self.visible_task.begin('图片生成检测');self.summary.set('只读复核原对话结果，不重新上传或发送。' if resume else '核对本次发送后的生成状态和批次标记。')
        def work():
            try:
                r=run_request(ROOT,image_request('image_generate',draft,resume=resume))
            except Exception as e:
                r={'status':'generation_unconfirmed','job_id':draft['job_id'],'run_id':draft['run_id'],'error':str(e)}
            self.q.put(('generation_done',r))
        self.root.after(250,lambda:threading.Thread(target=work,daemon=True).start())
    def download_current(self):
        if self.busy:return
        from image_stage import load_job,require
        from auto_draft import load_state
        try:
            c=load_job(ROOT);a=load_state(c)
            require(1<=c['count']<=20 and c['platform']=='豆包','方案B支持豆包1至20张轮播试运行。')
            require(a and a.get('send_dispatched') is True and a.get('status')=='send_dispatched_unverified','当前商品无已发送任务。')
            require(not (c['job']/'visual_download.json').exists() or not read(c['job']/'visual_download.json').get('click_intent'),'本批已有下载点击记录，请查看下载目录或报告，不重复点击。')
            gp=c['job']/'generation.json';g=read(gp) if gp.exists() else {}
            bound=g.get('conversation_id')
            if c['count']>1:require(bound,'本批尚无正式对话绑定，请先继续当前任务（恢复）。')
            hint=('\n本任务对话编号：'+str(bound)) if bound else ''
            if not messagebox.askyesno('方案B 本批下载','请先在原浏览器 选中当前商品已生成完成的图片对话。确认不是历史商品或文案页。'+hint+'\n每张图只点击下载一次，不发送；仅本批正式会话且全部文件核验成功时自动添加至智赢。是否开始？',parent=self.root):return
            self.start_visual_download(a,manual=True)
        except Exception as e:messagebox.showwarning('方案B 下载停止',str(e),parent=self.root)
    def start_visual_download(self,r,manual=False):
        if self.busy:return
        self.busy=True;self.set_prompt_enabled(False)
        for b in self.buttons:b.config(state='disabled')
        self.visible_task.begin('图片下载');self.summary.set('方案B：自动露出图片、逐张验证下载原图按钮；多张将自动翻轮播。')
        def work():
            try:
                out=run_request(ROOT,image_request('image_download',r,manual=manual))
            except Exception as e:out={'status':'download_outcome_unverified','error':str(e)}
            self.q.put(('download_done',out))
        self.root.after(250,lambda:threading.Thread(target=work,daemon=True).start())
    def refresh_draft_report(self):
        try:
            from image_stage import load_job
            from draft_flow import publish
            return publish(load_job(ROOT))
        except Exception as e:self.logline('修图阶段记录：'+str(e))
    def resume_draft(self):
        if self.busy:return
        from image_stage import load_job
        from draft_flow import status
        try:
            c=load_job(ROOT);r=status(c)
            if r['next_action']=='paste':self.start_auto_draft();return
            from auto_draft import load_state,can_resume_send
            a=load_state(c)
            if can_resume_send(a):
                if c.get('fixed_chat_id') and c.get('image_turn_token'):
                    self.start_auto_draft(resume=True);return
                if messagebox.askyesno('恢复原草稿','请先在原浏览器 中选中本批未发送的豆包对话，确认图片和提示词仍在原输入框中。若已经发送，请选否。仅重新检测发送，不粘贴。是否恢复？',parent=self.root):self.start_auto_draft(resume=True)
                return
            dp=c['job']/'visual_download.json'
            if dp.exists() and read(dp).get('click_intent'):
                d=read(dp)
                if d.get('status')=='download_file_observed':self.return_images(automatic=True,download_report=d)
                else:self.summary.set('本批已有下载点击记录，禁止重复点击。请查看下载文件及原报告。')
                return
            if a and a.get('send_dispatched') is True and a.get('status')=='send_dispatched_unverified' and not (r.get('manual_submission_confirmed') or r.get('return_authorized')):
                gp=c['job']/'generation.json';g=read(gp) if gp.exists() else {}
                if g.get('status')=='completion_observed':
                    if 1<=c['count']<=20 and c['platform']=='豆包':
                        from generation_watch import automatic_completion
                        if automatic_completion(g):self.start_visual_download(g)
                        else:self.download_current()
                    else:self.summary.set('本批已观察到生成完成；超出自动下载范围，请手动下载后批量添加。')
                    return
                if g and g.get('status')!='generation_unconfirmed':
                    self.summary.set('上一监控尚未明确结束，请查看任务报告；不要重发。');return
                if messagebox.askyesno('恢复本次生成','请确认原浏览器 当前选中的正式豆包对话就是本商品已发送的对话（不是历史商品、空白页或文案页）。程序只继续观察生成和方案B下载，不复制、不粘贴、不发送。是否恢复？',parent=self.root):
                    self.start_generation_watch(a,resume=True)
                return
            if r.get('manual_submission_confirmed') or r.get('return_authorized') or r.get('status') in ('draft_input_dispatched_unverified','send_dispatched_unverified','send_outcome_unverified','send_intent_recorded'):self.return_images();return
            self.summary.set('旧任务已有输入尝试记录。请检查原豆包对话，不自动重发；有本批精修图后可直接添加。')
        except Exception as e:messagebox.showerror('无法继续',str(e),parent=self.root)
    def return_images(self,automatic=False,download_report=None):
        if self.busy:return
        from tkinter import filedialog
        from image_stage import load_job,require
        from erp_return import current, prepare, checked_paths, REPORT
        from draft_flow import status
        from auto_draft import authorize_return
        try:
            c=load_job(ROOT);st=status(c);r=None
            if st.get('manual_submission_confirmed') or st.get('return_authorized'):r=current(c)
            if r and r['status']=='addition_count_observed':
                self.start_erp_submit(r);return
            if r and r['status'] in ('added_confirmed_by_operator','existing_additions_observed','dispatch_intent','dispatched_unverified'):
                self.summary.set('已有添加记录或结果待核实；不再重复上传或自动提交。请查看智赢。');self.logline('回传状态：'+r['status']);self.root.deiconify();return
            if automatic:
                from return_handoff import prepare_automatic
                r=prepare_automatic(c,download_report)
                self.logline('已核验本批 '+str(c['count'])+' 张归档精修图，自动添加至商品 '+c['product_id']+'，无需选择文件。')
            elif r is None:
                require(st.get('manual_submission_confirmed') or st.get('return_authorized') or st.get('status') in ('draft_input_dispatched_unverified','send_dispatched_unverified','send_outcome_unverified','send_intent_recorded'),'尚无已输入的本批修图任务。')
                from visual_download import verified_return_files
                downloaded=verified_return_files(c)
                paths=tuple(str(f) for f in downloaded) if downloaded else filedialog.askopenfilenames(parent=self.root,title=f"选择商品 {c['product_id']} 本批全部精修图（{c['count']} 张）",initialdir=read_config()['download'],filetypes=[('图片','*.png *.jpg *.jpeg *.webp *.bmp')])
                if downloaded:self.logline('方案B：直接使用已绑定本批的归档精修图，不再打开选择文件窗口。')
                if not paths:return
                require(len(paths)==c['count'],'所选图片数量与当前原图数量不符。未上传。')
                if not st.get('manual_submission_confirmed') and not st.get('return_authorized'):authorize_return(c)
                r=prepare(c,paths)
            if not automatic:checked_paths(c,r)
            self.busy=True;self.set_prompt_enabled(False)
            for b in self.buttons:b.config(state='disabled')
            self.summary.set('正在核对主图、自动打开添加窗口及检测新增数量。请勿操作鼠标。');self.visible_task.begin('图片回传')
            def work():
                try:
                    out=run_request(ROOT,image_request('image_return',image_ref(c)))
                except Exception as e:
                    out={'status':'worker_outcome_unverified','error':str(e)}
                self.q.put(('return_done',out))
            self.root.after(350,lambda:threading.Thread(target=work,daemon=True).start())
        except Exception as e:
            if automatic:
                self.busy=False;self.set_prompt_enabled(True)
                for b in self.buttons:b.config(state='normal')
                self.summary.set('自动添加已安全停止：'+str(e)+'。保留归档图片，不重发、不重复添加。')
                self.logline('自动添加停止：'+str(e));self.root.deiconify()
                # Keep a separate diagnostic, never overwrite an earlier ERP dispatch record.
                try:
                    from core import write_json
                    from image_stage import now
                    src=download_report or {}
                    write_json(ROOT/'data'/'auto_return_handoff_result.json',{'version':'V1.12.57','status':'automatic_handoff_blocked','error':str(e)[:500],'updated_at':now(),**{k:src.get(k) for k in ('job_id','run_id','product_id','count','conversation_id','downloaded_count')},'new_upload_dispatched':False})
                except Exception:pass
            else:messagebox.showerror('回传停止',str(e),parent=self.root)
    def start_erp_submit(self,r):
        if self.busy:return
        from image_stage import load_job,require
        from erp_submit import latest, REPORT
        from draft_flow import identity
        try:
            c=load_job(ROOT);identity(c,r);old=latest(c)
            if old and old.get('submit_intent') is True:
                if old.get('status')=='submission_count_accepted':self.summary.set('图片数量已按两倍规则通过；保存状态未核实，不重复提交。')
                else:self.summary.set('本商品已核验提交完成，不再重复提交。' if old.get('status')=='submission_ui_completed' else '已有确认提交点击意图或记录，结果待核实；禁止重复点击。')
                self.logline('提交状态：'+old['status']);self.root.deiconify()
                if old['status'] in ('submission_count_accepted','submission_ui_completed'):self.offer_copy(c['product_id'],c['job'].name)
                return
            require(r.get('status')=='addition_count_observed','新增精修图未确认。')
            self.busy=True;self.set_prompt_enabled(False)
            for b in self.buttons:b.config(state='disabled')
            self.summary.set('已自动添加本批图片；正在核验并点击确认提交，等待智赢保存。请勿操作鼠标。')
            self.visible_task.begin('图片提交')
            def work():
                try:
                    out=run_request(ROOT,image_request('image_submit',image_ref(c)))
                except Exception as e:
                    out={'status':'submit_outcome_unverified','error':str(e)}
                self.q.put(('submit_done',out))
            self.root.after(350,lambda:threading.Thread(target=work,daemon=True).start())
        except Exception as e:
            self.busy=False;self.set_prompt_enabled(True)
            for b in self.buttons:b.config(state='normal')
            self.summary.set('提交停止：'+str(e));self.logline(str(e));self.root.deiconify()
    def image_window(self):
        if self.busy:return
        from image_stage import open_window
        open_window(self.root)
    def external(self,name):
        if self.busy:return
        exe=ROOT/'.venv'/'Scripts'/'pythonw.exe'
        try:subprocess.Popen([str(exe),str(ROOT/name)],cwd=ROOT)
        except Exception as e:messagebox.showerror('启动失败',str(e))
    def open_dir(self,p):
        try:p.mkdir(parents=True,exist_ok=True);os.startfile(str(p))
        except Exception as e:messagebox.showerror('打开失败',str(e))
    def close(self):
        if self.busy:messagebox.showinfo('运行中','请等本次任务结束；关闭总控可能造成中断。');return
        if any(self.prompt_text(k)!=self.saved_prompts[k] for k in ('image','copy')):
            choice=messagebox.askyesnocancel('提示词尚未保存','关闭前保存修改的提示词吗？',parent=self.root)
            if choice is None or (choice and not all(self.save_prompt(k) for k in ('image','copy') if self.prompt_text(k)!=self.saved_prompts[k])):return
        self.visible_task.finish();self.root.destroy()
if __name__=='__main__':
    try:
        with InstanceLock(ROOT/'data'/'workbench_gui.lock'):
            try:
                with InstanceLock(ROOT/'data'/'workbench_batch.lock'):pass
            except AlreadyRunning:
                alert=tk.Tk();alert.withdraw()
                messagebox.showwarning('连续任务运行中','上次连续处理子进程仍在运行。请等待结束，不启动新的自动化任务。',parent=alert)
                alert.destroy();sys.exit(1)
            (ROOT/'data'/'workbench_show.request').unlink(missing_ok=True)
            root=tk.Tk();App(root);root.mainloop()
    except AlreadyRunning:
        # Signal the existing workbench. No duplicate window/automation and
        # no focus-stealing error dialog during an in-progress native action.
        try:(ROOT/'data'/'workbench_show.request').touch()
        except OSError:pass
