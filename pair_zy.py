import json,os,time
from pathlib import Path
from http.server import HTTPServer
from amazon_dom_bridge import ID_RE,PORT,handler
class Scan:
    def __init__(self): self.ids={}
    def route(self,path,b):
        if path=='/job' and isinstance(b,dict):
            c=b.get('client_id')
            if isinstance(c,str) and ID_RE.fullmatch(c):
                self.ids[c]=b.get('image_protocol')==1
        return 200,{}
def run(root,seconds=45,window=12,ask=input,port=PORT):
    from task04_browser import extension_pin,edge_selected
    pin=extension_pin(root)
    if not (root/'data').is_dir():return '请放到工作台主目录。'
    print('配对目标', 'Microsoft Edge' if edge_selected(root) else '原浏览器')
    old=pin.read_bytes() if pin.exists() else None
    s=Scan();s.edge_only=edge_selected(root)
    print('正在检测，请保持唯一要绑定的浏览器 打开，点击一次智赢 Amazon 原文采集插件图标。')
    with HTTPServer(('127.0.0.1',port),handler(s,port)) as srv:
        srv.timeout=.25
        end=time.monotonic()+seconds
        finish=None
        while time.monotonic()<(finish or end):
            srv.handle_request()
            if s.ids and not finish:finish=time.monotonic()+window
            if len(s.ids)>1:return '检测到多个环境，请关闭其他环境后重试。未修改配对。'
    if not s.ids:return '未收到有效连接，请检查插件是否启用并刷新固定对话。'
    c,ok=next(iter(s.ids.items()))
    if not ok:return '请检查插件是否为 1.5.0 并重新加载。'
    if old is not None:
        if json.loads(old.decode('utf-8-sig')).get('client_id')==c:return 'CONNECTED 已配对，无需修改。'
        return 'OTHER_PROFILE 已存在另一条配对，未覆盖。'
    print('收到一个支持图片的插件身份，无法判断具体账号。')
    if ask('确认只开了您指定的浏览器环境，且已核对豆包账号？输入 YES 并回车绑定，其他输入取消：').strip()!='YES':return '已取消。'
    with pin.open('x',encoding='utf8') as f:json.dump({'client_id':c},f)
    return 'CONNECTED 配对已保存，可以启动工作台。'
if __name__=='__main__':
    try:print(run(Path(__file__).resolve().parent))
    except OSError as e:print('请检查端口是否占用或文件权限，关闭工作台后重试。',e)
    except (ValueError,AttributeError):print('旧配对格式异常，未覆盖。')


class ExplicitPair:
    def __init__(self,cid,edge):
        self.cid=cid;self.edge_only=edge;self.selected=None;self.wrong=False;self.candidate=None;self.check=None
    def route(self,path,b):
        if path=='/job' and self.candidate and isinstance(b,dict) and b.get('client_id')==self.candidate and b.get('image_protocol')==1 and b.get('check')==self.check:
            self.selected=self.candidate
            return 200,{}
        if path=='/progress' and isinstance(b,dict) and b.get('relink_click') is True and b.get('image_protocol')==1 and ID_RE.fullmatch(str(b.get('client_id',''))):
            if b.get('cid')==self.cid:
                import secrets
                self.candidate=b['client_id'];self.check=secrets.token_hex(16)
                return 200,{'relink':True,'check':self.check}
            else:self.wrong=True
            return 200,{'relink':True}
        return 200,{}

def replace_pin(pin,old,client):
    from core import write_json
    import uuid
    if not ID_RE.fullmatch(client) or pin.is_symlink() or (pin.read_bytes() if pin.exists() else None)!=old:
        raise ValueError('配对文件已变化，请重新操作。')
    if old is not None:
        backup=pin.parent/'pair_backups'/(pin.stem+'_'+uuid.uuid4().hex+'.json')
        backup.parent.mkdir(exist_ok=True)
        backup.write_bytes(old)
        if backup.read_bytes()!=old:raise ValueError('配对备份未通过核对')
    write_json(pin,{'client_id':client})

def dialog(root,parent):
    import tkinter as tk
    from tkinter import messagebox
    from task04_browser import extension_pin,edge_selected
    from batch_workflow import _fixed_image
    from workbench_visibility import InstanceLock
    cid=_fixed_image(root/'data')
    if not cid:raise ValueError('请先配置固定修图对话。')
    pin=extension_pin(root);old=pin.read_bytes() if pin.exists() else None
    session=ExplicitPair(cid,edge_selected(root))
    with InstanceLock(root/'data'/'workbench_batch.lock'),HTTPServer(('127.0.0.1',PORT),handler(session,PORT)) as srv:
        srv.timeout=.01
        w=tk.Toplevel(parent);w.title('重新配对修图浏览器');w.transient(parent)
        label=tk.Label(w,justify='left',padx=20,pady=18,text='打开固定修图页 '+cid+'，点击浏览器工具栏的“智赢 Amazon 原文采集”图标。\n请使用 1.5.5 版工作台扩展。60 秒内有效。')
        label.pack();tk.Button(w,text='取消',command=w.destroy).pack(pady=8)
        end=time.monotonic()+60
        def poll():
            srv.handle_request()
            if session.selected or time.monotonic()>end:w.destroy();return
            if session.candidate:label.config(text='正在核对扩展保存的身份与后台连接。若无响应，请确认已加载 1.5.5 版。')
            elif session.wrong:label.config(text='点到其他对话了，请切换至修图页 '+cid+' 再点扩展图标。')
            w.after(60,poll)
        w.grab_set();w.after(50,poll);parent.wait_window(w)
        if not session.selected:
            if time.monotonic()>end:messagebox.showwarning('配对未完成','未收到同一扩展的后台确认，原配对未修改。请确认扩展为 1.5.5 并刷新固定修图页。',parent=parent)
            return
        if extension_pin(root)!=pin or _fixed_image(root/'data')!=cid:raise ValueError('设置已变化，请重试。')
        if messagebox.askyesno('核对浏览器','确认已在目标账号的修图页 '+cid+' 点击工作台扩展？将备份并更新当前浏览器配对，保留商品记录。',parent=parent):
            if old is None or json.loads(old.decode('utf-8-sig')).get('client_id')!=session.selected:
                replace_pin(pin,old,session.selected)
            if json.loads(pin.read_text(encoding='utf-8-sig')).get('client_id')!=session.selected:raise ValueError('配对保存核对失败')
            messagebox.showinfo('已配对','切回暂停的商品，再点开始 / 继续全流程。',parent=parent)
