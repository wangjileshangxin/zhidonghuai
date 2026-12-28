"""04B: read-only browser readiness check, no AI submission or ERP changes."""
from pathlib import Path
from adaptive_wait import delay_for, is_hung, BROWSER_TIMEOUT
from urllib.parse import urlsplit
from datetime import datetime, timezone
import json, re, sys, time, subprocess
from task04_browser import load_browser, resolve_browser, page_matches, request_url, EXES
from task04_focus import choose_page, bring_browser
from task04_diagnostics import raw_scan, local_screenshot
from task04_visual import visual_check
from task04a import read, write, digest, verify_files, load_ai_settings, request_pages, MODES, URLS
ROOT=Path(__file__).resolve().parent
HOSTS={'豆包':{'doubao.com','www.doubao.com'}, 'ChatGPT':{'chatgpt.com','www.chatgpt.com'}}
ADDRESS_WORDS=('address and search bar','address bar','search or enter','地址栏','地址和搜索栏','地址和搜索','搜索或输入','搜索或键入','搜索或在','網址列','網址和搜尋','address and search')
COMPOSER_WORDS=('输入消息','输入你的问题','输入你想','输入你的','输入内容','给豆包发消息','问问豆包','询问任何问题','发送消息','message chatgpt','ask anything','type a message','message doubao','chat input','prompt-textarea','给豆包发送消息','给豆包发','输入问题','输入提示词','输入消息或','发消息给豆包','有什么可以帮','chat composer','message input','message composer')
LOGIN_WORDS={'登录','登录/注册','登录或注册','立即登录','请先登录','log in','sign in','log in or sign up','登录 / 注册'}
BLOCK_WORDS=('安全验证','人机验证','请完成验证','verify you are human','checking your browser','访问受限','access denied')
BROWSERS={'Chrome_WidgetWin_1','MozillaWindowClass'}
POLL_SECONDS=4
FAST_DELAYS=(.25,.5,1,2,3)
FAST_PROBE_TIMEOUTS=(5,8,12,20)
FIRST_NAV_DELAY=.25
LOAD_TIMEOUT=BROWSER_TIMEOUT
PRE_NAV_TIMEOUT=5
PRE_NAV_ROUNDS=4
LOAD_ROUNDS=80
MAX_FOCUS_RECOVERIES=3

def poll_delay(attempt):
    return FAST_DELAYS[attempt] if 0<=attempt<len(FAST_DELAYS) else POLL_SECONDS

def probe_budget(attempt):
    return FAST_PROBE_TIMEOUTS[attempt] if 0<=attempt<len(FAST_PROBE_TIMEOUTS) else 35

def platform_for_address(value):
    value=str(value or '').strip()
    if not value or any(c.isspace() for c in value): return None
    try:
        u=urlsplit(value if '://' in value else 'https://'+value)
        if u.scheme!='https' or u.username or u.password or u.port not in (None,443): return None
        for p,hosts in HOSTS.items():
            if u.hostname in hosts: return p
    except ValueError: pass
    return None

def address_name(name):
    return any(x in str(name or '').casefold() for x in ADDRESS_WORDS)

