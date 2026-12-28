"""Editable local image rules; copy only after current batch attachment confirmation."""
import hashlib
import os
import tempfile
from pathlib import Path
from image_stage import JobLock, require
from batch_paste import marker, read, persist, now

MAX_RULE_BYTES=120*1024

def validate_rules(text):
    require(isinstance(text,str) and bool(text.strip()),'提示词不能为空，请先输入完整规则。')
    require('\x00' not in text and len(text.encode('utf-8'))<=MAX_RULE_BYTES,'提示词包含无效字符或超过120 KB。')
    return text

RULE_FILES={'image':'image_prompt.txt','copy':'copy_prompt.txt'}

def rule_file(kind):
    require(kind in RULE_FILES,'提示词类型无效。')
    return RULE_FILES[kind]

def read_rules(root,kind='image'):
    return (Path(root)/'prompts'/rule_file(kind)).read_text(encoding='utf-8-sig')

def read_default_rules(root,kind='image'):
    return validate_rules((Path(root)/'default_prompts'/rule_file(kind)).read_text(encoding='utf-8-sig'))

def atomic_text(path,text):
    path=Path(path)
    fd,tmp=tempfile.mkstemp(prefix='.prompt-',suffix='.tmp',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:f.write(text.encode('utf-8'))
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def save_rules(root,text,kind='image'):
    text=validate_rules(text)
    path=Path(root)/'prompts'/rule_file(kind)
    require(not path.is_symlink(),'提示词文件链接异常，未保存。')
    atomic_text(path,text)
    return text

def install_copy_template_once(root):
    """Install the user-requested V0.46 copy template once; keep old copy rules.
    Subsequent edits remain authoritative; image prompt is never changed.
    """
    root=Path(root);marker=root/'data'/'copy_template_v46_applied.json'
    default=root/'default_prompts'/'copy_prompt.txt'
    if marker.exists() or not default.is_file():return False
    template=read_default_rules(root,'copy')
    path=root/'prompts'/'copy_prompt.txt'
    old=path.read_text(encoding='utf-8-sig') if path.exists() else ''
    if old!=template:
        backup=path.with_name('copy_prompt_before_v46.txt')
        if path.exists() and not backup.exists():atomic_text(backup,old)
        save_rules(root,template,'copy')
    from core import write_json
    write_json(marker,{'version':'V0.46C','applied':True,'backup_preserved':(path.with_name('copy_prompt_before_v46.txt')).exists()})
    return True

def batch_text(text,count):
    text=validate_rules(text)
    require(type(count) is int and 1<=count<=200,'图片数量无效。')
    return text.rstrip()+f'\n\n本次任务共 {count} 张原始图片，仅处理本批，按顺序一图一结果，不拼图、不漏图、不重复。\n'

def copy_confirmed_prompt(ctx,text,clipboard_writer):
    """Keep immutable task prompt untouched. Record exact outgoing rules separately."""
    final=batch_text(text,ctx['count'])
    sha=hashlib.sha256(final.encode('utf-8')).hexdigest()
    with JobLock(ctx):
        require(marker(ctx).is_file(),'没有本批次粘贴记录。')
        r=read(marker(ctx))
        require(r.get('job_id')==ctx['job'].name and r.get('product_id')==ctx['product_id'] and r.get('count')==ctx['count'],'粘贴记录与当前任务不匹配。')
        require(r.get('attachment_count_verified') is True and r.get('operator_attachment_count')==ctx['count'] and r.get('status')=='attachments_confirmed_by_operator','请先核对当前商品全部附件数量，数量一致后再复制提示词。')
        snapshot=ctx['job']/f'batch_prompt_{sha}.txt'
        require(not snapshot.is_symlink(),'提示词快照路径异常。')
        if snapshot.exists():require(snapshot.read_bytes()==final.encode('utf-8'),'提示词快照内容异常。')
        else:atomic_text(snapshot,final)
        clipboard_writer(final)
        r.update(prompt_copied=True,prompt_copied_at=now(),prompt_source='workbench_editor',prompt_editor_version='V0.11',copied_prompt_sha256=sha,copied_prompt_file=snapshot.name,generation_submitted=False)
        persist(ctx,r,True)
    return r
