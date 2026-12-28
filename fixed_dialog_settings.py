"""One-time local settings. No browser navigation or submission."""
import tkinter as tk
from tkinter import ttk,messagebox
from pathlib import Path
from fixed_dialogs import load,save
ROOT=Path(__file__).resolve().parent

def main():
    w=tk.Tk();w.title('固定豆包对话设置');w.geometry('740x320');w.minsize(600,300)
    f=ttk.Frame(w,padding=20);f.pack(fill='both',expand=True)
    ttk.Label(f,text='两个固定豆包对话',font=('Microsoft YaHei UI',16,'bold')).pack(anchor='w')
    ttk.Label(f,text='Edge 使用两个窗口，分别显示固定修图和文案对话。SunBrowser 使用同一窗口的两个标签；复制各自地址栏网址。\nEdge 请保持两个对话分别选中，不会自动新开标签。每个商品均在原对话继续发送，不创建新对话。',wraplength=690).pack(anchor='w',pady=8)
    try:d=load(ROOT) or {}
    except Exception:d={}
    enabled=tk.BooleanVar(value=True)
    image=tk.StringVar(value='https://www.doubao.com/chat/'+d['image'] if d else '')
    copy=tk.StringVar(value='https://www.doubao.com/chat/'+d['copy'] if d else '')
    for text,var in [('图片精修对话网址',image),('英文文案对话网址',copy)]:
        ttk.Label(f,text=text).pack(anchor='w');ttk.Entry(f,textvariable=var).pack(fill='x',pady=(2,7))
    ttk.Checkbutton(f,text='启用固定对话（取消则保留旧版新对话模式）',variable=enabled).pack(anchor='w')
    def commit():
        try:
            save(ROOT,image.get(),copy.get(),enabled.get())
            messagebox.showinfo('设置已保存','固定对话设置已保存。请确认工作台图片和文案平台都为豆包。' if enabled.get() else '已恢复原模式。',parent=w)
            w.destroy()
        except Exception as e:messagebox.showerror('设置失败',str(e),parent=w)
    ttk.Button(f,text='保存设置',command=commit).pack(anchor='e',pady=6)
    w.mainloop()
if __name__=='__main__':main()
