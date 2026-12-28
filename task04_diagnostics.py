"""Bounded local accessibility diagnostics and optional foreground screenshot.
No browser scripting, clicks, form values, uploads or remote submissions.
"""
from pathlib import Path
import time
from task04_visual import rect4

CONTROL_TYPES={50004:'Edit',50025:'Custom',50026:'Group',50030:'Document',50033:'Pane',50020:'Text',50000:'Button',50005:'Hyperlink',50006:'Image'}


def raw_document(root, walker, get, summarize, address_nodes, limit=1200, seconds=4, now=time.monotonic):
    """Only walk descendants of the already address-verified document.
    Retain aggregate counts and anonymous candidate metadata, not names or values.
    A raw candidate is diagnostic only: never authorize actions from it.
    """
    nodes=[]; geometry=[]; count=0; errors=0; truncated=False; start=now(); stack=[(root,False)]
    while stack:
        if count>=limit or now()-start>=seconds:
            truncated=True; break
        element, sibling=stack.pop(); count+=1
        try:
            if sibling:
                nxt=walker.GetNextSiblingElement(element)
                if nxt: stack.append((nxt,True))
            child=walker.GetFirstChildElement(element)
            if child: stack.append((child,True))
            if get(element,30022) is not False or get(element,30010) is not True: continue
            kind=CONTROL_TYPES.get(get(element,30003),'Other')
            role=get(element,30101); role=role if isinstance(role,str) else ''
            focusable=get(element,30009) is True
            val=get(element,30043) is True; txt=get(element,30040) is True
            n={'kind':kind,'in_document':True,'browser_chrome':False,'visible':True,'enabled':True,'role':role,'focusable':focusable,'value_pattern':val,'text_pattern':txt}
            candidate=kind=='Edit' or role.casefold()=='textbox' or (kind in ('Group','Pane','Custom','Document') and focusable and (val or txt))
            if candidate:
                n['password']=get(element,30019) is not False # unknown is not safe
                n['read_only']=get(element,30046) if val else None
                n['name']=get(element,30005) or ''; n['id']=get(element,30011) or ''
                if not n['password'] and n['read_only'] is not True:
                    geometry.append({'kind':kind,'focusable':focusable,'text_pattern':txt,'rect':rect4(get(element,30001))})
            nodes.append(n)
        except Exception:
            errors+=1
    result=summarize(address_nodes+nodes)
    return {'state':'partial' if truncated or errors else 'scanned','visited':count,'errors':errors,'truncated':truncated,'controls':(result or {}).get('control_diagnostics',{}),'composer_candidate_only':bool((result or {}).get('composer_detected')),'candidate_geometry':geometry[:40]}


def raw_scan(roots, summarize, address_nodes):
    from pywinauto.uia_defines import IUIA
    walker=IUIA().iuia.RawViewWalker
    def get(el,p):
        try: return el.GetCurrentPropertyValue(p)
        except Exception: return None
    if len(roots)!=1: return {'state':'document_root_ambiguous','root_count':len(roots)}
    return raw_document(roots[0].element_info.element,walker,get,summarize,address_nodes)


def capture_client(page, folder, g, pid_for, grab, screen_bounds):
    """Capture only selected foreground browser client; save locally after recheck."""
    h=page['hwnd']; pid=page['pid']
    def valid():
        return (g.IsWindow(h) and g.IsWindowVisible(h) and not g.IsIconic(h)
                and g.GetForegroundWindow()==h and pid_for(h)==pid
                and g.GetClassName(h) in ('Chrome_WidgetWin_1','MozillaWindowClass'))
    def bounds():
        l,t,r,b=g.GetClientRect(h)
        a=g.ClientToScreen(h,(l,t)); z=g.ClientToScreen(h,(r,b))
        return (*a,*z)
    if not page.get('address_verified') or not valid(): return {'status':'skipped_not_verified_foreground'}
    rect=bounds(); l,t,r,b=rect; sl,st,sr,sb=screen_bounds
    if not (sl<=l<r<=sr and st<=t<b<=sb and r-l>=200 and b-t>=200): return {'status':'skipped_invalid_bounds'}
    img=grab(bbox=rect,all_screens=True)
    if not valid() or bounds()!=rect: return {'status':'skipped_window_changed'}
    if img.size!=(r-l,b-t): return {'status':'skipped_size_mismatch'}
    folder=Path(folder); folder.mkdir(parents=True,exist_ok=True)
    path=folder/'task04b_page.png'; temp=folder/'task04b_page.tmp.png'
    img.save(temp,format='PNG'); temp.replace(path)
    return {'status':'saved_local_only','filename':path.name,'width':img.width,'height':img.height,'screen_origin':[l,t],'privacy':'截图可能含聊天或账户信息；发送前请自行检查，可不发送。'}


def local_screenshot(page, folder):
    import win32gui as g, win32process as wp, win32api as wa
    from PIL import ImageGrab
    x,y,w,h=[wa.GetSystemMetrics(i) for i in (76,77,78,79)]
    return capture_client(page,folder,g,lambda h:wp.GetWindowThreadProcessId(h)[1],ImageGrab.grab,(x,y,x+w,y+h))
