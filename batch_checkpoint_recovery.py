"""Find a compatible, verified interrupted batch without mutating its history."""
from pathlib import Path
from workflow_integrated import read

def candidate(root,latest,limit):
    from next_product import verified_predecessor
    if not isinstance(latest,dict) or latest.get('stage')!='batch_workflow':return None
    # This recovery is for a stopped/restarted run whose list identity remains
    # anchored to the same first product and total. Never infer it from quantity alone.
    if latest.get('status')=='completed':return None
    first=latest.get('first_product_id');total=latest.get('list_total')
    if not first or type(total) is not int or total<1:return None
    choices=[]
    for folder in (Path(root)/'data'/'batch_history').glob('*'):
        try:
            if not folder.is_dir() or folder.is_symlink():continue
            r=read(folder/'report.json');rows=r.get('products')
            if r.get('stage')!='batch_workflow' or r.get('run_id')!=folder.name or r.get('status') not in ('stopped','operator_stopped','running') or r.get('limit')!=limit:continue
            if r.get('first_product_id')!=first or r.get('list_total')!=total or not isinstance(rows,list) or len(rows)<2:continue
            pending=rows[-1];done=rows[:-1]
            if not all(isinstance(x,dict) and verified_predecessor(x) for x in done):continue
            if not isinstance(pending,dict) or pending.get('status') not in ('stopped','running') or pending.get('index')!=len(done)+1:continue
            prev=done[-1]
            if prev.get('navigation_verified') is not True or prev.get('next_product_id')!=pending.get('product_id'):continue
            if any(x.get('status')=='skipped' and x.get('next_product_id')!=rows[i+1].get('product_id') for i,x in enumerate(done)):continue
            successes=sum(x.get('status')=='completed' for x in done)
            if r.get('completed_count')!=successes or r.get('current_product_id')!=pending.get('product_id'):continue
            if type(latest.get('completed_count')) is int and latest['completed_count']>successes:continue
            if not isinstance(prev.get('plan'),dict) or not prev['plan'].get('target_hash'):continue
            choices.append((str(r.get('started_at') or ''),folder.name,r))
        except (OSError,ValueError,TypeError,KeyError):continue
    if not choices:return None
    choices.sort(key=lambda x:(x[0],x[1]))
    return choices[-1][2]
