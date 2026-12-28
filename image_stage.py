"""V0.4 local image result collection and explicit one-image Ark pilot.
No consumer-site automated submission/extraction. No ERP mutation.
"""
import base64, hashlib, io, json, os, re, shutil, tempfile, uuid
from pathlib import Path
from datetime import datetime, timezone
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
from task04a import verify_files, digest, read, write, URLS, load_ai_settings
from PIL import Image
ROOT=Path(__file__).resolve().parent
ARK_URL='https://ark.cn-beijing.volces.com/api/v3/images/generations'
DEFAULT_MODEL='doubao-seedream-4-0-20260415'
MAX_BYTES=30*1024*1024
FORMATS={'JPEG':'.jpg','PNG':'.png','WEBP':'.webp','BMP':'.bmp','TIFF':'.tif','GIF':'.gif'}
class StageError(Exception): pass
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl): return None

def now():return datetime.now(timezone.utc).isoformat()
def require(condition,message):
    if not condition: raise StageError(message)
def within(p,parent):
    try: return p.resolve().is_relative_to(parent.resolve())
    except (OSError,ValueError):return False

def load_job(root=ROOT):
    root=Path(root); data=root/'data'; r=read(data/'task04a_result.json'); cfg=read(data/'config.json')
    a=read(data/'task03e6_run.json')
    return _validated_job(root,r,a,cfg,active=True)

def load_archived_job(root,pid,job_id,count):
    """Read one product's original reports, without changing the active job.

    Historical reports only supply a candidate: the original files, product,
    task identity and completion evidence must still pass the usual checks.
    """
    root=Path(root)
    require(isinstance(pid,str) and re.fullmatch(r'[0-9]{9}',pid) and
            isinstance(job_id,str) and re.fullmatch(r'\d{8}-\d{6}-[a-f0-9]{8}-[a-f0-9]{12}',job_id) and
            type(count) is int and 1<=count<=200,'历史图片任务身份无效。')
    base=root/'data'/'integrated_runs'; candidates=[]
    if base.is_dir() and not base.is_symlink():
        for folder in sorted(base.iterdir()):
            if not folder.is_dir() or folder.is_symlink():continue
            try:
                r=read(folder/'task04a_result.json');a=read(folder/'task03e6_run.json')
                if r.get('product_id')==pid and r.get('count')==count and Path(r.get('job_folder','')).name==job_id:
                    candidates.append((r,a))
            except (OSError,ValueError,TypeError,KeyError):continue
    require(len(candidates)==1,'未找到唯一匹配当前商品的历史图片归档报告，不能跳过图片核验。')
    r,a=candidates[0]
    ctx=_validated_job(root,r,a,read(root/'data'/'config.json'),active=False)
    require(ctx['product_id']==pid and ctx['job'].name==job_id and ctx['count']==count,'历史图片任务身份不一致。')
    return ctx

