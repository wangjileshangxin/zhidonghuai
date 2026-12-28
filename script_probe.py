"""Retired V0.26 entry. Scheme B is the only active download method."""
ACTIVE=False
def main():
    import tkinter as tk
    from tkinter import messagebox
    r=tk.Tk();r.withdraw();messagebox.showinfo('方案A 已停用','请启动工作台，使用方案B 下载当前单张。');r.destroy()
if __name__=='__main__':main()