def summarize_controls(nodes):
    addresses=[platform_for_address(n.get('value')) for n in nodes if n.get('kind')=='Edit' and n.get('browser_chrome',True) and address_name(n.get('name'))]
    platforms=set(x for x in addresses if x)
    if len(platforms)!=1 or any(x is None for x in addresses): return None
    platform=next(iter(platforms))
    login=False; blocked=False; document=False; candidates=[]; counts={}
    for n in nodes:
        if not n.get('visible',True) or not n.get('in_document',True): continue
        kind=n.get('kind'); name=str(n.get('name','')).strip().casefold(); aid=str(n.get('id','')).casefold()
        role=str(n.get('role','')).strip().casefold()
        counts[kind]=counts.get(kind,0)+1
        if kind=='Document': document=True
        semantic=any(x in name or x in aid for x in COMPOSER_WORDS)
        # A generic editable control is only a candidate, not a verified composer.
        # Never classify browser chrome, disabled/readonly controls or password fields.
        editable_kind=(kind=='Edit' or role in ('textbox','searchbox') or (kind in ('Group','Pane','Custom','Document') and n.get('focusable') and (n.get('value_pattern') or n.get('text_pattern'))))
        if (editable_kind and not address_name(name) and not n.get('password') and n.get('enabled',True)
                and n.get('read_only') is not True and role!='searchbox'):
            candidates.append({'kind':kind,'role':role if role in ('textbox','searchbox') else '', 'semantic_match':semantic,'has_name':bool(name),'has_id':bool(aid),'focusable':n.get('focusable'),'value_pattern':n.get('value_pattern'),'text_pattern':n.get('text_pattern'),'read_only':n.get('read_only')})
        if kind in ('Button','Hyperlink','Text') and name in LOGIN_WORDS: login=True
        if kind in ('Text','Document','Window') and any(x in name for x in BLOCK_WORDS): blocked=True
    semantic_count=sum(c['semantic_match'] for c in candidates)
    composer=bool(document and semantic_count==1)
    state='verification_required' if blocked else 'login_indicator_present' if login else 'composer_detected_login_unverified' if composer else 'composer_candidates_unverified' if candidates else 'page_controls_unverified'
    return {'platform':platform,'address_verified':True,'document_detected':document,'composer_detected':composer,'login_indicator_present':login,'verification_indicator_present':blocked,'state':state,'login_verified':False,
            'control_diagnostics':{'visible_types':counts,'candidate_count':len(candidates),'semantic_match_count':semantic_count,'candidates':candidates[:40],'candidates_truncated':len(candidates)>40}}


def property_value(info, property_id):
    try: return info.element.GetCurrentPropertyValue(property_id)
    except Exception: return None


def bool_property(info, property_id):
    value=property_value(info,property_id)
    return value if type(value) is bool else (bool(value) if type(value) is int and value in (0,1) else None)


