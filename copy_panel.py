"""Separate copywriting desk: source review, one combined prompt, result validation."""
import json,tkinter as tk
from tkinter import ttk,messagebox
from copy_stage import FIELDS,KEYS,compose_prompt,parse_reply,numbered_bullets
from core import write_json
from pathlib import Path

def show(parent,root,report,rules,platform):
    win=tk.Toplevel(parent);win.title('亚马逊英文文案 · 当前商品');win.geometry('1060x780');win.minsize(820,680);win.transient(parent);win.grab_set()
    state={'token':None,'source':None,'result':None,'validated_raw':None}
    pid=report.get('product_id','')
    status=tk.StringVar(value='请核对原始内容和英文语言标签。读取不出时，可先手动补充原文。')
    ttk.Label(win,text='商品 '+(pid or '未识别')+'   |   独立文案任务（不修改智赢）',font=('Microsoft YaHei UI',14,'bold')).pack(anchor='w',padx=14,pady=(12,4))
    ttk.Label(win,text='读取候选值 → 一次复制提示词与原文 → '+platform+' 独立文案对话 → 粘贴 AI 回复并校验',wraplength=1000).pack(anchor='w',padx=14,pady=4)
    tabs=ttk.Notebook(win);tabs.pack(fill='both',expand=True,padx=14,pady=8)
    src=ttk.Frame(tabs,padding=10);tabs.add(src,text='① 原始文案 / 复制任务')
    src.columnconfigure(0,weight=1)
    entries={}
    candidates=report.get('candidates',{})
    for i,(k,label) in enumerate(FIELDS.items()):
        ttk.Label(src,text=label+'   |   '+{'uia_value':'UIA 值','uia_document':'UIA 文本','win32_text':'Win32 候选（需核对）','unreadable':'未读出 / 可补充'}.get(report.get('methods',{}).get(k),'未读出')).grid(row=i*2,column=0,sticky='w',pady=(3,0))
        tb=tk.Text(src,height=3,wrap='word',font=('Microsoft YaHei UI',10));tb.grid(row=i*2+1,column=0,sticky='nsew',pady=(2,5));src.rowconfigure(i*2+1,weight=1);tb.insert('1.0',candidates.get(k,''));entries[k]=tb
    confirmed=tk.BooleanVar(value=False)
    ttk.Checkbutton(src,text='我已核对当前商品编号、英文语言标签及原文（空白字段确实没有内容）',variable=confirmed).grid(row=8,column=0,sticky='w',pady=6)
    reply=ttk.Frame(tabs,padding=10);tabs.add(reply,text='② AI 回复 / 格式校验')
    reply.columnconfigure(0,weight=1);reply.rowconfigure(1,weight=1)
    ttk.Label(reply,text='复制 AI 本次完整 JSON 回复，粘贴到下方。').grid(row=0,column=0,sticky='w')
    raw=tk.Text(reply,height=10,wrap='word',font=('Microsoft YaHei UI',10));raw.grid(row=1,column=0,sticky='nsew',pady=5)
    preview=ttk.Frame(tabs,padding=10);tabs.add(preview,text='③ 文案结果 / 分项复制')
    preview.columnconfigure(0,weight=1);preview.columnconfigure(1,weight=0)
    out={}
    labels=dict(short_title='短标题（≤75）',long_title='长标题（≤125）',bullet_points='五点（1—5）',product_description='产品描述')
    def clipboard(text):
        win.clipboard_clear();win.clipboard_append(text);win.update_idletasks()
    def current_source():return {k:tb.get('1.0','end-1c') for k,tb in entries.items()}
    def reset_result():
        state.update(result=None,validated_raw=None)
        for tb in out.values():tb.config(state='normal');tb.delete('1.0','end');tb.config(state='disabled')
    def source_changed(*_):
        if state['source'] is not None and (state['source']!=current_source() or not confirmed.get()):
            state.update(token=None,source=None);reset_result();status.set('原文或核对状态已变更，请重新复制本次任务。')
    def build():
        if not confirmed.get():messagebox.showwarning('核对原始资料','请确认商品编号、语言和原始文案。',parent=win);return
        try:
            source=current_source();prompt,token=compose_prompt(pid,source,rules)
            reset_result();state.update(token=token,source=source)
            raw.delete('1.0','end')
            record={'version':'V0.38C','product_id':pid,'task_token':token,'run_id':report.get('run_id'),'status':'prompt_prepared','source':source,'erp_modified':False,'ai_sent_by_program':False}
            write_json(Path(root)/'data'/'copy_task_result.json',record)
            clipboard(prompt);status.set('原文和规则已一次复制。请在 '+platform+' 单独文案对话 Ctrl+V 后发送，再复制回复。')
            tabs.select(reply)
        except Exception as e:messagebox.showerror('无法准备任务',str(e),parent=win)
    def check():
        reset_result()
        try:
            if not state['token'] or not confirmed.get() or state['source']!=current_source():raise ValueError('请先核对原文并点击复制本次文案任务')
            text=raw.get('1.0','end-1c');result=parse_reply(text,pid,state['token'])
            write_json(Path(root)/'data'/'copy_task_result.json',{'version':'V0.38C','product_id':pid,'task_token':state['token'],'run_id':report.get('run_id'),'source':state['source'],'status':'reply_format_validated','result':result,'title_lengths':[len(result['short_title']),len(result['long_title'])],'erp_modified':False,'ai_sent_by_program':False,'format_only':True})
            state.update(result=result,validated_raw=text)
            for k,tb in out.items():
                tb.config(state='normal');tb.insert('1.0',numbered_bullets(result) if k=='bullet_points' else result[k]);tb.config(state='disabled')
            a,b=len(result['short_title']),len(result['long_title']);status.set(f'格式通过：短标题 {a}/75；长标题 {b}/125；总长 {a+b}/200；五点 5/5。型号和事实仍需检查。');tabs.select(preview)
        except Exception as e:
            status.set(str(e));messagebox.showerror('回复校验失败',str(e),parent=win)
    def copy_field(k):
        if not state['result'] or state['validated_raw']!=raw.get('1.0','end-1c') or not confirmed.get() or state['source']!=current_source():
            messagebox.showwarning('未校验','请先重新校验本次回复',parent=win);return
        text=numbered_bullets(state['result']) if k=='bullet_points' else state['result'][k]
        clipboard(text);status.set(labels[k]+' 已复制。未写入智赢。')
    b=ttk.Button(src,text='一次复制提示词 + 商品原文',command=build,style='Accent.TButton');b.grid(row=9,column=0,sticky='ew',pady=4)
    if not pid or report.get('status')!='review_required':b.config(state='disabled')
    ttk.Button(reply,text='校验当前商品的 AI 回复',command=check,style='Accent.TButton').grid(row=2,column=0,sticky='ew')
    for i,k in enumerate(KEYS):
        ttk.Label(preview,text=labels[k]).grid(row=i*2,column=0,sticky='w',pady=(6,0))
        tb=tk.Text(preview,height=2 if k in ('short_title','long_title') else 5,wrap='word',state='disabled',font=('Microsoft YaHei UI',10));tb.grid(row=i*2+1,column=0,sticky='nsew',pady=(2,5));preview.rowconfigure(i*2+1,weight=1);out[k]=tb
        ttk.Button(preview,text='复制',command=lambda k=k:copy_field(k)).grid(row=i*2+1,column=1,sticky='n',padx=6)
    for tb in entries.values():tb.bind('<KeyRelease>',source_changed)
    confirmed.trace_add('write',source_changed)
    ttk.Label(win,textvariable=status,wraplength=1000,foreground='#164f7a').pack(fill='x',padx=14,pady=(1,5))
    ttk.Label(win,text='本版仅验证读取与文案格式，不自动发送、不回填、不提交；图片流程保持原样。').pack(anchor='w',padx=14,pady=(0,10))
    parent.wait_window(win)
