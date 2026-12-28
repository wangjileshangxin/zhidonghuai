"""Resume an explicitly approved draft. No browser send or automated extraction."""
import hashlib, re
from pathlib import Path
from core import write_json
from batch_paste import marker, read, now
from image_stage import JobLock, require
from prompt_paste import confirmed, request_path
REPORT='draft_workflow_result.json'

def review_path(ctx):return ctx['job']/'draft_review.json'

def identity(ctx,r):
    require((r.get('job_id'),r.get('product_id'),r.get('count'),r.get('platform'))==(ctx['job'].name,ctx['product_id'],ctx['count'],ctx['platform']),'记录不属于当前商品任务。')

def snapshot(ctx,r):
    identity(ctx,r)
    sha=r.get('copied_prompt_sha256')
    p=request_path(ctx,sha)
    require(r.get('copied_prompt_file')==p.name,'提示词快照名称不一致。')
    data=p.read_bytes();require(0<len(data)<=128*1024 and hashlib.sha256(data).hexdigest()==sha,'提示词快照校验失败。')
    return data.decode('utf-8'),sha

def status(ctx):
    base={'version':'V0.12','stage':'draft_workflow','job_id':ctx['job'].name,'product_id':ctx['product_id'],'count':ctx['count'],'platform':ctx['platform'],'status':'await_batch_paste','next_action':'paste','attachment_count_verified':False,'prompt_verified_by_operator':False,'manual_submission_confirmed':False,'generation_submitted_by_program':False,'erp_modified':False,'updated_at':now()}
    from auto_draft import load_state
    auto=load_state(ctx)
    if auto is not None:
        identity(ctx,auto)
        require(marker(ctx).exists(),'自动草稿缺少粘贴记录。')
        r=read(marker(ctx));identity(ctx,r)
        if auto.get('status') in ('draft_input_dispatched_unverified','send_dispatched_unverified','send_outcome_unverified','send_intent_recorded'):
            require(r.get('prompt_paste_dispatched') is True,'自动草稿粘贴记录不完整。');snapshot(ctx,r)
            return {**base,'version':'V0.19','status':auto['status'],'next_action':'collect','return_authorized':auto.get('return_authorized') is True,'attachment_count_verified':False,'prompt_verified_by_operator':False,'send_intent':auto.get('send_intent') is True,'send_dispatched':auto.get('send_dispatched') is True}
        return {**base,'version':'V0.19','status':auto['status'],'next_action':'stop','return_authorized':False}
    if not marker(ctx).exists():
        require(not review_path(ctx).exists(),'存在复核记录但缺少粘贴记录，请检查报告。');return base
    r=read(marker(ctx));identity(ctx,r)
    base.update(batch_status=r.get('status'),prompt_status=r.get('prompt_paste_status'),attachment_count_verified=(r.get('attachment_count_verified') is True and r.get('operator_attachment_count')==ctx['count']))
    if review_path(ctx).exists():
        q=read(review_path(ctx));identity(ctx,q);_,sha=snapshot(ctx,r)
        require(q.get('prompt_sha256')==sha and q.get('prompt_verified_by_operator') is True and base['attachment_count_verified'],'复核记录与当前附件或提示词不一致。')
        sent=q.get('manual_submission_confirmed') is True
        return {**base,**q,'status':'manual_submission_confirmed' if sent else 'draft_verified_by_operator','next_action':'collect' if sent else 'confirm_sent','generation_submitted_by_program':False,'erp_modified':False}
    if r.get('prompt_copied') is True:
        require(base['attachment_count_verified'],'附件未完整确认，禁止继续。');snapshot(ctx,r)
        return {**base,'status':'await_draft_review','next_action':'review'}
    if r.get('prompt_paste_intent'):return {**base,'status':'prompt_outcome_unverified','next_action':'stop'}
    return {**base,'status':'await_attachment_review','next_action':'count'}

def publish(ctx):
    out=status(ctx);write_json(ctx['root']/'data'/REPORT,out);return out

def verify_draft(ctx,actual_count,expected_sha):
    with JobLock(ctx):
        require(status(ctx)['next_action']=='review','当前任务不处于待核对状态。')
        r=confirmed(ctx);_,sha=snapshot(ctx,r)
        require(type(actual_count) is int and actual_count==ctx['count'] and sha==expected_sha,'实际附件数量或提示词快照不一致。')
        out={'job_id':ctx['job'].name,'product_id':ctx['product_id'],'count':ctx['count'],'platform':ctx['platform'],'prompt_sha256':sha,'prompt_verified_by_operator':True,'operator_attachment_count':actual_count,'draft_reviewed_at':now(),'manual_submission_confirmed':False,'generation_submitted_by_program':False,'erp_modified':False}
        write_json(review_path(ctx),out);return publish(ctx)

def confirm_sent(ctx):
    with JobLock(ctx):
        s=status(ctx);require(s['next_action']=='confirm_sent','请先核对完整草稿，或已确认发送。')
        r=read(review_path(ctx));r.update(manual_submission_confirmed=True,manual_submission_confirmed_at=now())
        write_json(review_path(ctx),r);return publish(ctx)