def _validated_job(root,r,a,cfg,*,active):
    pid=r.get('product_id'); n=r.get('count'); plat=r.get('platform')
    require(r.get('stage')=='04A.2' and r.get('status')=='ready_for_ai' and r.get('remote_submitted') is False,'没有有效修图任务，请先点击“仅准备修图任务”。')
    require(isinstance(pid,str) and re.fullmatch(r'[0-9]{9}',pid) and type(n) is int and 1<=n<=200 and plat in URLS,'商品任务信息无效。')
    if active:require(load_ai_settings(root)['primary']==plat,'主修图平台已改变，请重新准备修图任务。')
    base=Path(cfg['output']).expanduser(); job=Path(r['job_folder']); source=Path(r['source_folder'])
    require(base.is_absolute() and job.is_absolute() and source.is_absolute(),'任务路径不是绝对路径。')
    base=base.resolve(); job=job.resolve(); source=source.resolve()
    require(source.parent==base/pid/'originals' and job.parent==base/pid/'image_jobs','商品目录不一致。')
    require(re.fullmatch(r'\d{8}-\d{6}-[a-f0-9]{8}',source.name) and re.fullmatch(re.escape(source.name)+r'-[a-f0-9]{12}',job.name),'任务目录编号无效。')
    require(Path(r['input_folder']).resolve()==job/'input' and Path(r['prompt_file']).resolve()==job/'prompt.txt','任务输入路径不一致。')
    require(a.get('status')=='complete' and a.get('phase')=='done' and a.get('product_id')==pid and a.get('count')==n and Path(a['folder']).resolve()==source,'归档报告与修图任务不一致。')
    j=read(job/'job.json'); files=r['files']; require(isinstance(files,list) and len(files)==n,'任务图片数量不一致。')
    require(j.get('job_id')==job.name and j.get('product_id')==pid and j.get('count')==n and j.get('platform')==plat and j.get('status')=='ready_for_ai' and j.get('remote_submitted') is False and j.get('files')==files and Path(j['source_folder']).resolve()==source,'任务清单不一致。')
    require((job/'input').resolve()==job/'input' and (job/'prompt.txt').resolve()==job/'prompt.txt','任务目录链接异常。')
    verify_files(job/'input',read(job/'input'/'manifest.json'),files,pid,n)
    prompt=(job/'prompt.txt').read_bytes(); require(0<len(prompt)<=128*1024 and hashlib.sha256(prompt).hexdigest()==j.get('prompt_sha256'),'提示词已变化或为空，请重新准备任务。')
    binding={}
    if j.get('fixed_chat_id') or j.get('image_turn_token'):
        from fixed_dialogs import role_id
        cid=j.get('fixed_chat_id');token=j.get('image_turn_token')
        require((not active or cid==role_id(root,'image')) and isinstance(cid,str) and re.fullmatch('[0-9]{8,30}',cid) and cid==r.get('fixed_chat_id') and token==r.get('image_turn_token') and isinstance(token,str) and re.fullmatch('[0-9a-f]{20}',token) and ('本批图号：'+token).encode() in prompt,'固定对话或本批图号与归档不一致')
        binding={'fixed_chat_id':cid,'image_turn_token':token}
    return {'root':root,'job':job,'product_id':pid,'count':n,'platform':plat,'files':files,'prompt':prompt.decode('utf-8'),'prompt_sha256':j['prompt_sha256'],**binding}

def results_dir(ctx):
    p=ctx['job']/'review_results'; p.mkdir(exist_ok=True)
    require(p.resolve()==p,'结果目录指向外部路径。');return p

def get_item(ctx,index):
    require(type(index) is int and 1<=index<=ctx['count'],'请选择有效的原图编号。');return ctx['files'][index-1]

def decode_image(raw):
    require(isinstance(raw,bytes) and 0<len(raw)<=MAX_BYTES,'图片为空或超过30MB。')
    try:
        with Image.open(io.BytesIO(raw)) as im:
            fmt=im.format; w,h=im.size
            require(fmt in FORMATS and w>=15 and h>=15 and w*h<=36_000_000 and 1/16<=w/h<=16,'图片格式或尺寸不支持。')
            require(getattr(im,'n_frames',1)==1,'暂不支持多帧图片。');im.verify()
        with Image.open(io.BytesIO(raw)) as im:im.load()
    except StageError:raise
    except Exception:raise StageError('图片损坏或无法读取。') from None
    return {'format':fmt,'width':w,'height':h,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}

def read_limited(path):
    require(Path(path).is_file() and not Path(path).is_symlink(),'请选择本地普通图片文件。')
    with Path(path).open('rb') as f: raw=f.read(MAX_BYTES+1)
    require(len(raw)<=MAX_BYTES,'图片超过30MB。');return raw

def get_record(ctx,index):
    item=get_item(ctx,index); p=results_dir(ctx)/f'{index:02d}'
    if not p.exists():return None
    require(p.resolve()==p,'结果目录链接异常。');r=read(p/'result.json')
    require(r.get('product_id')==ctx['product_id'] and r.get('job_id')==ctx['job'].name and r.get('index')==index and r.get('source_sha256')==item['sha256'],'结果与原图不匹配。')
    fmt=r.get('format');require(fmt in FORMATS and r.get('filename')=='result'+FORMATS[fmt],'结果文件名异常。')
    actual=decode_image(read_limited(p/r['filename']));require(all(actual[k]==r.get(k) for k in actual),'已收集结果被修改。')
    return r

