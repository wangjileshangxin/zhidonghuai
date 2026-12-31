"""V0.12: operator-approved prompt paste into the current Doubao draft, no Send."""
import argparse
import hashlib
import re
import sys
import time
from pathlib import Path
from batch_paste import WindowsAdapter, marker, read, persist, now
from image_stage import load_job, JobLock, require, StageError
from prompt_editor import batch_text, atomic_text, MAX_RULE_BYTES
from core import write_json

ROOT=Path(__file__).resolve().parent
REPORT='prompt_paste_result.json'

def confirmed(ctx):
    require(marker(ctx).is_file(),'请先完成整批图片粘贴及附件核对。')
    r=read(marker(ctx))
    require(r.get('job_id')==ctx['job'].name and r.get('product_id')==ctx['product_id'] and r.get('count')==ctx['count'] and r.get('platform')==ctx['platform'],'当前附件记录与商品不一致。')
    require(r.get('status')=='attachments_confirmed_by_operator' and r.get('attachment_count_verified') is True and r.get('operator_attachment_count')==ctx['count'],'请先核对已上传的全部附件。')
    require(not r.get('generation_submitted'),'已有生成提交记录，请勿再次输入。')
    return r

def request_path(ctx,sha):
    require(isinstance(sha,str) and re.fullmatch('[0-9a-f]{64}',sha),'提示词摘要无效。')
    p=ctx['job']/f'batch_prompt_{sha}.txt'
    require(not p.is_symlink(),'提示词文件链接异常。')
    return p

def prepare_request(ctx,text):
    final=batch_text(text,ctx['count']); sha=hashlib.sha256(final.encode('utf-8')).hexdigest()
    with JobLock(ctx):
        r=confirmed(ctx)
        require(not r.get('prompt_paste_intent'),'本批提示词已有自动粘贴尝试；请查看原对话，不再自动重复。')
        p=request_path(ctx,sha)
        if p.exists():require(p.read_bytes()==final.encode('utf-8'),'提示词快照已变化。')
        else:atomic_text(p,final)
    return sha

class PromptAdapter(WindowsAdapter):
    def set_text(self,text):
        self.guard();g,cb,con=self.g,self.cb,self.con
        h=g.CreateWindowEx(0,'STATIC','ZYing local prompt',0,0,0,0,0,0,0,self.wa.GetModuleHandle(None),None)
        try:
            deadline=time.monotonic()+5
            while True:
                self.guard()
                try:cb.OpenClipboard(h);break
                except Exception:
                    if time.monotonic()>=deadline:raise StageError('剪贴板被占用。') from None
                    time.sleep(.1)
            try:
                cb.EmptyClipboard();cb.SetClipboardText(text,con.CF_UNICODETEXT)
                require(cb.GetClipboardData(con.CF_UNICODETEXT)==text,'提示词剪贴板核对失败。')
            finally:cb.CloseClipboard()
            return self.sequence()
        finally:g.DestroyWindow(h)
    def verify_text(self,text,seq):
        self.guard();require(self.sequence()==seq,'提示词剪贴板已变化。')
        self.open_checked_clipboard(seq)
        try:require(self.cb.GetClipboardData(self.con.CF_UNICODETEXT)==text,'剪贴板不是当前提示词。')
        finally:self.cb.CloseClipboard()
        require(self.sequence()==seq,'提示词剪贴板已变化。')

def execute(root,uid,job,sha,adapter_factory=PromptAdapter):
    root=Path(root);ctx=load_job(root)
    out={'version':'V0.12','stage':'prompt_paste','run_id':uid,'job_id':job,'product_id':ctx['product_id'],'count':ctx['count'],'started_at':now(),'status':'checking','prompt_paste_dispatched':False,'prompt_verified':False,'generation_submitted':False,'erp_modified':False}
    report=root/'data'/REPORT
    def publish():write_json(report,out)
    publish()
    with JobLock(ctx):
        r=None;armed=False
        try:
            require(ctx['job'].name==job and ctx['platform']=='豆包','当前修图任务已变化。')
            r=confirmed(ctx)
            require(not r.get('prompt_paste_intent'),'本批已有提示词自动粘贴尝试，请检查豆包，不重复输入。')
            p=request_path(ctx,sha);data=p.read_bytes()
            require(len(data)<=MAX_RULE_BYTES+1024 and hashlib.sha256(data).hexdigest()==sha,'提示词快照校验失败。')
            text=data.decode('utf-8');require(bool(text.strip()) and '\x00' not in text,'提示词无效。')
            a=adapter_factory(root);pt,vis=a.preflight();out.update(phase='clipboard',visual=vis,prompt_sha256=sha);publish()
            seq=a.set_text(text);a.verify_text(text,seq)
            pt,vis=a.preflight();a.verify_text(text,seq);a.click(pt);a.verify_text(text,seq)
            require(a.empty_address(),'豆包新对话地址未通过复查。');a.verify_text(text,seq)
            # Record intent before key dispatch; do not repeat on uncertain outcome.
            r.update(prompt_paste_intent=True,prompt_paste_run_id=uid,prompt_paste_status='intent_recorded',prompt_copied=True,prompt_copied_at=now(),prompt_source='workbench_editor',prompt_editor_version='V0.12',copied_prompt_sha256=sha,copied_prompt_file=p.name)
            armed=True;persist(ctx,r,True)
            out.update(status='intent_recorded',phase='paste');publish()
            a.paste();out.update(status='prompt_paste_dispatched_unverified',prompt_paste_dispatched=True,phase='await_visual_review')
        except Exception as e:
            out.update(status='prompt_outcome_unverified' if armed else 'stopped_before_paste',error=str(e) if isinstance(e,(StageError,ValueError,RuntimeError)) else type(e).__name__)
        out['finished_at']=now()
        if armed and r is not None:
            r.update(prompt_paste_status=out['status'],prompt_paste_dispatched=out['prompt_paste_dispatched'],prompt_verified=False,prompt_paste_finished_at=out['finished_at']);persist(ctx,r,True)
        publish();return out

def main():
    p=argparse.ArgumentParser();p.add_argument('--run-id',required=True);p.add_argument('--job',required=True);p.add_argument('--sha',required=True);a=p.parse_args()
    try:return 0 if execute(ROOT,a.run_id,a.job,a.sha)['status']=='prompt_paste_dispatched_unverified' else 2
    except Exception as e:
        write_json(ROOT/'data'/REPORT,{'version':'V0.12','run_id':a.run_id,'job_id':a.job,'status':'worker_outcome_unverified','error':type(e).__name__,'generation_submitted':False,'finished_at':now()});return 2
if __name__=='__main__':sys.exit(main())
