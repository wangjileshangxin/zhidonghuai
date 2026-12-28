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