def marker_path(ctx,index):return results_dir(ctx)/f'api_request_{index:02d}.json'
def summary(ctx):
    rows=[]; seen=set(); originals={f['sha256'] for f in ctx['files']}
    for i in range(1,ctx['count']+1):
        r=get_record(ctx,i); marker=marker_path(ctx,i)
        if r:
            require(r['sha256'] not in seen and r['sha256'] not in originals,'结果与原图或另一张结果重复。');seen.add(r['sha256']);rows.append(r)
    markers=[]
    for i in range(1,ctx['count']+1):
        p=marker_path(ctx,i)
        if p.exists():
            m=read(p);markers.append({'index':i,'status':m.get('status'),'error':m.get('error')})
    out={'version':'V0.4','stage':'image_result_collection','product_id':ctx['product_id'],'job_id':ctx['job'].name,'platform':ctx['platform'],'count':ctx['count'],'collected_count':len(rows),'status':'results_collected_review_required' if len(rows)==ctx['count'] else 'waiting_for_results','results':rows,'api_attempts':markers,'quality_verified':False,'erp_modified':False,'web_submission_verified':False,'api_request_attempted':bool(markers),'api_result_count':sum(r['origin']=='ark_official_api' for r in rows),'updated_at':now()}
    write(results_dir(ctx)/'collection.json',out);write(ctx['root']/'data'/'image_stage_result.json',out);return out

def persist_result(ctx,index,raw,origin):
    item=get_item(ctx,index); meta=decode_image(raw); parent=results_dir(ctx); dest=parent/f'{index:02d}'
    require(not dest.exists(),'这张原图已经有结果，不会覆盖。')
    require(meta['sha256'] not in {f['sha256'] for f in ctx['files']},'这是原图或与原图完全相同的文件，请选择精修结果。')
    for i in range(1,ctx['count']+1):
        rec=get_record(ctx,i)
        require(not rec or meta['sha256']!=rec['sha256'],'该结果与另一张已收集图片完全相同。')
    record={'product_id':ctx['product_id'],'job_id':ctx['job'].name,'index':index,'source_filename':item['filename'],'source_sha256':item['sha256'],'origin':origin,'filename':'result'+FORMATS[meta['format']],**meta,'collected_at':now(),'quality_verified':False}
    temp=Path(tempfile.mkdtemp(prefix='.collect-',dir=parent))
    try:
        (temp/record['filename']).write_bytes(raw);write(temp/'result.json',record);temp.rename(dest)
    finally:
        if temp.exists():shutil.rmtree(temp)
    return record

class JobLock:
    """Exclusive marker, persists on process crash; never auto delete a stale marker."""
    def __init__(self,ctx):self.path=results_dir(ctx)/'.operation.lock'
    def __enter__(self):
        try: self.fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        except FileExistsError:raise StageError('任务正在运行或上次异常退出。请不要重复启动，发送报告检查。') from None
        try:os.write(self.fd,str(os.getpid()).encode())
        finally:os.close(self.fd)
        return self
    def __exit__(self,*args):self.path.unlink(missing_ok=True)

def import_result(ctx,index,path):
    with JobLock(ctx):
        rec=persist_result(ctx,index,read_limited(path),'manual_web_import');summary(ctx);return rec

def single_prompt(ctx,index):
    get_item(ctx,index)
    # Keep the user's prompt intact; explicitly override the appended batch count for this pilot.
    return ctx['prompt']+'\n\n【本次单张测试优先】本次只提供并处理一张原图（当前商品的第'+str(index)+'张）。仅输出一张独立精修结果，不要拼图，不要处理其他图片；上文有关整批数量的要求本次不适用。'

def ark_request(payload,key):
    request=Request(ARK_URL,data=json.dumps(payload,ensure_ascii=False).encode('utf-8'),headers={'Content-Type':'application/json','Authorization':'Bearer '+key},method='POST')
    try:
        with build_opener(NoRedirect()).open(request,timeout=180) as resp:
            raw=resp.read(45*1024*1024+1)
            require(len(raw)<=45*1024*1024,'api_response_too_large');return json.loads(raw)
    except HTTPError as e:raise StageError('ark_http_'+str(e.code)) from None
    except (URLError,TimeoutError,OSError):raise StageError('ark_connection_or_timeout') from None
    except (UnicodeError,ValueError):raise StageError('ark_response_invalid') from None

