"""Historical document task routing, bound to the current ERP product + ASIN.

The latest convenience report is not the task database. Original per-task
reports are authoritative; resumed invocation snapshots are not new tasks.
No test/source-only report may authorize a production write.
"""
import json,re
from pathlib import Path
from amazon_content import canonical
from copy_contract_v39 import validated

RUN_ID=re.compile(r'[a-f0-9]{32}')
SUBMITTED={'submission_ui_completed','submit_dispatched_unverified','submit_outcome_unverified'}
RISK_FLAGS=('send_intent','send_dispatched','write_started','submit_intent','submit_clicked')

def saved_result(r):
    if not r.get('format_validated') or not isinstance(r.get('result'),dict):return None
    try:
        return validated(json.dumps({**r['result'],'product_id':r['product_id'],'task_token':r['task_token']},ensure_ascii=False),r['product_id'],r['task_token'])
    except (ValueError,TypeError,KeyError):return None

def classify(r):
    status=r.get('status');diag=r.get('doubao_draft_diagnostics') or {}
    if status=='submission_ui_completed' and r.get('ui_completion_observed') is True:return 'completed'
    if r.get('submit_intent') or r.get('submit_clicked') or status in SUBMITTED:return 'submit_uncertain'
    if r.get('write_started') or status=='erp_write_incomplete':
        return 'partial_write' if saved_result(r) and isinstance(r.get('before_fields'),dict) and isinstance(r.get('expected_fields'),dict) else 'write_uncertain'
    if saved_result(r):return 'ready_to_fill'
    if r.get('format_validated') or r.get('result'):return 'await_reply'
    # A pre-Send status by itself is insufficient: require durable false
    # send/write/submit flags, no dispatched action, and no positive diagnostic.
    if ((status=='stopped_before_send' or (status=='running' and r.get('phase') in ('locate_product','fetch_amazon','load_amazon_dom','load_amazon_in_browser','save_amazon_source','prepare_copy_prompt','prepare_ai','paste_ai','recover_existing_draft'))) and r.get('write_started') is False and r.get('submit_intent') is False
        and not r.get('submit_clicked') and not r.get('send_dispatched') and diag.get('send_action_started') is not True
        and (r.get('send_intent') is False or (status=='stopped_before_send' and diag.get('send_action_started') is False))):
        return 'unsent'
    if any(r.get(k) for k in RISK_FLAGS) or diag.get('send_action_started') is True:return 'await_reply'
    if r.get('paste_intent'):return 'await_reply' # unknown legacy/incomplete state
    return 'no_action'

def load_tasks(root,repair=False):
    root=Path(root);base=root/'data';records={}
    def read(path):
        try:d=json.loads(path.read_text(encoding='utf-8-sig'))
        except (OSError,ValueError) as e:raise RuntimeError('历史文案报告无法读取：'+path.parent.name+'/'+path.name) from e
        if not isinstance(d,dict):raise RuntimeError('历史文案报告格式错误：'+path.name)
        return d
    latest=base/'amazon_copy_result.json'
    candidates=[]
    if latest.is_file():candidates.append((0,latest.stat().st_mtime_ns,read(latest)))
    for p in sorted((base/'copy_history').glob('*/report.json')):
        d=read(p)
        # An alias is only a progress snapshot of the canonical original ID.
        candidates.append((2 if p.parent.name==d.get('run_id') else 1,p.stat().st_mtime_ns,d))
    for priority,mtime,d in candidates:
        uid=d.get('run_id')
        if d.get('test_only') or d.get('source_only') or d.get('stage')!='amazon_copy' or not isinstance(uid,str) or not RUN_ID.fullmatch(uid):continue
        if uid not in records or records[uid][:2]<(priority,mtime):records[uid]=(priority,mtime,d)
    tasks=[d for _,_,d in records.values()]
    if repair:
        # One-time migration of a legacy latest-only record or an orphaned
        # invocation snapshot, before the convenience report is overwritten.
        from core import write_json
        for d in tasks:
            original=base/'copy_history'/d['run_id']/'report.json'
            if not original.exists():write_json(original,d)
    return tasks

def route(root,pid,url,repair=False):
    url=canonical(url);matched=[];other_link=[]
    for d in load_tasks(root,repair=repair):
        if d.get('product_id')!=pid:continue
        state=classify(d)
        if state=='no_action':continue
        try:same=canonical(d.get('amazon_url'))==url
        except (ValueError,TypeError):same=False
        if same:matched.append((state,d))
        elif state not in ('unsent','no_action'):other_link.append((state,d))
    protective=[(s,d) for s,d in matched if s not in ('unsent','no_action')]
    if other_link:return 'source_changed',other_link[0][1]
    if len(protective)>1:return 'ambiguous_history',None
    if protective:return protective[0]
    if matched:return 'retry_unsent',matched[-1][1]
    return 'new',None
