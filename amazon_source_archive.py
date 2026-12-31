"""Save verified source before AI/ERP operations; never overwrite another run."""
import json,re
from datetime import datetime,timezone
from pathlib import Path
from amazon_content import canonical,check_content
from core import write_json
from prompt_editor import atomic_text

def source_text(source):
    bullets=source.get('bullets',[])
    return (('商品型号：'+source['item_model']+'\n' if source.get('item_model') else '')+('当前选中 Color：'+source['selected_color']+'\n\n' if source.get('selected_color') else '')+'原标题：\n'+(source.get('title') or '（未读取到原标题）')+'\n\n原五点描述：\n'+
            ('\n'.join(f'{i+1}. {b}' for i,b in enumerate(bullets)) if bullets else '（未读取到原五点描述）')+
            '\n\n原产品描述：\n'+(source.get('description') or '（未读取到原产品描述）')+'\n')

def archive_source(root,pid,url,run_id,source,method):
    # No guessed title, no stale product fallback, and no path traversal.
    if not re.fullmatch(r'[0-9]{9}',str(pid)) or not re.fullmatch(r'[a-f0-9]{32}',str(run_id)):
        raise ValueError('原文归档的商品编号或任务编号无效')
    url=canonical(url);asin=url.rsplit('/',1)[-1]
    normalized=check_content(source.get('title'),source.get('bullets'),source.get('description'),allow_partial=True,selected_color=source.get('selected_color'),item_model=source.get('item_model'))
    root=Path(root);folder=root/'data'/'amazon_sources'/str(pid)/asin/run_id
    folder.mkdir(parents=True,exist_ok=False)
    record={'product_id':str(pid),'asin':asin,'amazon_url':url,'run_id':run_id,'source_method':method,
            'saved_at':datetime.now(timezone.utc).isoformat(),'source':normalized}
    jp=folder/'amazon_source.json';tp=folder/'amazon_source.txt'
    text='商品编号：'+str(pid)+'\nASIN：'+asin+'\n商品网址：'+url+'\n\n'+source_text(normalized)
    write_json(jp,record);atomic_text(tp,text)
    if json.loads(jp.read_text(encoding='utf-8'))!=record or tp.read_text(encoding='utf-8')!=text:
        raise RuntimeError('亚马逊原文文件回读不一致，未确认保存')
    return {'source_saved':True,'source_file':str(tp.relative_to(root)),'source_json':str(jp.relative_to(root)),
            'source_missing_sections':normalized['missing_sections']}
