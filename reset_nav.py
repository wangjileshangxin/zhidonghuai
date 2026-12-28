from pathlib import Path
import json,uuid
def reset(root,expected):
    p=root/'data'/'batch_workflow_result.json'
    r=json.loads(expected.decode('utf-8-sig'))
    rows=r.get('products') or []
    if r.get('stage')!='batch_workflow' or r.get('status')!='stopped' or r.get('phase') not in ('next','start','locate','preflight','image_history'):
        raise ValueError('仅限已停止的商品定位任务，不清除发送、下载和提交状态。')
    if any(x.get('status')!='completed' and not (x.get('status')=='skipped' and x.get('skip_reason') and x.get('navigation_verified') is True) for x in rows) or r.get('completed_count')!=sum(x.get('status')=='completed' for x in rows):
        raise ValueError('存在未完成商品，保留断点。')
    if not any(k in str(r.get('error')) for k in ('下一商品','红框','下一件','首件','定位','列表','上次恢复点击','商品详情','当前商品','首张')):
        raise ValueError('未检测到定位错误。')
    if p.read_bytes()!=expected:raise ValueError('任务已变化，请重新打开。')
    folder=p.parent/'navigation_backups';folder.mkdir(exist_ok=True)
    dest=folder/(uuid.uuid4().hex+'.json')
    p.rename(dest)
    return dest
if __name__=='__main__':
    import tkinter as tk
    from tkinter import messagebox,ttk
    from workbench_visibility import InstanceLock
    root=Path(__file__).resolve().parent
    w=tk.Tk();w.title('智赢工作台 · 跳过下载中断 V13')
    def skip():
        try:
            from batch_workflow import _park_download
            with InstanceLock(root/'data'/'workbench_batch.lock'):
                d=json.loads((root/'data'/'batch_workflow_result.json').read_text(encoding='utf-8-sig'))
                pid=d.get('current_product_id')
                if d.get('status')!='stopped' or d.get('phase') not in ('image_download','image_history') or not pid or d['products'][-1]['product_id']!=pid:
                    raise ValueError('当前没有已停止的下载任务。')
                result=_park_download(root,pid)
                if not result:raise ValueError('未找到可单独移出的下载记录，请按原数量继续。')
            messagebox.showinfo('已保留断点',pid+' '+result+' 请按原数量继续全流程。');w.destroy()
        except Exception as e:messagebox.showerror('未移出',str(e))
    ttk.Button(w,text='跳过当前下载中断的商品',command=skip).pack(pady=8)
    def click():
        try:
            p=root/'data'/'batch_workflow_result.json'
            if not p.is_file():return messagebox.showinfo('提示','没有待清除的定位记录。')
            raw=p.read_bytes();r=json.loads(raw.decode('utf-8-sig'))
            if not messagebox.askyesno('确认清除暂停状态','当前编号 '+str(r.get('current_product_id'))+'，已完成 '+str(r.get('completed_count'))+' 件。\n保留商品历史，下次从第一页重新核对。继续吗？'):return
            with InstanceLock(root/'data'/'workbench_batch.lock'):dest=reset(root,raw)
            messagebox.showinfo('已清除','下次按原数量启动。备份位于\n'+str(dest));w.destroy()
        except Exception as e:messagebox.showerror('未清除',str(e))
    ttk.Label(w,text='请先关闭工作台。保留商品记录、图片、文案和设置。',padding=18).pack()
    ttk.Button(w,text='仅清除定位错误',command=click).pack(pady=15)
    w.mainloop()
