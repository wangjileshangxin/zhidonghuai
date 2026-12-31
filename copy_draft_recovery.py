"""Resume a positively identified unsent fixed-dialog draft, without resending.

A test draft can only supply input text: production always uses the current
verified source and current prompt. The original test task never authorizes
an ERP write.
"""
import json
from pathlib import Path
from amazon_content import canonical
from doubao_draft_bridge import normalized, fingerprint


def candidates(root, pid, url, source, fixed, prior=None):
    paths=list((Path(root)/'data'/'copy_test_history').glob('*/report.json'))
    paths+=list((Path(root)/'data'/'copy_reset_backups').glob('*/copy_test_history/*/report.json'))
    records=[prior] if isinstance(prior,dict) else []
    for path in paths:
        try:
            if path.is_symlink() or path.stat().st_size>1000000:continue
            records.append(json.loads(path.read_text(encoding='utf-8-sig')))
        except (OSError,ValueError):continue
    found={}
    for r in records:
        try:
            if not isinstance(r,dict) or r.get('product_id')!=pid or canonical(r.get('amazon_url'))!=url:continue
            if r.get('source')!=source or r.get('source_read_verified') is not True:continue
            if r.get('fixed_chat_id') not in (None,fixed) or r.get('platform')!='豆包':continue
            if r.get('status') not in ('stopped_before_send','running') or r.get('send_intent') is not False:continue
            if r.get('status')=='running' and r.get('phase') not in ('prepare_ai','paste_ai','recover_existing_draft'):continue
            if r.get('send_dispatched') or r.get('submit_intent') or r.get('write_started') or r.get('submit_clicked'):continue
            diag=r.get('doubao_draft_diagnostics') or {}
            if diag.get('send_action_started') is True:continue
            prompt=r.get('prompt'); token=r.get('task_token')
            if not isinstance(prompt,str) or not prompt or not isinstance(token,str) or token not in prompt:continue
            found[fingerprint(normalized(prompt))]=prompt
            from doubao_draft_bridge import list_forms
            for form in list_forms(prompt):found[fingerprint(form)]=form
        except (TypeError,ValueError):continue
    # Match a documented damaged paste only to authorize replacement, never Send.
    from copy_contract_v39 import dimension_text,reply_markers
    from copy_task_router import classify
    for path in (Path(root)/'data'/'copy_history').glob('*/completion.json'):
        try:
            if path.is_symlink() or path.stat().st_size>1000000:continue
            r=json.loads(path.read_text(encoding='utf-8-sig'))
            if (r.get('run_id')!=path.parent.name or r.get('product_id')!=pid
                or r.get('fixed_chat_id')!=fixed or r.get('platform')!='豆包'
                or r.get('status')!='stopped_before_send' or r.get('send_intent') is not False
                or r.get('source_read_verified') is not True or r.get('source')!=source
                or canonical(r.get('amazon_url'))!=url or classify(r)!='unsent'):continue
            diag=r['doubao_draft_diagnostics']
            proof=diag['after_paste']
            if diag.get('paste_dispatched') is not True or proof.get('state')!='text_mismatch':continue
            text=r['prompt'];start,end=reply_markers(pid,r['task_token'])
            if text.count(start)!=1 or not text.rstrip().endswith(end):continue
            old=normalized(text)
            damaged=dimension_text(old,'')
            key=fingerprint(damaged)
            if damaged!=old and proof.get('expected_sha256')==fingerprint(old) and proof.get('actual_sha256')==key:
                found[key]=damaged
        except (OSError,KeyError,TypeError,ValueError,AttributeError):continue
    return found
