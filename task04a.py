"""Prepare one verified archived product for AI editing; no remote uploads or ERP writes."""
from pathlib import Path
from datetime import datetime, timezone
import argparse, hashlib, json, re, os, tempfile, shutil, sys, webbrowser

ROOT = Path(__file__).resolve().parent
URLS = {'ChatGPT': 'https://chatgpt.com/', '豆包': 'https://www.doubao.com/chat/'}
MODES = {'doubao': ('豆包',), 'chatgpt': ('ChatGPT',), 'both': ('ChatGPT', '豆包')}
FORMATS = {'JPEG':'.jpg','PNG':'.png','WEBP':'.webp','BMP':'.bmp','TIFF':'.tif','GIF':'.gif'}

def read(p):
    return json.loads(Path(p).read_text(encoding='utf-8-sig'))

def write(p, data):
    p=Path(p); p.parent.mkdir(parents=True, exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=p.parent,suffix='.tmp')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f: json.dump(data,f,ensure_ascii=False,indent=2)
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def digest(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.hexdigest()

def validate_reports(run, copy, saved):
    pid=run.get('product_id'); n=run.get('count')
    if run.get('stage')!='03E.6' or run.get('status')!='complete' or run.get('phase')!='done': raise ValueError('03E.6 本次流程未完整成功')
    if not isinstance(pid,str) or not re.fullmatch(r'[0-9]{9}',pid): raise ValueError('商品编号无效')
    if type(n) is not int or not 0<n<=200: raise ValueError('图片数量无效')
    if copy.get('status')!='clipboard_file_count_matched' or copy.get('product_id')!=pid or copy.get('clipboard_file_count')!=n or copy.get('visible_image_candidates')!=n or copy.get('clipboard_owner_matches') is not True: raise ValueError('复制报告与任务不一致')
    if saved.get('status')!='originals_saved' or saved.get('dialog') not in ('closed','no_dialog') or saved.get('product_id')!=pid or saved.get('count')!=n or saved.get('folder')!=run.get('folder'): raise ValueError('归档报告与任务不一致')
    if not isinstance(saved.get('files'),list) or len(saved['files'])!=n: raise ValueError('文件清单数量不符')
    return pid,n

def verify_files(folder, manifest, items, pid, n):
    from PIL import Image
    if manifest.get('product_id')!=pid or manifest.get('count')!=n or manifest.get('files')!=items: raise ValueError('manifest 与归档报告不一致')
    seen=set()
    for i,item in enumerate(items,1):
        name=item.get('filename'); fmt=item.get('format')
        if item.get('index')!=i or fmt not in FORMATS or name!=f'{i:02d}'+FORMATS[fmt]: raise ValueError('图片编号、格式或文件名异常')
        p=folder/name
        if p.is_symlink() or not p.is_file() or p.resolve().parent!=folder.resolve(): raise ValueError('原图缺失或路径异常：'+name)
        size=p.stat().st_size
        if size!=item.get('bytes') or not 0<size<=100*1024*1024: raise ValueError('原图大小不一致：'+name)
        sha=digest(p)
        if sha!=item.get('sha256') or sha in seen: raise ValueError('原图哈希不匹配或重复：'+name)
        seen.add(sha)
        with Image.open(p) as im:
            if im.format!=fmt or im.size!=(item.get('width'),item.get('height')): raise ValueError('原图尺寸或格式不一致：'+name)
            im.verify()
        with Image.open(p) as im: im.load()
    actual={p.name for p in folder.iterdir() if p.name!='manifest.json'}
    if actual!={i['filename'] for i in items}: raise ValueError('归档目录出现额外文件，停止')

def load_ai_settings(root=ROOT):
    path=Path(root)/'data'/'task04_ai_settings.json'
    settings=read(path) if path.exists() else {'mode':'doubao','primary':'豆包'}
    return normalize_settings(settings)

def normalize_settings(settings):
    if not isinstance(settings,dict) or settings.get('mode') not in MODES:
        raise ValueError('网页打开设置无效，请打开工作台的 AI / 浏览器设置')
    mode=settings['mode']; primary=settings.get('primary','豆包')
    if mode!='both': primary=MODES[mode][0]
    if primary not in URLS: raise ValueError('主修图平台无效')
    return {'mode':mode,'primary':primary}

def save_ai_settings(root, settings):
    settings=normalize_settings(settings)
    write(Path(root)/'data'/'task04_ai_settings.json',settings)
    return settings

def request_pages(settings, opener=None, browser_cfg=None):
    settings=normalize_settings(settings)
    if opener is None:
        from task04_browser import load_browser, request_url
        browser_cfg=browser_cfg or load_browser(ROOT)
        opener=lambda url,new: request_url(url,browser_cfg)
    # Open the primary page last so it is normally the selected tab.
    platforms=[p for p in MODES[settings['mode']] if p!=settings['primary']]+[settings['primary']]
    results=[]
    for platform in platforms:
        item={'platform':platform,'url':URLS[platform],'requested':False}
        try: item['requested']=bool(opener(item['url'],new=2))
        except Exception as e: item['error']=str(e)
        results.append(item)
    return results

def prepare(root=ROOT):
    root=Path(root); data=root/'data'
    cfg=read(data/'config.json'); settings=load_ai_settings(root); platform=settings['primary']
    run=read(data/'task03e6_run.json'); copy=read(data/'task03abc_result.json'); saved=read(data/'task03e_result.json')
    pid,n=validate_reports(run,copy,saved)
    base=Path(cfg['output']).expanduser(); folder=Path(saved['folder'])
    if not base.is_absolute() or not folder.is_absolute() or not folder.is_dir(): raise ValueError('原图目录不存在或不是绝对路径')
    base=base.resolve(); folder=folder.resolve()
    if folder.parent != (base/pid/'originals') or not re.fullmatch(r'\d{8}-\d{6}-[a-f0-9]{8}',folder.name): raise ValueError('原图目录与当前商品不对应')
    items=saved['files']; verify_files(folder,read(folder/'manifest.json'),items,pid,n)
    prompt=(root/'prompts'/'image_prompt.txt').read_text(encoding='utf-8-sig').strip()
    if not prompt: raise ValueError('修图提示词为空')
    # Keep user rules unchanged; add only job isolation and one-to-one output requirements.
    prompt+=f'\n\n本次任务共 {n} 张原始图片，仅处理本批，按顺序一图一结果，不拼图、不漏图、不重复。\n'
    from fixed_dialogs import role_id,image_token,image_prompt
    fixed=role_id(root,'image');binding={}
    if fixed:
        if platform!='豆包':raise ValueError('固定豆包对话模式下主修图平台必须选择豆包')
        token=image_token(pid,folder.name,prompt,fixed)
        prompt=image_prompt(prompt,token);binding={'fixed_chat_id':fixed,'image_turn_token':token}
    prompt_sha=hashlib.sha256(prompt.encode('utf-8')).hexdigest()
    job_id=folder.name+'-'+hashlib.sha256((platform+prompt_sha).encode()).hexdigest()[:12]
    parent=base/pid/'image_jobs'; parent.mkdir(parents=True,exist_ok=True)
    target=parent/job_id
    job={'schema':1,'job_id':job_id,'product_id':pid,'platform':platform,'url':URLS[platform], 'status':'ready_for_ai','count':n,'source_folder':str(folder),'source_order':'CF_HDROP 顺序；尚未独立验证与缩略图顺序一致','prompt_sha256':prompt_sha,'files':items,'created_at':datetime.now(timezone.utc).isoformat(),'remote_submitted':False,**binding}
    reused=False
    if target.exists():
        old=read(target/'job.json')
        if any(old.get(k)!=job.get(k) for k in ('job_id','product_id','platform','count','source_folder','prompt_sha256','files','fixed_chat_id','image_turn_token')): raise ValueError('既有任务内容不一致，未覆盖')
        if digest(target/'prompt.txt')!=prompt_sha: raise ValueError('既有任务提示词已变化')
        verify_files(target/'input',read(target/'input'/'manifest.json'),items,pid,n)
        reused=True
    else:
        temp=Path(tempfile.mkdtemp(prefix='.partial-',dir=parent))
        try:
            inp=temp/'input'; inp.mkdir(); (temp/'output').mkdir()
            for item in items: shutil.copyfile(folder/item['filename'],inp/item['filename'])
            shutil.copyfile(folder/'manifest.json',inp/'manifest.json')
            verify_files(inp,read(inp/'manifest.json'),items,pid,n)
            (temp/'prompt.txt').write_bytes(prompt.encode('utf-8'))
            write(temp/'job.json',job)
            temp.rename(target)
        finally:
            if temp.exists(): shutil.rmtree(temp)
    result={'stage':'04A.2','status':'ready_for_ai','browser_settings':settings,'product_id':pid,'count':n,'platform':platform,'source_folder':str(folder),'job_folder':str(target),'input_folder':str(target/'input'),'prompt_file':str(target/'prompt.txt'),'reused':reused,'remote_submitted':False,'files':items,**binding}
    from original_slot_baseline import archive_baseline
    archive_baseline({'root':root,'job':target,'product_id':pid,'count':n,'files':items},result)
    return result

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--open-web',action='store_true'); args=ap.parse_args()
    out={'stage':'04A.2','status':'stopped','remote_submitted':False}
    try:
        out=prepare()
        if args.open_web and out.get('fixed_chat_id'):
            print('固定修图对话模式：保留已设置的原对话，不打开新对话。',flush=True)
        elif args.open_web:
            from task04_browser import load_browser
            out['browser_selection']=load_browser(ROOT)
            out['browser_requests']=request_pages(out['browser_settings'],browser_cfg=out['browser_selection'])
            out['browser_open_requested']=all(x['requested'] for x in out['browser_requests'])
            for x in out['browser_requests']:
                print(x['platform']+'：'+('已请求打开' if x['requested'] else '打开请求失败'),flush=True)
            if not out['browser_open_requested']:
                print('修图任务已准备，但部分网页打开请求失败。',flush=True)
        print('04A.2：原图及修图任务准备成功',flush=True)
        print('商品编号：',out['product_id'],'图片数量：',out['count'],flush=True)
        print('任务目录：',out['job_folder'],flush=True)
        print('未向 AI 上传或发送任务。',flush=True)
        return 0 if not args.open_web or out.get('fixed_chat_id') or out.get('browser_open_requested') else 2
    except Exception as e:
        out['error']=str(e); print('04A 停止：',e,flush=True); return 1
    finally: write(ROOT/'data'/'task04a_result.json',out)
if __name__=='__main__': sys.exit(main())