def run_ark(ctx,index,model,key,requester=ark_request):
    require(ctx['platform']=='豆包','官方方舟测试仅支持当前主平台为豆包的任务。')
    item=get_item(ctx,index);key=key.strip();model=model.strip()
    require(bool(re.fullmatch(r'(?:doubao-seedream-[A-Za-z0-9-]+|ep-[A-Za-z0-9-]+)',model)) and len(model)<=128,'请填方舟控制台的有效图片模型 ID 或接入点 ID。')
    require(8<=len(key)<=2048 and not any(c.isspace() for c in key),'请填写有效格式的方舟 API Key。')
    with JobLock(ctx):
        require(get_record(ctx,index) is None,'已有结果，不再发送收费请求。')
        marker=marker_path(ctx,index);require(not marker.exists(),'这张图已有一次API请求记录，为防止重复收费，不自动重发。')
        original=read_limited(ctx['job']/'input'/item['filename']);meta=decode_image(original)
        require(meta['sha256']==item['sha256'],'原图校验失败。')
        fmt=meta['format'].lower();payload={'model':model,'prompt':single_prompt(ctx,index),'image':'data:image/'+fmt+';base64,'+base64.b64encode(original).decode('ascii'),'sequential_image_generation':'disabled','response_format':'b64_json','size':'2K','stream':False}
        m={'product_id':ctx['product_id'],'job_id':ctx['job'].name,'index':index,'status':'request_started','started_at':now(),'model':model,'request_id':uuid.uuid4().hex};write(marker,m);summary(ctx)
        try:
            response=requester(payload,key)
            require(isinstance(response,dict) and not response.get('error'),'ark_service_error')
            rows=response.get('data');require(isinstance(rows,list) and len(rows)==1 and isinstance(rows[0],dict),'ark_result_count_invalid')
            encoded=rows[0].get('b64_json');require(isinstance(encoded,str) and len(encoded)<=40*1024*1024,'ark_image_missing_or_too_large')
            try:raw=base64.b64decode(encoded,validate=True)
            except (ValueError,TypeError):raise StageError('ark_image_base64_invalid') from None
            rec=persist_result(ctx,index,raw,'ark_official_api');m.update(status='result_saved',finished_at=now());write(marker,m);summary(ctx);return rec
        except Exception as e:
            # Redact messages, since exceptions from external services may contain secrets.
            err=str(e) if isinstance(e,StageError) and re.fullmatch(r'ark_[a-z0-9_]+',str(e)) else 'result_not_verified'
            m.update(status='request_outcome_unverified',error=err,finished_at=now());write(marker,m);summary(ctx)
            raise StageError('方舟测试未取得可验证结果：'+err+'。可能已产生费用；本程序不会自动重发，请先核对平台账单。') from None

