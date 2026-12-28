"""Identify a narrowly evidenced reopen after an uncertain copy submission.

Evidence is local UI evidence only. This module performs no ERP actions and
never equates a UI readback with a backend receipt.
"""
import hashlib,json,re
from pathlib import Path


def read(path):
    try:
        if path.is_symlink() or path.stat().st_size>1_000_000:return None
        data=json.loads(path.read_text(encoding='utf-8-sig'))
        return data if isinstance(data,dict) else None
    except (OSError,ValueError):return None


FIELDS=frozenset(('txtTitle','txtBrief','txtKeys','txtBullet','txtIntro'))

def review_key(report):
    bound={k:report[k] for k in ('product_id','run_id','amazon_url','expected_fields')}
    return hashlib.sha256(json.dumps(bound,sort_keys=True,ensure_ascii=False,
                                    separators=(',',':')).encode('utf-8')).hexdigest()

def _read_only_proof(root,prior,original,erp):
    """Can only preserve existing fields. Never authorize a refill or a click."""
    expected=prior.get('expected_fields')
    diag=prior.get('save_diagnostics')
    if not (prior==original and prior.get('stage')=='amazon_copy' and not prior.get('test_only')
            and not prior.get('source_only') and prior.get('marketplace_publish') is False
            and prior.get('write_started') is True and prior.get('format_validated') is True
            and isinstance(prior.get('run_id'),str) and re.fullmatch('[a-f0-9]{32}',prior['run_id'])
            and isinstance(prior.get('amazon_url'),str) and prior['amazon_url']
            and isinstance(expected,dict) and set(expected)==FIELDS
            and all(isinstance(v,str) and v.strip() for v in expected.values())
            and isinstance(diag,dict) and diag.get('state')=='timeout_unverified'
            and diag.get('backend_receipt_verified') is False):
        return None
    digest=review_key(prior)
    evidence=(read(root/'copy_review_receipts.json') or {}).get(digest)
    method=evidence.get('method') if isinstance(evidence,dict) else None
    if method=='operator_verified_after_reopen':
        return {'method':method,'review_key':digest,'read_only':True}
    if (method=='operator_success_screenshot' and diag.get('loading_observed') is True
            and re.fullmatch('[0-9a-f]{64}',str(evidence.get('screenshot_sha256','')))):
        return {'method':method,'review_key':digest,'read_only':True}
    # A new run ID or a second read in the same editor proves nothing. For
    # future products compare the previous native editor with a live one.
    check=getattr(erp,'detail_reopened',None)
    if callable(check) and check(prior['product_id'],diag.get('editor')) is True:
        return {'method':'verified_new_product_detail','read_only':True}
    return None


def reopen_evidence(root,pid,prior,erp=None):
    if not isinstance(prior,dict) or prior.get('product_id')!=pid:return None
    if prior.get('status')!='submit_dispatched_unverified' or prior.get('submit_intent') is not True or prior.get('submit_clicked') is not True or prior.get('fields_verified') is not True:return None
    diag=prior.get('save_diagnostics') or {}
    if not isinstance(diag,dict):return None
    uid=prior.get('resume_run_id') or prior.get('run_id')
    if not isinstance(uid,str) or not re.fullmatch(r'[a-f0-9]{32}',uid):return None
    root=Path(root);completion=root/'data'/'copy_history'/uid/'completion.json'
    original=read(completion)
    if not original:return None
    keys=('run_id','product_id','amazon_url','status','submit_intent','submit_clicked','fields_verified','expected_fields')
    if any(original.get(k)!=prior.get(k) for k in keys):return None
    proof=_read_only_proof(root,prior,original,erp)
    if proof:return proof
    # Keep the legacy, strictly narrower proof for the one-time empty refill.
    if diag.get('loading_observed') is not True or diag.get('last_check_error')!='尚未打开商品详情':return None
    try:cutoff=completion.stat().st_mtime_ns
    except OSError:return None
    for folder in sorted((root/'data'/'batch_history').glob('*')):
        if not folder.is_dir() or folder.is_symlink() or not re.fullmatch(r'[a-f0-9]{32}',folder.name):continue
        p=folder/'report.json';before=folder/'first_before_click.json';after=folder/'first_locator.json'
        report=read(p);b=read(before);a=read(after)
        if not all((report,b,a)):continue
        try:
            if not (cutoff<before.stat().st_mtime_ns<=after.stat().st_mtime_ns<=p.stat().st_mtime_ns):continue
        except OSError:continue
        if report.get('run_id')!=folder.name or report.get('first_product_id')!=pid or report.get('start_navigation_intent')!='第一件商品':continue
        if b.get('status')!='first_click_prepared' or b.get('red_selection') is not None:continue
        if a.get('status')!='first_detail_verified' or a.get('product_id')!=pid:continue
        ev=a.get('evidence') or {}
        if not all(ev.get(k) is True for k in ('red_match','photo_match','price_match','same_grid_control','same_list_total')):continue
        # The report showed the detail was closed during save observation. The
        # subsequent verified card click visibly reflowed the gallery as the
        # product pane reopened; a reused still-open pane is insufficient.
        try:
            br=b['grid']['rect'];ar=a['grid']['rect'];bw=br[2]-br[0];aw=ar[2]-ar[0]
            if min(bw,aw)<=0 or bw-aw<max(250,round(bw*.20)):continue
            if b['grid']['hwnd']!=a['grid']['hwnd']:continue
        except (KeyError,TypeError,IndexError):continue
        return {'batch_run_id':folder.name,'method':'loading_then_closed_detail_and_verified_reopen','after_submit_completion':True}
    return None