def inspect_windows(target=None):
    from pywinauto import Desktop
    import win32gui, win32process, psutil
    results=[]; errors=[]; diagnostics=[]
    # Read field values ONLY from verified browser address bars. No conversation
    # content, arbitrary labels or account information are written to the report.
    # For an explicitly selected SunBrowser, query its HWND directly rather
    # than relying on the desktop UIA enumeration to expose that window.
    if target is not None:
        h,pid=target
        try:
            if not win32gui.IsWindow(h) or win32process.GetWindowThreadProcessId(h)[1]!=pid:
                return {'pages':[],'scan_errors':['target_identity_changed'],'window_diagnostics':[]}
            native={'hwnd':h,'pid':pid,'foreground':win32gui.GetForegroundWindow()==h,'address_verified':False}
            diagnostics.append(native)
            if is_hung(h):
                return {'pages':[],'scan_errors':['browser_not_responding'],'window_diagnostics':diagnostics}
            windows=[Desktop(backend='uia').window(handle=h).wrapper_object()]
        except Exception as e:
            return {'pages':[],'scan_errors':['target_uia_'+type(e).__name__],'window_diagnostics':diagnostics}
    else:
        windows=Desktop(backend='uia').windows()
    for w in windows:
        diagnostic={'hwnd':int(w.handle),'edit_count':0,'named_address_count':0,'chrome_address_count':0,'recognized_address_count':0}
        try:
            if win32gui.GetClassName(w.handle) not in BROWSERS or not w.is_visible(): continue
            if target is not None: diagnostics.clear()
            diagnostics.append(diagnostic)
            diagnostic['pid']=int(win32process.GetWindowThreadProcessId(w.handle)[1])
            diagnostic['foreground_hwnd']=win32gui.GetForegroundWindow()
            diagnostic['foreground']=diagnostic['foreground_hwnd']==w.handle
            nodes=[]; skipped=0
            for c in w.descendants(control_type='Edit'):
                diagnostic['edit_count']+=1
                try:
                    info=c.element_info; name=info.name or ''
                    if not address_name(name) or not c.is_visible(): continue
                    diagnostic['named_address_count']+=1
                    anc=c.parent(); browser_chrome=False
                    for _ in range(30):
                        if anc is None or anc.element_info.control_type=='Document': break
                        if anc.element_info.handle==w.handle: browser_chrome=True; break
                        anc=anc.parent()
                    if not browser_chrome: continue
                    diagnostic['chrome_address_count']+=1
                    try: value=c.get_value()
                    except Exception: value=None
                    diagnostic['recognized_address_count']+=int(platform_for_address(value) is not None)
                    nodes.append({'kind':'Edit','name':name,'value':value,'browser_chrome':True,'in_document':False})
                except Exception: skipped+=1
            diagnostic['skipped_controls']=skipped
            diagnostic['address_verified']=bool(summarize_controls(nodes))
            if not diagnostic['address_verified']: continue
            # Inspect only the web document of an address-verified browser window.
            docs=w.descendants(control_type='Document'); roots=[]
            for d in docs:
                try:
                    if not d.is_visible(): continue
                    anc=d.parent(); nested=False
                    for _ in range(60):
                        if anc is None or anc.element_info.handle==w.handle: break
                        if anc.element_info.control_type=='Document': nested=True; break
                        anc=anc.parent()
                    if not nested: roots.append(d)
                except Exception: skipped+=1
            for doc in roots:
                for c in [doc]+doc.descendants():
                    try:
                        info=c.element_info; kind=info.control_type
                        if not c.is_visible(): continue
                        n={'kind':kind,'visible':True,'enabled':c.is_enabled(),'in_document':True,'browser_chrome':False}
                        if kind in ('Edit','Document','Button','Hyperlink','Text','Window','Group','Pane','Custom'):
                            n.update(name=info.name or '',id=info.automation_id or '')
                        if kind in ('Edit','Document','Group','Pane','Custom'):
                            n.update(role=property_value(info,30101),focusable=bool_property(info,30009),password=bool_property(info,30019),value_pattern=bool_property(info,30043),text_pattern=bool_property(info,30040),read_only=bool_property(info,30046))
                        nodes.append(n)
                    except Exception: skipped+=1
            summary=summarize_controls(nodes)
            if summary:
                summary['control_diagnostics'].update(document_roots=len(roots),skipped_controls=skipped)
                summary['hwnd']=int(w.handle)
                summary['pid']=int(win32process.GetWindowThreadProcessId(w.handle)[1])
                try:
                    proc=psutil.Process(summary['pid']); exe=proc.exe()
                    summary['browser']=next((k for k,v in EXES.items() if Path(exe).name.casefold()==v),None)
                    summary['browser_exe']=exe
                    if Path(exe).name.casefold()=='sunbrowser.exe': summary['browser']='adspower'
                except Exception:
                    summary['browser']=None; summary['browser_exe']=None
                summary['foreground']=win32gui.GetForegroundWindow()==w.handle
                if summary['foreground'] and not summary['composer_detected'] and not summary['verification_indicator_present']:
                    try:
                        summary['raw_diagnostics']=raw_scan(roots,summarize_controls,[n for n in nodes if n.get('browser_chrome')])
                    except Exception as e:
                        summary['raw_diagnostics']={'state':'unavailable','error_type':type(e).__name__}
                results.append(summary)
        except Exception as e: errors.append(type(e).__name__)
    return {'pages':results,'scan_errors':errors,'window_diagnostics':diagnostics}