class ImageWindow:
    def __init__(self,parent):
        import tkinter as tk
        from tkinter import ttk, messagebox
        self.tk=tk;self.ttk=ttk;self.mb=messagebox;self.parent=parent;self.ctx=load_job();self.busy=False
        summary(self.ctx)
        self.win=tk.Toplevel(parent);self.win.title('V0.4 · 修图任务与结果收集');self.win.geometry('940x690');self.win.minsize(860,640);self.win.protocol('WM_DELETE_WINDOW',self.close)
        f=ttk.Frame(self.win,padding=14);f.pack(fill='both',expand=True)
        ttk.Label(f,text='修图任务与结果收集',font=('Microsoft YaHei UI',16,'bold')).pack(anchor='w')
        ttk.Label(f,text=f"商品：{self.ctx['product_id']}  |  原图：{self.ctx['count']} 张  |  主平台：{self.ctx['platform']}").pack(anchor='w',pady=(4,6))
        ttk.Label(f,text='默认走网页人工测试；程序校验和归档结果。可选方舟官方API只在点击并确认后发送一张图（可能收费）。',wraplength=840).pack(anchor='w')
        body=ttk.Frame(f);body.pack(fill='both',expand=True,pady=10);body.columnconfigure(1,weight=1);body.rowconfigure(0,weight=1)
        left=ttk.Frame(body);left.grid(row=0,column=0,sticky='nsw',padx=(0,12));self.tree=ttk.Treeview(left,columns=('file','state'),show='headings',height=8,selectmode='browse');self.tree.heading('file',text='原图编号');self.tree.heading('state',text='结果状态');self.tree.column('file',width=120);self.tree.column('state',width=145);self.tree.pack(side='left',fill='y');sb=ttk.Scrollbar(left,orient='vertical',command=self.tree.yview);sb.pack(side='right',fill='y');self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind('<<TreeviewSelect>>',lambda e:self.preview())
        right=ttk.Frame(body);right.grid(row=0,column=1,sticky='nsew');right.columnconfigure((0,1),weight=1)
        ttk.Label(right,text='当前原图').grid(row=0,column=0);ttk.Label(right,text='已收集结果（待人工质量检查）').grid(row=0,column=1)
        self.original=ttk.Label(right,anchor='center');self.original.grid(row=1,column=0,sticky='nsew',padx=3);self.result=ttk.Label(right,anchor='center');self.result.grid(row=1,column=1,sticky='nsew',padx=3);right.rowconfigure(1,weight=1)
        self.status=tk.StringVar();ttk.Label(f,textvariable=self.status,wraplength=850).pack(anchor='w',pady=(0,5))
        manual=ttk.LabelFrame(f,text='网页测试（推荐先测试一张）',padding=7);manual.pack(fill='x',pady=3)
        self.buttons=[]
        def btn(parent,label,cmd):
            b=ttk.Button(parent,text=label,command=lambda:self.safe(cmd));b.pack(side='left',padx=3,pady=2);self.buttons.append(b);return b
        btn(manual,'打开原图目录',lambda:os.startfile(str(self.ctx['job']/'input')))
        btn(manual,'复制当前原图路径',lambda:self.copy(str(self.ctx['job']/'input'/get_item(self.ctx,self.index())['filename'])))
        btn(manual,'复制单张提示词',lambda:self.copy(single_prompt(self.ctx,self.index())))
        btn(manual,'复制整批提示词',lambda:self.copy(self.ctx['prompt']))
        m2=ttk.Frame(f);m2.pack(fill='x');btn(m2,'导入选中原图的精修结果',self.import_one);btn(m2,'打开结果目录',lambda:os.startfile(str(results_dir(self.ctx))));btn(m2,'打开报告目录',lambda:os.startfile(str(self.ctx['root']/'data')))
        api=ttk.LabelFrame(f,text='可选：火山方舟官方 API（单张，可能收费；不是 AdsPower API Key）',padding=7);api.pack(fill='x',pady=(5,0))
        fields=ttk.Frame(api);fields.pack(fill='x');self.model=tk.StringVar(value=DEFAULT_MODEL);self.key=tk.StringVar();ttk.Label(fields,text='模型 ID').pack(side='left');ttk.Entry(fields,textvariable=self.model,width=35).pack(side='left',padx=5);ttk.Label(fields,text='API Key').pack(side='left');self.key_entry=ttk.Entry(fields,textvariable=self.key,show='*',width=24);self.key_entry.pack(side='left',padx=5)
        commands=ttk.Frame(api);commands.pack(fill='x');b=btn(commands,'官方API测试当前1张（可能收费）',self.api_one)
        if self.ctx['platform']!='豆包':b.configure(state='disabled')
        ttk.Label(commands,text='密钥仅本次使用，不保存；失败不自动重发。',wraplength=390).pack(side='left',padx=5)
        self.api_button=b;self.refresh();self.tree.selection_set('1');self.preview();self.win.transient(parent);self.win.grab_set()
    def index(self):
        selected=self.tree.selection();require(len(selected)==1,'请先选择左侧的一张原图。');return int(selected[0])
    def ensure_current(self):
        c=load_job(self.ctx['root']);require(c['job']==self.ctx['job'] and c['prompt_sha256']==self.ctx['prompt_sha256'],'当前任务已改变，请关闭此窗口后重新打开。');return c
    def copy(self,text):
        self.ensure_current();self.win.clipboard_clear();self.win.clipboard_append(text);self.win.update_idletasks();self.status.set('已复制到剪贴板，请到浏览器或文件选择窗口中粘贴。')
    def safe(self,cmd):
        if self.busy:return
        try:cmd()
        except Exception as e:
            msg=str(e) if isinstance(e,(StageError,ValueError,FileNotFoundError)) else type(e).__name__
            self.status.set('操作停止：'+msg);self.mb.showerror('操作未完成',msg,parent=self.win)
    def refresh(self):
        s=summary(self.ctx);selected=self.tree.selection();self.tree.delete(*self.tree.get_children());by={r['index']:r for r in s['results']};attempts={r['index']:r for r in s['api_attempts']}
        for f in self.ctx['files']:
            i=f['index'];state='已收集（待质检）' if i in by else ('API已有记录' if i in attempts else '待处理');self.tree.insert('','end',iid=str(i),values=(f['filename'],state))
        if selected:self.tree.selection_set(selected[0])
        self.status.set(f"已收集 {s['collected_count']}/{s['count']} 张。结果未经产品结构质量确认，不会写回智赢。");return s
    def preview(self):
        from PIL import ImageTk
        try:
            i=self.index();item=get_item(self.ctx,i);r=get_record(self.ctx,i)
            for widget,path in ((self.original,self.ctx['job']/'input'/item['filename']),(self.result,results_dir(self.ctx)/f'{i:02d}'/r['filename'] if r else None)):
                if path is None:widget.configure(image='',text='尚未收集');widget.image=None;continue
                with Image.open(path) as im: im.thumbnail((260,210));photo=ImageTk.PhotoImage(im.copy(),master=self.win)
                widget.configure(image=photo,text='');widget.image=photo
        except Exception: pass
    def import_one(self):
        from tkinter import filedialog
        c=self.ensure_current();i=self.index();require(not get_record(c,i),'这张原图已有结果，不会覆盖。')
        path=filedialog.askopenfilename(parent=self.win,title=f'选择原图 {i:02d} 对应的精修结果',filetypes=[('图片','*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff'),('所有文件','*.*')]);
        if not path:return
        if not self.mb.askyesno('核对对应关系',f"商品 {c['product_id']}，原图 {i:02d}。\n你确认选中的文件是这张原图对应的精修结果吗？\n不会覆盖原图或修改智赢。",parent=self.win):return
        import_result(c,i,path);self.refresh();self.preview()
    def api_one(self):
        import threading,queue
        c=self.ensure_current();i=self.index();require(c['platform']=='豆包','仅豆包任务支持此官方接口。');require(not get_record(c,i) and not marker_path(c,i).exists(),'此图片已有结果或请求记录，不会重复发送。');model=self.model.get();key=self.key.get()
        require(bool(key.strip()),'请填写方舟 API Key。');require(bool(model.strip()),'请填写已开通的模型 ID。')
        if not self.mb.askyesno('确认可能产生费用',f"将向火山方舟发送商品 {c['product_id']} 的第 {i:02d} 张原图和修图提示词，只发一次请求。\n可能按平台价格收费；失败不会自动重试。\n确认已检查模型价格和授权，并同意发送吗？",parent=self.win):return
        self.key.set('');self.busy=True
        for b in self.buttons:b.config(state='disabled')
        self.status.set('官方API请求进行中，请勿重复运行。');q=queue.Queue()
        def work():
            try:run_ark(c,i,model,key);q.put((True,''))
            except Exception as e:q.put((False,str(e) if isinstance(e,StageError) else type(e).__name__))
        def poll():
            try:ok,msg=q.get_nowait()
            except queue.Empty:self.win.after(200,poll);return
            self.busy=False
            for b in self.buttons:b.config(state='normal')
            try:self.refresh();self.preview()
            except Exception as e:ok=False;msg=type(e).__name__
            if not ok:self.status.set('测试停止：'+msg);self.mb.showerror('官方API测试未完成',msg,parent=self.win)
        threading.Thread(target=work,daemon=True).start();self.win.after(200,poll)
    def close(self):
        if self.busy:self.mb.showinfo('请求进行中','本次请求尚未结束，请勿重复提交。',parent=self.win);return
        self.win.grab_release();self.win.destroy()

def open_window(parent):
    # Errors are shown locally; the old report is not overwritten by an unrelated task.
    from tkinter import messagebox
    children=set(parent.winfo_children())
    try:ImageWindow(parent)
    except Exception as e:
        for child in set(parent.winfo_children())-children:
            try:child.destroy()
            except Exception:pass
        msg=str(e) if isinstance(e,(StageError,ValueError,FileNotFoundError)) else type(e).__name__
        write(ROOT/'data'/'image_stage_error.json',{'version':'V0.4','status':'open_failed','error':msg,'updated_at':now()})
        messagebox.showerror('修图任务无法打开',msg+'\n请先点击“仅准备修图任务”。',parent=parent)
