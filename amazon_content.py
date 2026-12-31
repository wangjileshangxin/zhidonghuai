"""Scope Amazon extraction to the URL's ASIN and explicit product sections."""
import re
from urllib.parse import urlsplit
from html.parser import HTMLParser
from urllib.request import Request,urlopen

HOSTS={'amazon.com','www.amazon.com','amazon.co.uk','www.amazon.co.uk','amazon.de','www.amazon.de','amazon.ca','www.amazon.ca','amazon.fr','www.amazon.fr','amazon.it','www.amazon.it','amazon.es','www.amazon.es','amazon.com.au','www.amazon.com.au','amazon.co.jp','www.amazon.co.jp'}

def canonical(raw):
    s=str(raw or '').strip()
    if not s or len(s)>20000:raise ValueError('采集网址为空或过长')
    # Only a single URL; tracking query is discarded, not sent to AI.
    if any(c.isspace() for c in s):raise ValueError('采集网址含空白或多个链接，请核对原网址')
    u=urlsplit(s if '://' in s else 'https://'+s)
    if u.scheme!='https' or u.hostname not in HOSTS or u.username or u.password or u.port not in (443,None):raise ValueError('采集网址不是支持的 Amazon HTTPS 商品页')
    m=re.search(r'/(?:dp|gp/product)/([A-Z0-9]{10})(?:/|$)',u.path,re.I)
    if not m:raise ValueError('采集网址没有可核实的商品 ASIN')
    return 'https://'+u.hostname.removeprefix('www.')+'/dp/'+m.group(1).upper()

def asin(url):return canonical(url).rsplit('/',1)[-1]

class Node:
    def __init__(self,tag,attrs,parent=None):self.tag=tag;self.attrs=dict(attrs);self.parent=parent;self.children=[]
    def text(self):
        if self.tag in ('script','style','noscript','svg'):return ''
        return ' '.join(x if isinstance(x,str) else x.text() for x in self.children)
    def walk(self):
        yield self
        for x in self.children:
            if not isinstance(x,str):yield from x.walk()

class Tree(HTMLParser):
    VOID={'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}
    def __init__(self):super().__init__(convert_charrefs=True);self.root=Node('root',{});self.cursor=self.root
    def handle_starttag(self,tag,attrs):
        x=Node(tag,attrs,self.cursor);self.cursor.children.append(x)
        if tag not in self.VOID:self.cursor=x
    def handle_startendtag(self,tag,attrs):self.handle_starttag(tag,attrs);self.handle_endtag(tag)
    def handle_endtag(self,tag):
        x=self.cursor
        while x.parent:
            if x.tag==tag:self.cursor=x.parent;return
            x=x.parent
    def handle_data(self,data):self.cursor.children.append(data)

def clean(text):return re.sub(r'\s+',' ',str(text or '')).strip()

def check_content(title,bullets,description,*,allow_partial=False,selected_color=None,item_model=None):
    title=clean(title)
    if (title or not allow_partial) and (len(title)<5 or len(title)>1500 or not re.search(r'[A-Za-z]',title)):raise ValueError('没有明确的亚马逊商品标题')
    if re.search(r'robot check|captcha|sign.in|sorry, something went wrong|page not found',title,re.I):raise ValueError('亚马逊页面要求验证或不可访问')
    if not isinstance(bullets,list):raise ValueError('要点数据异常')
    normalized=[]
    for item in bullets:
        s=clean(item)
        if s and s not in normalized and s.casefold() not in ('see more','about this item','show more','make sure this fits by entering your model number.'):normalized.append(s)
    if len(normalized)>25 or any(len(x)>4000 for x in normalized):raise ValueError('要点区域识别异常')
    # Preserve actual description line breaks (reference numbers, fitment).
    description='\n'.join(x for x in (clean(line) for line in str(description or '').splitlines()) if x)
    if len(description)>30000:raise ValueError('产品描述范围过大，停止提取')
    if not (title or normalized or description):raise ValueError('三个目标区域均未取得有效原文，不能生成文案')
    extra={}
    if item_model is not None and clean(item_model):
        if not isinstance(item_model,str) or len(clean(item_model))>80:raise ValueError('商品型号格式异常')
        extra['item_model']=clean(item_model)
    if selected_color is not None and clean(selected_color):
        if not isinstance(selected_color,str) or not 0<len(clean(selected_color))<=80:raise ValueError('选中颜色格式异常')
        extra['selected_color']=clean(selected_color)
    return {**extra,'title':title,'bullets':normalized,'description':description,'missing_sections':[k for k,v in [('title',title),('bullets',normalized),('description',description)] if not v]}

def parse_html(html):
    if not isinstance(html,str) or len(html)>16_000_000:raise ValueError('网页过大')
    p=Tree();p.feed(html)
    nodes=list(p.root.walk())
    def byid(name):
        return [n for n in nodes if n.attrs.get('id')==name]
    titles=byid('productTitle')
    if len(titles)!=1:raise ValueError('网页没有唯一 productTitle（可能需要登录或验证）')
    areas=byid('feature-bullets')
    bullets=[]
    if len(areas)==1:
        for node in areas[0].walk():
            if node.tag=='li':
                if 'aok-hidden' in node.attrs.get('class','').split():continue
                bullets.append(node.text())
    elif len(areas)>1:raise ValueError('商品要点区域不唯一')
    desc=byid('productDescription')
    if len(desc)>1:raise ValueError('商品描述区域不唯一')
    # A+ may be images or marketing content; never use reviews/Q&A as description.
    return check_content(titles[0].text(),bullets,desc[0].text() if desc else '')

def fetch_public(url,opener=urlopen):
    url=canonical(url)
    # No credentials, cookies, proxy tricks, CAPTCHA solving, or private endpoints.
    req=Request(url,headers={'User-Agent':'Mozilla/5.0 (compatible; ProductListingReader/1.0)','Accept':'text/html'})
    with opener(req,timeout=20) as r:
        if asin(r.geturl())!=asin(url) or canonical(r.geturl())!=url:raise ValueError('Amazon 跳转到不同商品')
        data=r.read(16_000_001)
        if len(data)>16_000_000:raise ValueError('网页过大')
        typ=r.headers.get('Content-Type','')
        if 'html' not in typ.lower():raise ValueError('没有返回商品 HTML')
        charset=r.headers.get_content_charset() or 'utf-8'
        return parse_html(data.decode(charset,errors='replace'))
