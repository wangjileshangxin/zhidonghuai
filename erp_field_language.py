"""Narrow label recognition + strict same-language native group fallback."""
import re

LABELS={'txtTitle':'产品标题','txtBrief':'短标题','txtKeys':'关键词','txtBullet':'要点说明','txtIntro':'产品描述'}
OTHER_LANGUAGES=('法语','德语','意大利','西班牙','葡萄牙','荷兰语','荷兰','日语','瑞典语','瑞典','中文','汉语','韩语','俄语','阿拉伯语','泰语','越南语')
ORDER=tuple(LABELS)

def normalized(text):
    return re.sub(r'\s+','',str(text or ''))

def classify_label(aid,text):
    """Check only the actual header, never editor body or a whole page."""
    text=normalized(text)
    if any(lang in text for lang in OTHER_LANGUAGES):return 'conflict'
    if any(label in text for key,label in LABELS.items() if key!=aid):return 'conflict'
    if LABELS[aid] in text and '英语' in text:return 'verified'
    return 'unreadable'

def label_regions(rect):
    l,t,r,b=rect
    # The previous full-width crop (up to 1350 px) was resized by OCR and
    # blurred the left-hand small Chinese text. Only capture the label row.
    h=min(25,b-t)
    return [(l,t,min(r,l+420),t+h),(l,t,min(r,l+560),t+h)]

def crop_variants(image,index):
    from PIL import Image,ImageOps
    scale=3 if index==0 else 2
    if index: image=ImageOps.autocontrast(image.convert('L')).convert('RGB')
    return image.resize((image.width*scale,image.height*scale),Image.Resampling.BICUBIC)

def strictly_grouped(group,fields,is_child):
    """Require all five known controls inside the *same* native language tab.
    A similarly positioned but foreign editor cannot supply language evidence.
    """
    if set(fields)!=set(ORDER) or group.get('aid')!='lans' or group.get('type')!='ZYing.UI.ETabMulti' or not group.get('enabled'):return False
    g=group['hwnd'];gl,gt,gr,gb=group['rect']
    last=gt
    seen=set()
    for aid in ORDER:
        n=fields[aid];l,t,r,b=n['rect'];h=n['hwnd']
        if n.get('aid')!=aid or n.get('type')!='ZYing.UI.ETextAreaMulti' or not n.get('enabled') or h in seen or not is_child(g,h):return False
        if not (gl<=l<r<=gr and last<=t<b<=gb):return False
        last=b;seen.add(h)
    return True

def visible(rect,scroll):
    l,t,r,b=rect;sl,st,sr,sb=scroll
    return sl<=l<r<=sr and st+1<=t<b<=sb-1