def validate_job(root):
    root=Path(root); report=read(root/'data'/'task04a_result.json'); settings=load_ai_settings(root)
    if report.get('status')!='ready_for_ai' or report.get('remote_submitted') is not False: raise ValueError('04A 任务未准备完成或已提交')
    if report.get('browser_settings')!=settings or report.get('platform')!=settings['primary']: raise ValueError('平台设置已变化，请在工作台点击“继续已归档商品”')
    pid=report.get('product_id'); n=report.get('count'); files=report.get('files')
    if not isinstance(pid,str) or not re.fullmatch(r'\d{9}',pid) or type(n) is not int or not 0<n<=200 or not isinstance(files,list) or len(files)!=n: raise ValueError('04A 商品编号或图片数量异常')
    cfg=read(root/'data'/'config.json'); base=Path(cfg['output']).resolve(); job=Path(report['job_folder']).resolve()
    if job.parent!=base/pid/'image_jobs' or Path(report['input_folder']).resolve()!=job/'input' or Path(report['prompt_file']).resolve()!=job/'prompt.txt': raise ValueError('任务目录与商品不符')
    metadata=read(job/'job.json')
    if metadata.get('remote_submitted') is not False or metadata.get('status')!='ready_for_ai' or any(metadata.get(k)!=report.get(k) for k in ('product_id','count','platform','files','source_folder')): raise ValueError('任务记录不一致')
    if digest(job/'prompt.txt')!=metadata.get('prompt_sha256'): raise ValueError('提示词校验失败')
    verify_files(job/'input',read(job/'input'/'manifest.json'),files,pid,n)
    return report,settings

