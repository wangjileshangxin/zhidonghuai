"""Single entry: close only known stale success dialog, re-copy, archive, close new dialog."""
import json, re, shutil, sys, uuid, traceback, time
from pathlib import Path
from datetime import datetime
ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data'
NAMES=('task02f2_result.json','task03abc_result.json','task03e_result.json')

def verified(report,expected=None):
    pid=report.get('product_id',''); h=report.get('history',[])
    return (report.get('status')=='detail_id_verified' and isinstance(pid,str)
            and re.fullmatch(r'\d{9}',pid) is not None and len(h)>=2
            and all(x.get('state')=='verified' and x.get('tab_ids')==[pid]
                    and x.get('sale_ids')==[pid] and (expected is None or expected==pid)
                    and (x.get('body_ids')==[pid] or (
                         x.get('body_ids')==[] and x.get('identity_source')=='batch_sale_tab'
                         and expected==pid==x.get('expected_pid') and x.get('all_tab_ids',[]).count(pid)==1)) for x in h[-2:]))

def preserve(data):
    existing=[data/n for n in NAMES if (data/n).is_file()]
    if not existing: return None
    dest=data/'history'/(datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]); dest.mkdir(parents=True)
    for p in existing: shutil.copy2(p,dest/p.name)
    # Delete only after all snapshots have been made.
    for p in existing: p.unlink()
    return dest

def pipeline(data, close, detail_run, copy_run, archive_run, log, publish=lambda:None,expected=None):
    log['phase']='preflight'; log['preflight']={}
    log['preflight']['status']=close(report=log['preflight'])
    log['phase']='preserve_reports'; publish()
    history=preserve(data)
    if history: log['previous_reports']=str(history)
    log['phase']='detail'; publish()
    detail_run(); report=json.loads((data/NAMES[0]).read_text(encoding='utf-8-sig'))
    if not verified(report,expected):
        state=(report.get('wait_checks') or [{}])[-1].get('state','unknown')
        reason={'awaiting_labelled_id':'未读到详情正文的产品编号','awaiting_matching_tab':'未读到匹配的商品标签页编号',
                'awaiting_sale_control':'商品详情控件未就绪','detail_obstructed':'商品编号区域被遮挡',
                'detail_geometry':'商品详情顶部未完整显示','loading':'商品仍在加载','verified':'未取得两次一致的编号'}.get(state,'详情编号未核实')
        raise RuntimeError(reason+'（'+str(state)+'）。请将智赢详情滚到顶部，露出商品标签和产品编号后继续。')
    log['product_id']=report['product_id']
    log['phase']='copy'; publish()
    copy_run(expected_product_id=report['product_id'])
    copied=json.loads((data/NAMES[1]).read_text(encoding='utf-8-sig'))
    from task03e import verified_copy
    if not verified_copy(copied) or copied['product_id']!=report['product_id']: raise RuntimeError('本次复制报告未通过验证，不保存旧剪贴板')
    log['phase']='archive'; publish()
    out=archive_run(copied)
    if out.get('status')!='originals_saved' or out.get('dialog') not in ('closed','no_dialog'):
        raise RuntimeError('原图保存或弹窗清理尚未完全通过，停止')
    log.update(status='complete',phase='done',folder=out['folder'],count=out['count'])

def main():
    DATA.mkdir(exist_ok=True)
    log={'stage':'03E.6','status':'started','phase':'startup','python':sys.executable,'started_at':datetime.now().isoformat()}
    dest=DATA/'task03e6_run.json'
    started=time.monotonic()
    def save():
        from core import write_json
        log.update(elapsed_seconds=round(time.monotonic()-started,2),updated_at=datetime.now().isoformat());write_json(dest,log)
    save()
    try:
        print('03E.6: 正在检查智赢窗口及残留提示框...',flush=True)
        import task02f2, task03abc, task03e
        from task03_dialog import close_copy_dialog
        def close(report):
            try: return close_copy_dialog(report=report)
            finally: save()
        expected=sys.argv[1] if len(sys.argv)>1 else None
        if expected is not None and not re.fullmatch('[0-9]{9}',expected):raise ValueError('商品编号无效')
        pipeline(DATA,close,lambda:task02f2.run(expected),task03abc.run,task03e.run,log,save,expected)
        print('原图保存及弹窗清理完成：',log['folder'],flush=True)
    except Exception as e:
        log.update(status='stopped',error=str(e),traceback=traceback.format_exc()); raise
    finally:
        save()

if __name__=='__main__':
    try: main()
    except Exception as e: print('停止：',e,flush=True); sys.exit(1)
