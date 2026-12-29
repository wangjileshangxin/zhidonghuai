import time,json,secrets,base64
from http.server import HTTPServer
from task04_browser import extension_pin
from amazon_dom_bridge import handler,PORT,ID_RE
from image_stage import require,decode_image,FORMATS
from batch_paste import now

class Reader:
 def __init__(self,root,cid,token,count,index):
    self.client=json.loads(extension_pin(root).read_text(encoding='utf-8-sig'))['client_id']
    require(ID_RE.fullmatch(self.client),'请先配对原扩展')
    self.job=dict(kind='image_turn',job_id=secrets.token_hex(16),url='https://doubao.com/chat/'+cid,cid=cid,token=token,count=count,index=index)
    self.result=None;self.parts=[];self.size=0;self.connected=False;self.reason="no_extension_contact"
 def route(self,path,b):
    j=self.job
    if not isinstance(b,dict) or b.get('client_id')!=self.client:
        if self.reason=="no_extension_contact":self.reason="different_browser_pairing"
        return 403,{}
    if path=='/job':
        if b.get('image_protocol')!=1:
            self.reason="reload_extension_1.5"
            return 200,{}
        self.connected=True
        return 200,j
    if not self.connected or b.get('job_id')!=j['job_id']:return 409,{}
    if path=='/progress':
        s=b.get('chunk')
        if not isinstance(s,str) or self.size!=b.get('offset') or self.size+len(s)>16777216:return 400,{}
        self.parts.append(s);self.size+=len(s);return 200,{}
    if path!='/result':return 404,{}
    if b.get('status')=='ok' and (any(b.get(k)!=j[k] for k in ('cid','token','count','index')) or b.get('size')!=self.size):return 409,{}
    self.result=b;return 200,{}
def read_turn(root,cid,token,count,index=-1,*,background=False):
    r=Reader(root,cid,token,count,index)
    if background:r.job["background"]=True
    with HTTPServer(('127.0.0.1',PORT),handler(r,PORT)) as server:
        server.timeout=.25;start=time.monotonic()
        linked=None
        while not r.result:
            if r.connected and linked is None:linked=time.monotonic()
            if time.monotonic()>=(linked+18 if linked is not None else start+38):break
            server.handle_request()
    v=r.result or {'status':'timeout' if r.connected else r.reason}
    if r.parts and v.get('status')=='ok':v['raw']=base64.b64decode(''.join(r.parts),validate=True)
    return v

def collect(ctx,ob,cid,folder,before,out,save,wait,snapshot,*,activate=None):
    from gallery_vision import tooltip
    from generation_watch import address_state
    import numpy as np
    from PIL import ImageGrab
    n=ctx['count'];hashes={f['sha256'] for f in ctx['files']}
    out.update(mode='extension_images',gallery_items=[]);save()
    def guard():
        ob.guard();require(address_state(ob.address())==('chat',cid),'下载期间修图对话变化')
    for i in range(n):
        q={}
        if activate:
            out.update(phase='background_read',background_index=i+1);save()
            try:q=read_turn(ctx['root'],cid,ctx['image_turn_token'],n,i,background=True)
            except (OSError,ValueError) as exc:q={'status':type(exc).__name__}
            q['background_read']=True
            if q.get('status')!='ok' or not q.get('raw'):
                reason=q.get('reason') or q.get('status')
                out.setdefault('fallbacks',[]).append(dict(index=i+1,reason=reason));save()
                require(reason not in ('ambiguous','changed','duplicate_marker','duplicate_source','reply_boundary','ambiguous_layers') and not str(reason).startswith('image_count_'),'本批网页图片归属不明确，未点击')
                if not i:return None
                if ob is None:ob=activate()
                q={}
        if not q:
            guard()
            q=read_turn(ctx['root'],cid,ctx['image_turn_token'],n,i)
            guard();require(q.get('status')=='ok','扩展未找到本批第%d张图：%s'%(i+1,q.get('status')))
        raw=q.get('raw');src=None
        if raw:
            meta=decode_image(raw)
            require(max(meta['width'],meta['height'])>=1000 and meta['format'] in ('JPEG','PNG','WEBP'),'网页图片尺寸或格式异常')
        else:
            # Use the website's original download action for small/cross-origin previews.
            s=q['dpr'];g=ob.g
            def bounds():
                l,t,r,b=g.GetClientRect(ob.h)
                return (*g.ClientToScreen(ob.h,(l,t)),*g.ClientToScreen(ob.h,(r,b)))
            area=bounds();l,t,r,b=area
            require(abs(q['vw']*s-(r-l))<10 and .5<=s<=3,'浏览器显示比例与网页不一致')
            x,y,right,bottom=q['rect']
            rect=tuple(round(a) for a in (l+x*s,b-(q['vh']-y)*s,l+right*s,b-(q['vh']-bottom)*s))
            x,y,right,bottom=rect
            require(l<x<right<r and t<y<bottom<b-70*s,'扩展未能将图片完整滚入视口')
            ob.move(((x+right)//2,(y+bottom)//2));time.sleep(.45)
            def proof(pt):
                guard();require(ob.pointer()==pt and bounds()==area,'下载位置变化')
                f=np.asarray(ImageGrab.grab(bbox=area,all_screens=True).convert('RGB'))
                return tooltip(f,(x-l,y-t,right-l,bottom-t),(pt[0]-l,pt[1]-t),{'scale':s,'vertical_cards':True},ctx['root']/'generation_templates')
            for dx in (99,62,98,100):
                pt=(round(x+dx*s),round(bottom-24*s));ob.move(pt);time.sleep(.8)
                if proof(pt) and proof(pt):break
            else:raise RuntimeError('已定位第%d张，但未确认原图下载提示，未点击'%(i+1))
            require(snapshot(folder)==before,'下载目录变化')
            out.update(click_intent=True,phase='extension_hover_download');save()
            ob.click_download(pt,cid)
            src,raw,meta=wait(folder,before,hashes)
            before=snapshot(folder)
        require(meta['sha256'] not in hashes,'重复图或原图，停止回传')
        hashes.add(meta['sha256'])
        target=ctx['job']/(('scheme_b_result' if n==1 else 'scheme_b_result_%03d'% (i+1))+FORMATS[meta['format']])
        if target.exists():require(target.read_bytes()==raw,'已有不同结果，未覆盖')
        else:
            with target.open('xb') as stream:stream.write(raw)
        if n==1:out.update(download_file=str(target),metadata=meta,source_file=str(src) if src else 'extension')
        out['gallery_items'].append(dict(method='mouse' if src else ('background' if q.get('background_read') else 'extension'),index=i+1,status='download_file_observed',download_file=str(target),metadata=meta,source_file=str(src) if src else 'extension',click_intent=bool(src)))
        out.update(downloaded_count=i+1);save()
    out.update(status='download_file_observed',phase='complete',actual_result_count_verified=True,finished_at=now());save()
    return out