def probe(timeout=35,target=None):
    try:
        args=[sys.executable,'-X','utf8',str(Path(__file__).resolve()),'--probe']
        if target is not None: args.extend(['--target',str(target['hwnd']),str(target['pid'])])
        p=subprocess.run(args,capture_output=True,text=True,encoding='utf-8',timeout=timeout,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if p.returncode: return {'pages':[],'scan_errors':['uia_probe_failed']}
        return json.loads(p.stdout)
    except subprocess.TimeoutExpired: return {'pages':[],'scan_errors':['uia_probe_timeout']}
    except (OSError,ValueError): return {'pages':[],'scan_errors':['uia_probe_unavailable']}

def check(root=ROOT, progress=None):
    def emit(phase, snapshot=None):
        if progress is not None: progress(phase, snapshot or {})
    emit("validate_job")
    report,settings=validate_job(root); primary=settings['primary']; out={'stage':'04B.8.6','status':'checking','product_id':report['product_id'],'count':report['count'],'platform':primary,'browser_settings':settings,'remote_submitted':False,'checked_at':datetime.now(timezone.utc).isoformat(),'login_verified':False,'foreground_verified':False}
    emit('resolve_browser',out)
    browser_cfg=load_browser(root); out['browser_selection']=browser_cfg
    try: resolved=resolve_browser(browser_cfg)
    except (OSError,ValueError) as e:
        out.update(status='browser_not_found',error=str(e)); return out
    out['selected_browser_exe']=str(resolved) if resolved else None
    ads_target=None
    from fixed_dialogs import role_id
    if browser_cfg['browser']=='adspower' or (browser_cfg['browser']=='edge' and role_id(root,'image')):
        from task04_ads import select_running_window, running_windows, open_in_running_window
        emit('select_browser',out)
        try:
            from task04_ads import role_selector
            ads_target=role_selector(root,browser_cfg,'image',out.setdefault('window_checks',[]))(browser_cfg)
            out['ads_target']=ads_target
        except Exception as e:
            out.update(status='edge_window_unverified' if browser_cfg['browser']=='edge' else 'adspower_window_unverified',error=str(e))
            try: out['local_chromium_windows']=running_windows()
            except Exception: pass
            return out
    if ads_target is not None:
        emit('activate_browser',out)
        out['initial_activation']={}
        try: activated=bring_browser(ads_target,out['initial_activation'])
        except Exception as e:
            out['initial_activation']['error']=str(e); activated=False
        if not activated:
            out['status']='foreground_activation_failed'; return out
    from fixed_dialogs import role_id,select_image
    fixed=role_id(root,'image')
    if fixed:
        try:
            if primary!='豆包' or ads_target is None:raise ValueError('固定对话请使用豆包和已打开的 Edge 或 SunBrowser')
            emit('select_fixed_image_conversation',out)
            cid=select_image(root,ads_target)
            from auto_draft import AutoAdapter
            a=AutoAdapter(Path(root),expected=ads_target);a.fixed_chat_id=cid;a.require_fixed_idle()
            out.update(status='visual_ready_unverified',foreground_verified=True,visual_ready=True,composer_detected=True,readiness_status='fixed_image_conversation_idle',fixed_chat_id=cid,action_authorized=False)
        except Exception as e:out.update(status='fixed_image_dialog_unverified',error=str(e)[:400])
        if 'a' in locals() and isinstance(getattr(a,'fixed_idle_diagnostics',None),list):
            out['fixed_idle_diagnostics']=a.fixed_idle_diagnostics
            out['editor_check']=getattr(a,'last_preflight_diagnostic',None)
        return out
    def open_page(url):
        if ads_target is not None: return open_in_running_window(url,browser_cfg,expected=ads_target)
        return request_url(url,browser_cfg)
    scans=[]; out['scans']=scans; out['scan_timings']=[]; started=time.monotonic()
    def scan(timeout=None):
        kwargs={'target':ads_target} if ads_target is not None else {}
        if timeout is not None: kwargs['timeout']=max(.1,min(35,timeout))
        emit('uia_scan_pending',out)
        before=time.monotonic(); raw=probe(**kwargs); scans.append(raw)
        out['scan_timings'].append({'elapsed_seconds':round(time.monotonic()-started,2),'duration_seconds':round(time.monotonic()-before,2),'errors':raw.get('scan_errors',[])})
        emit('uia_scan_complete',out)
        return {'pages':[p for p in raw['pages'] if page_matches(p,browser_cfg,resolved) and (ads_target is None or (p.get('hwnd'),p.get('pid'))==(ads_target['hwnd'],ads_target['pid']))],'scan_errors':raw['scan_errors'],'window_diagnostics':raw.get('window_diagnostics',[]),'observed_pages':raw['pages']}
    out['load_policy']={'fast_poll_seconds':list(FAST_DELAYS),'fast_probe_timeouts':list(FAST_PROBE_TIMEOUTS),'initial_post_navigation_seconds':FIRST_NAV_DELAY,'poll_seconds':POLL_SECONDS,'pre_navigation_seconds':PRE_NAV_TIMEOUT,'loading_stage_seconds':LOAD_TIMEOUT,'maximum_loading_checks':LOAD_ROUNDS,'maximum_focus_recoveries':MAX_FOCUS_RECOVERIES}
    def native_state(result, target):
        if 'target_identity_changed' in result['scan_errors']: return 'identity_changed'
        entries=[d for d in result.get('window_diagnostics',[])+result.get('observed_pages',[]) if d.get('hwnd')==target['hwnd']]
        if any(d.get('pid',target['pid'])!=target['pid'] for d in entries): return 'identity_changed'
        values=[d.get('foreground') for d in entries if type(d.get('foreground')) is bool]
        if values: return 'foreground' if all(values) else 'focus_lost'
        if result.get('observed_pages'): return 'other_window'
        return 'unknown'
    out['focus_recoveries']=[]
    def recover_focus(phase, result):
        # Only recover the previously selected, unique SunBrowser window.
        # No navigation, keystrokes or page actions during focus recovery.
        if ads_target is None or native_state(result,ads_target)!='focus_lost': return False
        if len(out['focus_recoveries'])>=MAX_FOCUS_RECOVERIES: return False
        record={'phase':phase,'attempt':len(out['focus_recoveries'])+1,'status':'checking'}
        out['focus_recoveries'].append(record)
        emit('focus_recovery',out)
        try:
            if select_running_window(browser_cfg)!=ads_target:
                record['status']='identity_changed'; return False
            record['activation']={}
            if not bring_browser(ads_target,record['activation']):
                record['status']='activation_failed'; return False
            record['status']='reactivated'; return True
        except Exception as e:
            record.update(status='recovery_failed',error_type=type(e).__name__); return False
    def wait_step(deadline, attempt):
        remaining=deadline-time.monotonic()
        if remaining<=0: return None
        out['next_poll_delay_seconds']=min(poll_delay(attempt),remaining)
        emit('wait_for_page',out)
        time.sleep(out['next_poll_delay_seconds'])
        remaining=deadline-time.monotonic()
        return scan(timeout=min(probe_budget(attempt),remaining)) if remaining>0 else None
    pre_deadline=time.monotonic()+PRE_NAV_TIMEOUT
    result=scan(timeout=min(probe_budget(0),PRE_NAV_TIMEOUT)) if ads_target is not None else scan()
    out['address_wait_checks']=[]
    def wait_address(result, phase, rounds, deadline, recover_only=False):
        # Temporary UIA loss is not a failed foreground check.
        # Deadline includes the first scan; fast polling does not shorten the slow-load budget.
        for i in range(rounds):
            state=native_state(result,ads_target)
            if state in ('identity_changed','other_window'): break
            if state=='focus_lost':
                if time.monotonic()>=deadline or not recover_focus(phase,result): break
                # Never trust a snapshot captured before reactivation.
            elif choose_page(result['pages'],primary): break
            elif recover_only and state=='foreground' and not result['scan_errors'] and any(d.get('chrome_address_count',0)>0 for d in result['window_diagnostics']):break
            fresh=wait_step(deadline,i)
            if fresh is None: break
            result=fresh
            out['address_wait_checks'].append({'phase':phase,'attempt':i+1,'page_found':bool(choose_page(result['pages'],primary)),'native_window_state':native_state(result,ads_target),'scan_errors':result['scan_errors']})
        return result
    def wait_regular_address(result,deadline):
        for i in range(LOAD_ROUNDS):
            if choose_page(result['pages'],primary):break
            fresh=wait_step(deadline,i)
            if fresh is None:break
            result=fresh
        return result
    if ads_target is not None and (not choose_page(result['pages'],primary) or native_state(result,ads_target)=='focus_lost'):
        result=wait_address(result,'before_navigation',PRE_NAV_ROUNDS,pre_deadline)
    if ads_target is not None and native_state(result,ads_target) in ('identity_changed','focus_lost','other_window'):
        out['status']='adspower_window_unverified'; return out
    # Do not create a tab during an explicitly stalled or timed-out browser probe.
    if ads_target is not None and any(e in ('browser_not_responding','uia_probe_timeout') for e in result['scan_errors']):
        emit('browser_stall_wait_before_navigation',out)
        result=wait_address(result,'stalled_before_navigation',LOAD_ROUNDS,time.monotonic()+LOAD_TIMEOUT,recover_only=True)
        if native_state(result,ads_target)!='foreground' or result['scan_errors'] or (not choose_page(result['pages'],primary) and not any(d.get('chrome_address_count',0)>0 for d in result['window_diagnostics'])):
            out['status']='browser_stall_unverified';return out
    # Reuse a verified selected tab. Open missing configured platforms only.
    missing=[p for p in MODES[settings['mode']] if not choose_page(result['pages'],p)]
    if missing:
        out['browser_requests']=[]
        for p in [x for x in missing if x!=primary]+([primary] if primary in missing else []):
            item={'platform':p,'url':URLS[p],'requested':False}
            emit('navigate',out)
            try: item['requested']=open_page(URLS[p])
            except Exception as e: item['error']=str(e)
            out['browser_requests'].append(item)
        emit('wait_after_navigation',out)
        nav_deadline=time.monotonic()+LOAD_TIMEOUT
        time.sleep(FIRST_NAV_DELAY)
        result=scan(timeout=probe_budget(0))
        if ads_target is not None: result=wait_address(result,'after_navigation',LOAD_ROUNDS,nav_deadline)
        else:result=wait_regular_address(result,nav_deadline)
    if ads_target is not None and native_state(result,ads_target) in ('identity_changed','focus_lost','other_window'):
        out['status']='adspower_window_unverified'; return out
    target=choose_page(result['pages'],primary)
    if target is None:
        # A primary tab might be hidden by opening another requested platform.
        if missing and primary not in missing:
            out['primary_reopen_requested']=open_page(URLS[primary])
            nav_deadline=time.monotonic()+LOAD_TIMEOUT
            time.sleep(FIRST_NAV_DELAY)
            result=scan(timeout=probe_budget(0))
            if ads_target is not None: result=wait_address(result,'after_primary_navigation',LOAD_ROUNDS,nav_deadline)
            else:result=wait_regular_address(result,nav_deadline)
            target=choose_page(result['pages'],primary)
    out['primary_pages']=[p for p in result['pages'] if p['platform']==primary]
    if ads_target is not None and native_state(result,ads_target) in ('identity_changed','focus_lost','other_window'):
        out['status']='adspower_window_unverified'; return out
    if target is None:
        out['status']='page_not_verified'; return out
    out['activation']={}
    try: activated=bring_browser(target,out['activation'])
    except Exception as e:
        out['activation']['error']=str(e); activated=False
    if not activated:
        out['status']='foreground_activation_failed'; return out
    # Wait for the selected page, without reopening or changing tabs. A verified
    # address is not proof that the application has finished rendering.
    out['readiness_checks']=[]
    previous_visual=None
    visual_streak=0
    attempts=LOAD_ROUNDS
    deadline=time.monotonic()+LOAD_TIMEOUT
    for i in range(attempts):
        result=wait_step(deadline,0 if visual_streak==1 else i)
        if result is None: break
        out['primary_pages']=[p for p in result['pages'] if p['platform']==primary]
        matches=[p for p in out['primary_pages'] if p.get('hwnd')==target['hwnd'] and p.get('pid')==target['pid'] and p.get('address_verified') and p.get('foreground')]
        out['foreground_verified']=len(matches)==1
        out['status']='foreground_verified' if out['foreground_verified'] else 'foreground_recheck_failed'
        for key in ('page_state','composer_detected','control_diagnostics','raw_diagnostics','page_screenshot','visual_diagnostics'):
            out.pop(key,None)
        state=native_state(result,target)
        out['native_foreground_verified']=state=='foreground'
        if state in ('identity_changed','focus_lost','other_window'):
            out['foreground_verified']=False
            out['status']='foreground_recheck_failed'
        entry={'attempt':i+1,'foreground_verified':out['foreground_verified'],'native_window_state':state,'scan_errors':result['scan_errors']}
        out['readiness_checks'].append(entry)
        if not out['foreground_verified']:
            previous_visual=None; visual_streak=0
            if ads_target is not None and state=='focus_lost' and time.monotonic()<deadline and i+1<attempts:
                # An explicit different AI page is not a transient focus loss.
                if not any(p.get('platform')!=primary for p in result.get('observed_pages',[])) and recover_focus('readiness',result):
                    out['status']='page_loading_unverified'
                    out['readiness_status']='focus_recovery_pending'
                    entry['retry_reason']='same_window_reactivated'; continue
            if state in ('foreground','unknown') and not out['primary_pages'] and not result.get('observed_pages'):
                out['status']='page_loading_unverified'
                out['readiness_status']='address_temporarily_unavailable'
                entry['retry_reason']='address_or_uia_temporarily_unavailable'
                continue
            out['readiness_status']='target_unverified'; break
        page=matches[0]
        out['page_state']=page['state']
        out['composer_detected']=page['composer_detected']
        out['control_diagnostics']=page.get('control_diagnostics',{})
        out['raw_diagnostics']=page.get('raw_diagnostics',{})
        entry.update(document_detected=page.get('document_detected',False),composer_detected=out['composer_detected'])
        if page.get('verification_indicator_present') or page.get('login_indicator_present'):
            out['readiness_status']='verification_required' if page.get('verification_indicator_present') else 'login_indicator_present'; out['status']=out['readiness_status']; break
        if out['composer_detected']:
            out['readiness_status']='composer_detected_login_unverified'; break
        emit('capture_page',out)
        try: out['page_screenshot']=local_screenshot(page,Path(root)/'data')
        except Exception as e: out['page_screenshot']={'status':'capture_failed','error_type':type(e).__name__}
        shot=out['page_screenshot']
        if primary=='豆包' and shot.get('status')=='saved_local_only':
            emit('visual_check',out)
            try:
                args=(Path(root)/'data'/shot['filename'],out['raw_diagnostics'].get('candidate_geometry',[]),shot['screen_origin'])
                if ads_target is not None:
                    out['visual_diagnostics']=visual_check(*args,templates=ROOT/'sunbrowser_templates')
                    out['visual_diagnostics']['template_profile']='sunbrowser'
                    if out['visual_diagnostics']['status']=='visual_unverified':
                        out['visual_diagnostics']=visual_check(*args)
                        out['visual_diagnostics']['template_profile']='standard_fallback'
                else:
                    out['visual_diagnostics']=visual_check(*args)
            except Exception as e: out['visual_diagnostics']={'status':'visual_check_failed','error_type':type(e).__name__}
        visual=out.get('visual_diagnostics',{}).get('status','not_checked')
        entry['visual_status']=visual
        if visual=='visual_and_uia_candidate_aligned':
            out['readiness_status']='visual_and_uia_aligned_login_unverified'; break
        # Two consecutive fresh visual matches with stable geometry are enough
        # for a read-only readiness result, never for login or interaction.
        if visual=='visual_composer_detected':
            v=out['visual_diagnostics']; coords=v.get('placeholder_rect',[])+v.get('toolbar_rect',[])
            if len(coords)==8 and all(isinstance(x,(int,float)) for x in coords):
                visual_streak=visual_streak+1 if previous_visual is not None and all(abs(a-b)<=12 for a,b in zip(coords,previous_visual)) else 1
                previous_visual=coords
            else:
                previous_visual=None; visual_streak=0
            entry['visual_streak']=visual_streak
            if visual_streak>=2:
                out.update(status='visual_ready_unverified',readiness_status='visual_ready_controls_unverified',visual_ready=True,action_authorized=False)
                break
        else:
            previous_visual=None; visual_streak=0
        out['readiness_status']='visual_only_unverified' if visual=='visual_composer_detected' else 'page_controls_unverified'
        emit('readiness_checked',out)
    out['readiness_attempts']=len(out['readiness_checks'])
    out['readiness_retry_exhausted']=(out.get('readiness_status') in ('visual_only_unverified','page_controls_unverified','address_temporarily_unavailable','focus_recovery_pending') and (out['readiness_attempts']==attempts or time.monotonic()>=deadline))
    if out['readiness_retry_exhausted']:
        out['status']='page_load_timeout'
    if not out['readiness_checks']:
        out['status']='page_load_timeout'; out['readiness_status']='no_fresh_check'; out['readiness_retry_exhausted']=True

    return out

def main():
    if '--probe' in sys.argv:
        try:
            target=None
            if '--target' in sys.argv:
                i=sys.argv.index('--target'); target=(int(sys.argv[i+1]),int(sys.argv[i+2]))
            print(json.dumps(inspect_windows(target),ensure_ascii=True)); return 0
        except Exception: return 1
    out={'stage':'04B.8.6','status':'stopped','remote_submitted':False}
    try:
        (ROOT/'data'/'task04b_page.png').unlink(missing_ok=True)
        out=check(); print('04B:',out['status']); print('平台:',out['platform']); print('登录状态未验证；未上传图片或提交任务。'); return 0 if out['status']=='foreground_verified' else 2
    except Exception as e: out['error']=str(e); print('04B 停止:',e); return 1
    finally: write(ROOT/'data'/'task04b_result.json',out)
if __name__=='__main__': sys.exit(main())
