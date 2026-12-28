"""Read only verified browser-chrome URL controls; no DOM injection or guesses."""
import re
from urllib.parse import urlsplit

MARKS='\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\u200b\ufeff'
def is_address_control(name,aid='',cls=''):
    from task04b import address_name
    def compact(s):return re.sub(r'[^a-z0-9]','',str(s or '').casefold())
    # Only explicit address semantics or known omnibox IDs/classes.
    return bool(address_name(name) or compact(aid) in ('omnibox','addressbar','addressandsearchbar','urlbar','chromeomniboxview') or compact(cls) in ('chromeomniboxview','omniboxview'))

def normalized_address(raw):
    if not isinstance(raw,str):return None
    v=raw.translate(dict.fromkeys(map(ord,MARKS))).strip()
    if not v or len(v)>20000 or any(c.isspace() or ord(c)<32 or ord(c)==127 for c in v):return None
    if v.casefold() in ('about:blank','chrome://newtab','chrome://newtab/','about:newtab'):return v
    prefix='view-source:' if v.startswith('view-source:') else ''
    v=v[len(prefix):]
    if '://' not in v:v='https://'+v
    try:
        u=urlsplit(v)
        if u.scheme not in ('http','https') or not u.hostname or '.' not in u.hostname or u.username or u.password or u.port not in (None,80,443):return None
        return prefix+v
    except ValueError:return None

def unique_address(reads):
    """Canonicalizable reads may agree; conflicting URLs never authorize a read."""
    values={normalized_address(x) for x in reads}
    values.discard(None)
    if len(values)>1:raise ValueError('浏览器地址栏存在冲突值')
    return next(iter(values),None)

def wrapper_values(control):
    out=[]
    for read in (lambda:control.get_value(),lambda:control.iface_value.CurrentValue,
                 lambda:control.legacy_properties().get('Value'),lambda:control.iface_text.DocumentRange.GetText(-1)):
        try:out.append(read())
        except Exception:pass
    return out
