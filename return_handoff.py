"""Automatic ERP handoff of only a complete, verified current Doubao result."""
import hashlib, re
from image_stage import read, require, read_limited
from draft_flow import identity, status
from auto_draft import load_state, authorize_return
from visual_download import verified_return_files
from erp_return import current, prepare, checked_paths, record

def automatic_paths(ctx, event=None):
    p=ctx['job']/'visual_download.json'
    require(p.is_file(),'未找到本批下载记录。')
    d=read(p);identity(ctx,d)
    require(ctx['platform']=='豆包' and 1<=ctx['count']<=20,'不属于方案B支持的图片任务。')
    require(d.get('status')=='download_file_observed' and (d.get('click_intent') is True or
            (d.get('mode')=='extension_images' and ctx.get('fixed_chat_id') and d.get('actual_result_count_verified') is True
            and len(d.get('gallery_items',[]))==ctx['count'] and all(x.get('source_file')=='extension' for x in d['gallery_items'])))
            and d.get('downloaded_count')==ctx['count']
            and d.get('conversation_binding')=='generation_record','本批下载未全部完成或尚未绑定正式对话。')
    if event is not None:
        identity(ctx,event)
        require(all(event.get(k)==d.get(k) for k in ('run_id','conversation_id','status','downloaded_count','conversation_binding','click_intent','actual_result_count_verified')),
                '下载结束通知与本批持久化记录不一致。')
    a=load_state(ctx)
    require(a and a.get('status')=='send_dispatched_unverified' and a.get('send_dispatched') is True
            and a.get('prompt_paste_dispatched') is True,'未核实本次发送记录。')
    identity(ctx,a)
    g=read(ctx['job']/'generation.json');identity(ctx,g)
    cid=d.get('conversation_id')
    require(isinstance(cid,str) and re.fullmatch(r'[0-9]{8,30}',cid) and g.get('conversation_id')==cid
            and g.get('status')=='completion_observed'
            and a.get('run_id') and a.get('run_id')==g.get('run_id')==d.get('run_id'),
            '生成、发送、下载未绑定同一正式对话。')
    paths=verified_return_files(ctx)
    require(len(paths)==ctx['count'],'本批归档文件不完整、未核实或已变化。')
    return paths

def prepare_automatic(ctx,event=None):
    paths=automatic_paths(ctx,event)
    st=status(ctx)
    r=current(ctx) if st.get('manual_submission_confirmed') or st.get('return_authorized') else None
    if r is None:
        require(not record(ctx).exists(),'已有回传记录但授权异常，禁止重复添加。')
        if not st.get('manual_submission_confirmed') and not st.get('return_authorized'):
            authorize_return(ctx,automatic=True)
        r=prepare(ctx,paths)
    else:
        require(r.get('status') in ('prepared','stopped_before_dispatch') and r.get('upload_dispatched') is False,
                '已有回传尝试或结果待核实，禁止自动重复添加。')
    archived=checked_paths(ctx,r)
    require(tuple(hashlib.sha256(read_limited(p)).hexdigest() for p in archived)==
            tuple(hashlib.sha256(read_limited(p)).hexdigest() for p in paths),
            '已准备的回传文件与本批下载不一致。未自动添加。')
    return r
