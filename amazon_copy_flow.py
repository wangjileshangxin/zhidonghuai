"""One current product: Amazon source → distinct AI text task → ERP fields → submit.
No image module state, no marketplace publish, no retry after uncertain actions.
"""
import sys,time,uuid
from pathlib import Path
from core import read_config,write_json
from prompt_editor import read_rules
from amazon_content import canonical,fetch_public
from copy_contract_v39 import prompt_for,extract_reply,field_values,legacy_field_values,validated
ROOT=Path(__file__).resolve().parent
REPORT='amazon_copy_result.json'
TEST_REPORT='amazon_copy_test_result.json'
TEST_HISTORY='copy_test_history'
SOURCE_REPORT='amazon_source_result.json'
SOURCE_HISTORY='amazon_source_history'

def require(ok,msg):
    if not ok:raise RuntimeError(msg)

def commit(erp,pid,url,result,r,update,*,preserve_legacy_titles=False,require_empty=False):
    require(not r.get('submit_intent') and not r.get('submit_clicked'),'已有提交记录，不能重复提交')
    erp.activate();require(erp.product_id==pid and canonical(erp.source())==url,'返回时商品或采集网址已变化')
    # Publish progress from the concrete adapter while preserving the
    # no-write-before-complete-preflight invariant.
    if hasattr(erp,'field_progress'):
        erp.field_progress=lambda aid,state,diag:update(current_erp_field=aid,erp_field_state=state,erp_field_diagnostics=diag)
    update(phase='inspect_erp_fields')
    before=erp.inspect_all();values=field_values(result)
    if preserve_legacy_titles:
        old=legacy_field_values(result);values['txtTitle']=old['txtTitle'];values['txtBrief']=old['txtBrief']
    else:
        require(len(values['txtTitle'])<len(values['txtBrief']),'产品标题必须短于短标题；保留已生成文案，不重复发送。')
    from copy_native_v39 import plain,FieldPasteUnchanged
    require(set(before)==set(values),'没有核实所有五个英语文字框')
    expected={k:plain(v) for k,v in values.items()}
    if require_empty and not r.get('write_started'):
        # The batch preflight may be minutes old by the time AI answers.
        require(all(isinstance(v,str) and not plain(v) for v in before.values()),
                '等待文案期间智赢已有新内容，已保留，未填写或提交。')
    if r.get('empty_refill_used') is True and not r.get('write_started'):
        require(all(before[k]=='' for k in values),'准备重新填写时文案框不再全为空；未覆盖。')
    if r.get('write_started'):
        original=r.get('before_fields');previous=r.get('expected_fields')
        # Migrate a safe pre-submit V0.53C four-field snapshot without
        # changing its original values or silently overwriting existing keywords.
        legacy=legacy_field_values(result)
        if isinstance(original,dict) and isinstance(previous,dict) and set(original)==set(previous)==set(legacy):
            require({k:plain(v) for k,v in previous.items()}=={k:plain(v) for k,v in legacy.items()},'旧四框目标与本次文案不一致')
            require(before['txtKeys'] in ('',expected['txtKeys']),'旧任务关键词已有其他内容，停止，避免覆盖')
            original={**original,'txtKeys':before['txtKeys']}
            previous={**previous,'txtKeys':values['txtKeys']}
            update(legacy_four_field_snapshot_migrated=True)
        require(isinstance(original,dict) and set(original)==set(values) and isinstance(previous,dict) and set(previous)==set(values),'上次未保存完整回填快照，不能继续写入')
        previous={k:plain(v) for k,v in previous.items()}
        if previous!=expected:
            old_values=legacy_field_values(result)
            old_expected={**old_values,'txtKeys':values['txtKeys']}
            old_expected={k:plain(v) for k,v in old_expected.items()}
            require(not preserve_legacy_titles and previous==old_expected,'上次目标文案与当前规则不匹配，不能自动覆盖')
            require(all(before[k] in (plain(original[k]),previous[k],expected[k]) for k in values),
                    '上次回填后有文字框被改成其他内容；请人工核对，不覆盖')
            original=dict(before)
            update(title_mapping_migrated=True,previous_expected_fields=previous)
        require(all(before[k] in (plain(original[k]),expected[k]) for k in values),'上次回填后有文字框被改成其他内容；请人工核对，不覆盖')
    else:original=before
    done=[k for k in values if before[k]==expected[k]]
    failed={}
    update(keywords=values['txtKeys'],keyword_method='ai_keywords_v2' if 'keywords' in result else 'legacy_title_terms_v1',phase='write_erp',before_fields=original,expected_fields=values,write_started=True,written_fields=done,writing_field=None,failed_fields=failed)
    for aid,val in values.items():
        if aid in done:continue
        update(writing_field=aid)
        try:erp.apply_one(aid,val,before[aid])
        except FieldPasteUnchanged as e:
            # Only strictly proven unchanged content may be left pending while
            # independent subsequent fields are filled. Any other uncertainty
            # (focus, new text, clipboard conflict) propagates immediately.
            failed[aid]=str(e)
            update(failed_fields=dict(failed),writing_field=None)
            continue
        update(written_fields=r['written_fields']+[aid],writing_field=None)
    # One final full read after checking the source, immediately before Submit.
    require(canonical(erp.source())==url,'商品采集网址变化，未提交')
    require(erp.product_id==pid,'当前商品变化，未提交')
    current=erp.inspect_all()
    verified=[k for k in values if current.get(k)==expected[k]]
    update(written_fields=verified,failed_fields={k:v for k,v in failed.items() if k not in verified})
    require(current==expected,'未核实全部五框：'+', '.join(k for k in values if k not in verified)+'；未确认提交，保留已核验内容')
    button=erp.submit_button()
    update(phase='submit_erp',fields_verified=True,submit_intent=True,submit_button=button,backend_receipt_verified=False)
    erp.submit(button)
    update(phase='await_save_confirmation',status='submit_dispatched_unverified',submit_clicked=True,
           save_diagnostics=dict(getattr(erp,'save_diagnostics',{}) or {}))
    # Clicking once is not proof of backend persistence. Only report
    # observed UI evidence if the native adapter supplies a new receipt.
    if hasattr(erp,'submit_progress'):
        erp.submit_progress=lambda diag:update(save_diagnostics=diag)
    if hasattr(erp,'observe_saved') and erp.observe_saved(current):
        update(phase='complete',status='submission_ui_completed',ui_completion_observed=True,save_diagnostics=getattr(erp,'save_diagnostics',{}))
    else:
        diag=getattr(erp,'save_diagnostics',{})
        reason={'save_error':'智赢提示保存失败，请检查商品和报错内容。',
                'identity_changed':'提交后商品或详情窗口发生变化。',
                'readback_mismatch':'提交后五项与填写内容不一致，请核对，已停止自动操作。',
                'timeout_unverified':'未取得新的保存提示，请重新打开同一商品核对五项后继续。'}.get(
                    diag.get('state'),'未取得明确的保存完成界面证据。')
        update(error='已点击确认提交一次，'+reason+'请勿重复提交。',save_diagnostics=diag)

def run(root=ROOT,run_id=None,*,erp_factory=None,browser_factory=None,public_fetch=fetch_public,clock=time.monotonic,sleep=time.sleep,timeout=480,test_only=False,source_only=False,bridge_fetch=None,recover_only=False,reply_text=None,recovery_reader=None,supplement_only=False,expected_product_id=None):
    # Native production uses the read-only DOM extension; injected adapters
    # can still exercise the original path for existing regression tests.
    if bridge_fetch is None and erp_factory is None and browser_factory is None:
        from amazon_dom_bridge import read_from_extension
        bridge_fetch=read_from_extension
    root=Path(root);run_id=run_id or uuid.uuid4().hex
    path=root/'data'/(SOURCE_REPORT if source_only else TEST_REPORT if test_only else REPORT)
    r={'version':'V0.55C','run_id':run_id,'test_only':bool(test_only),'source_only':bool(source_only),'source_saved':False,'stage':'amazon_source' if source_only else 'amazon_copy_test' if test_only else 'amazon_copy','status':'running','phase':'locate_product','send_intent':False,'submit_intent':False,'write_started':False,'marketplace_publish':False,'image_workflow_changed':False}
    history=root/'data'/(SOURCE_HISTORY if source_only else TEST_HISTORY if test_only else 'copy_history')/run_id/'report.json'
    original_history=None;selected=False;prior=None
    def update(**kwargs):
        r.update(kwargs)
        if original_history is not None:write_json(original_history,r)
        write_json(history,r)
        if test_only or source_only or selected:write_json(path,r)
    try:
        if erp_factory is None or browser_factory is None:
            from copy_native_v39 import ERP,Browser
            erp_factory=erp_factory or ERP;browser_factory=browser_factory or Browser
        erp=erp_factory(root)
        if getattr(erp,'hover_parking',None) is not None:
            erp.hover_progress=lambda diag:update(hover_diagnostics=diag)
            update(hover_diagnostics=erp.hover_parking.snapshot())
        pid=erp.product_id
        require(expected_product_id is None or pid==expected_product_id,'批量任务要求当前商品 '+str(expected_product_id)+'，实际商品 '+str(pid)+'；未发送、未写入。')
        # Bind a failed source read to the verified product before any send or write.
        if not test_only and not source_only:r['product_id']=pid
        url=canonical(erp.source())
        if not test_only and not source_only:
            from copy_task_router import route,saved_result
            action,prior=route(root,pid,url,repair=True)
            selected=True
            update(product_id=pid,amazon_url=url,asin=url.rsplit('/',1)[-1],task_route=action,previous_run_id=prior.get('run_id') if prior else None)
            if reply_text and reply_text.strip() and action!='await_reply':
                update(status='resume_stopped',error='当前商品没有对应的待读取回复任务；未使用手动回复、未执行写入。')
                return r
            # An old (four-field) submit cannot be automatically repeated.
            # A separate, explicitly confirmed supplement is only allowed on
            # the reopened same product, with exact matching four old fields
            # and a provably empty keywords field.
            legacy_result=saved_result(prior) if prior else None
            from copy_native_v39 import plain
            legacy_expected=legacy_field_values(legacy_result) if legacy_result else None
            supplement_eligible=bool(action in ('completed','submit_uncertain') and legacy_expected
                and prior.get('submit_clicked') is True and prior.get('fields_verified') is True
                and prior.get('expected_fields')==legacy_expected
                and not prior.get('keyword_supplement_started'))
            if supplement_only:
                require(supplement_eligible,'当前商品没有可安全补关键词的旧四框提交记录；未填写、未提交。')
                erp.activate()
                require(erp.product_id==pid and canonical(erp.source())==url,'旧商品或链接不匹配')
                before=erp.inspect_all()
                expected=field_values(legacy_result)
                expected['txtTitle']=legacy_expected['txtTitle'];expected['txtBrief']=legacy_expected['txtBrief']
                require(set(before)==set(expected) and all(before[k]==plain(v) for k,v in legacy_expected.items()),
                        '重新打开的商品四项文案与旧报告不完全一致；未写入，请人工检查旧提交是否保存。')
                require(before['txtKeys']=='','关键词不为空；不重复补填，不覆盖。')
                previous_history=root/'data'/'copy_history'/prior['run_id']/'report.json'
                archive=previous_history.parent/'before_keyword_supplement.json'
                require(not archive.exists(),'已有旧任务补关键词记录，禁止重复')
                write_json(archive,prior)
                r=dict(prior)
                original_history=previous_history
                update(version='V0.55C',status='running',phase='resume_return_erp',task_route='supplement_keywords',
                       resume_run_id=run_id,keyword_supplement_started=True,legacy_submit_report=str(archive.relative_to(root)),
                       operator_confirmed_reopened=True,ai_regenerated=False,submit_intent=False,submit_clicked=False,
                       ui_completion_observed=False,fields_verified=False,write_started=True,before_fields=before,
                       expected_fields=expected,written_fields=list(legacy_expected),error='')
                commit(erp,pid,url,legacy_result,r,update,preserve_legacy_titles=True)
                return r
            if action=='submit_uncertain' and prior:
                from copy_saved_recovery import reopen_evidence
                proof=reopen_evidence(root,pid,prior,erp)
                if proof:
                    # Read only: compare this reopened product and all five
                    # fields twice. Never send AI, fill text, or click submit.
                    try:
                        from copy_native_v39 import plain
                        result=saved_result(prior);require(result is not None,'旧文案结果无法核实')
                        expected={k:plain(v) for k,v in (prior.get('expected_fields') or {}).items()}
                        require(expected=={k:plain(v) for k,v in field_values(result).items()},'旧任务五项目标与原文案不一致')
                        erp.activate();require(erp.product_id==pid and canonical(erp.source())==url,'重新打开的商品或链接不一致')
                        a=erp.inspect_all();sleep(.5);b=erp.inspect_all()
                        require(set(a)==set(b)==set(expected) and a==b,'重新打开的五项文案读取不稳定')
                        require(erp.product_id==pid and canonical(erp.source())==url,'核验期间商品或链接发生变化')
                        if a!=expected:
                            require(not proof.get('read_only'),'本次只读复核未通过，禁止重新填充或提交')
                            # Only five confirmed empty fields may be restored.
                            require(all(v=='' for v in a.values()),'重新打开后存在部分或不同文案，不能自动覆盖')
                            require(prior.get('empty_refill_used') is not True,'已执行过一次空白文案恢复，不能再次提交')
                    except Exception as e:
                        update(status='blocked_previous_task',error='旧文案已点击提交，重新打开后只读核验未通过：'+str(e)[:350]+'；未再次填写或提交。',reopen_evidence=proof)
                        return r
                    if a!=expected:
                        # Preserve the old submission evidence, then record a
                        # single new refill attempt before any field changes.
                        from copy_saved_recovery import read as read_recovery
                        previous_history=root/'data'/'copy_history'/prior['run_id']/'report.json'
                        archive=previous_history.parent/'before_empty_refill.json'
                        if archive.exists():
                            archived=read_recovery(archive)
                            require(isinstance(archived,dict) and all(archived.get(k)==prior.get(k) for k in ('run_id','product_id','amazon_url','status','submit_intent','submit_clicked','expected_fields')),
                                    '已有不同的恢复记录，停止以免重复提交')
                        else:write_json(archive,prior)
                        r=dict(prior);original_history=previous_history
                        update(status='running',phase='resume_return_erp',error='',task_route='refill_verified_empty',resume_run_id=run_id,
                               empty_refill_used=True,empty_refill_archive=str(archive.relative_to(root)),empty_refill_initial_readbacks=2,
                               reopen_evidence=proof,ai_regenerated=False,submit_intent=False,submit_clicked=False,
                               ui_completion_observed=False,fields_verified=False,write_started=False)
                        commit(erp,pid,url,result,r,update)
                        return r
                    r=dict(prior)
                    original_history=root/'data'/'copy_history'/r['run_id']/'report.json'
                    diag=dict(r.get('save_diagnostics') or {})
                    diag.update(state='ui_completed',verification_method=proof['method'] if proof.get('read_only') else 'save_loading_then_reopened_same_product_readback',exact_field_readbacks=2,backend_receipt_verified=False)
                    update(status='submission_ui_completed',phase='complete',error='',task_route='recovered_saved_readback',resume_run_id=run_id,
                           ui_completion_observed=True,backend_receipt_verified=False,save_diagnostics=diag,
                           reopen_evidence=proof,reused_saved_copy=True)
                    return r
            if action in ('completed','submit_uncertain','source_changed','ambiguous_history','write_uncertain'):
                messages={'completed':'此商品已有核实保存成功的文案，不重复生成或提交。',
                  'submit_uncertain':'此商品过去已有提交意图或点击记录，不能安全重复提交。请在智赢刷新/重新打开本商品核对保存；其他商品可正常运行。',
                  'source_changed':'当前商品的采集链接和历史未核实任务不同，禁止将旧文案写入新链接。请人工检查链接与旧记录。',
                  'ambiguous_history':'该商品有多个未核实的实际文案任务，无法安全选定一个。',
                  'write_uncertain':'该商品过去已有写入行为，但缺少完整的原文/目标快照。请人工核对当前五框。'}
                update(status='already_saved' if action=='completed' else 'blocked_previous_task',error=messages[action]+
                       (' 旧版仅有四框；请先刷新并确认四项已保存，再点“文案：补旧关键词”。' if supplement_eligible else ''),
                       can_supplement_keywords=supplement_eligible)
                return r
            if action in ('ready_to_fill','partial_write','await_reply'):
                # Continue the exact original task. Its canonical report and this
                # invocation's progress are both updated, never another product.
                result=saved_result(prior)
                if action=='await_reply' and result is None:
                    cid=prior.get('fixed_chat_id');token=prior.get('task_token')
                    if reply_text and reply_text.strip():
                        result=extract_reply(reply_text,pid,token,allow_json=prior.get('reply_format') not in ('plain_v1','plain_v2'))
                    elif not (cid and token and prior.get('platform')=='豆包'):
                        update(status='blocked_previous_task',error='本商品以前可能已发出AI任务，尚未取得完整回复。请复制对应原回复后使用手动恢复；不会重发。',can_import_reply=bool(token))
                        return r
                r=dict(prior)
                original_history=root/'data'/'copy_history'/r['run_id']/'report.json'
                update(version='V0.55C',status='running',phase='resume_return_erp',error='',task_route=action,resume_run_id=run_id,ai_regenerated=False)
                if result is None:
                    from fixed_dialogs import role_id
                    update(can_import_reply=bool(token))
                    require(role_id(root,'copy')==cid,'本任务原固定对话与当前设置不一致，请保留原对话并核对，不重新发送。')
                    from doubao_reply_bridge import read_reply
                    reader=recovery_reader or read_reply
                    diag={}
                    update(phase='wait_ai_reply',can_import_reply=True)
                    try:result=reader(root,'https://doubao.com/chat/'+cid,pid,token,diag,timeout=min(timeout,55),progress=lambda d,e:update(doubao_reply_diagnostics=d,wait_seconds=e,last_reply_check=d.get('state','')))
                    finally:update(doubao_reply_diagnostics=diag)
                    require(role_id(root,'copy')==cid,'原对话配置变化；不回填')
                    update(reply_read_method='verified_fixed_reply_dom_recovery')
                if prior.get('reply_format')=='plain_v2':
                    from copy_contract_v39 import require_v2
                    require_v2(result)
                from copy_contract_v39 import result_text
                from prompt_editor import atomic_text
                result_path=original_history.parent/'generated_copy.txt'
                atomic_text(result_path,result_text(result)+'\n\nKeywords:\n'+field_values(result)['txtKeys'])
                update(phase='resume_return_erp',result=result,keywords=field_values(result)['txtKeys'],keyword_method='ai_keywords_v2' if 'keywords' in result else 'legacy_title_terms_v1',format_validated=True,result_text_file=str(result_path.relative_to(root)),can_import_reply=False)
                commit(erp,pid,url,result,r,update,require_empty=expected_product_id is not None)
                return r
            if recover_only:
                update(status='no_recoverable_task',error='本商品没有已发送或已生成的可恢复任务。'+('上次在发送前停止，' if action=='retry_unsent' else '')+'请点击“文案：一键处理当前商品”。')
                return r
            # A durably never-sent old task is not a lock. The unchanged
            # fixed-chat preflight still demands an idle, empty editor.
        platform=read_config(root/'data'/'config.json')['copy_ai']
        update(product_id=pid,amazon_url=url,asin=url.rsplit('/',1)[-1],platform=platform,phase='fetch_amazon')
        source=None;browser=None;browser_source=False
        # Reuse only the source archived for the same verified unsent task,
        # product and ASIN; never take the global latest report as content.
        if not test_only and not source_only and action=='retry_unsent' and prior and prior.get('source_read_verified') is True and prior.get('source_saved') is True:
            try:
                from amazon_content import check_content
                import json,re
                old_id=prior.get('run_id');require(isinstance(old_id,str) and re.fullmatch(r'[a-f0-9]{32}',old_id),'旧原文任务编号异常')
                old_path=root/'data'/'amazon_sources'/pid/url.rsplit('/',1)[-1]/old_id/'amazon_source.json'
                saved=json.loads(old_path.read_text(encoding='utf-8-sig'))
                content=prior.get('source')
                require(saved.get('product_id')==pid and saved.get('amazon_url')==url and saved.get('run_id')==old_id and saved.get('source')==content,'旧原文归档与当前商品不符')
                require(check_content(content.get('title'),content.get('bullets'),content.get('description'),allow_partial=True,selected_color=content.get('selected_color'),item_model=content.get('item_model'))==content,'旧原文格式不符')
                source=content;method='verified_existing_amazon_source';update(source_reused_from=old_id)
            except (OSError,ValueError,TypeError,KeyError,AttributeError):
                source=None
        if source is not None:
            pass
        elif bridge_fetch is not None:
            diag={};update(phase='load_amazon_dom',browser_source_diagnostics=diag)
            try:
                source=bridge_fetch(root,url,diag,progress=lambda d:update(browser_source_diagnostics=d))
            finally:update(browser_source_diagnostics=diag)
            method='amazon_extension_dom'
        else:
            # Public product HTML first; if unavailable, use the user's ordinary
            # browser view. No login/captcha bypass, private endpoints or cookies.
            try:source=public_fetch(url);method='amazon_public_html'
            except Exception as e:
                update(public_source_error=str(e)[:300],phase='load_amazon_in_browser')
                browser=browser_factory(root,platform)
                try:
                    browser.open_amazon(url)
                    source=browser.read_amazon(url);browser_source=True
                finally:
                    if getattr(browser,'source_diagnostics',None):update(browser_source_diagnostics=browser.source_diagnostics)
                method=getattr(browser,'source_diagnostics',{}).get('extraction_method','amazon_browser_accessibility')
        # Save original immediately, independently of browser cleanup and AI.
        from amazon_content import check_content
        check_content(source.get('title'),source.get('bullets'),source.get('description'),allow_partial=True)
        update(source=source,source_method=method,source_read_verified=True,phase='save_amazon_source')
        from amazon_source_archive import archive_source
        update(**archive_source(root,pid,url,run_id,source,method))
        if browser_source:
            try:browser.close_amazon(url)
            except Exception as e:
                update(source_cleanup_warning=str(e)[:300])
                if not source_only:raise
        if source_only:
            update(phase='source_complete',status='amazon_source_saved',erp_modified=False,submit_clicked=False)
            return r
        update(phase='prepare_copy_prompt')
        rules=read_rules(root,'copy');prompt,token=prompt_for(pid,url,source,rules)
        if platform=='豆包':
            from copy_contract_v39 import source_blocks,dimension_text
            from doubao_draft_bridge import format_source
            original=dimension_text(source_blocks(source))
            before,found,after=prompt.partition(original)
            if found:
                prompt=before+format_source(original)+after
        update(prompt=prompt,task_token=token,reply_format="plain_v2",platform=platform,phase='prepare_ai')
        if browser is None:browser=browser_factory(root,r['platform'])
        recovered=False
        if hasattr(browser,'prepare_copy'):
            try:
                update(copy_tab_action=browser.prepare_copy(),copy_tab_ready=True)
            except Exception as original_error:
                if (platform!='豆包' or not isinstance(getattr(browser,'fixed_chat_id',None),str)
                        or not hasattr(browser,'recover_verified_draft')
                        or not any(x in str(original_error) for x in ('固定文案对话仍在生成','固定豆包对话在30秒内未核实'))):raise
                update(phase='recover_existing_draft',initial_prepare_error=str(original_error)[:300],paste_intent=True)
                try:
                    action_name=browser.recover_verified_draft(prompt,pid,url,source,prior if not test_only and not source_only else None,checkpoint=update)
                    recovered=True;update(copy_tab_action=action_name,copy_tab_ready=True)
                finally:
                    if getattr(browser,'draft_diagnostics',None):update(doubao_draft_diagnostics=browser.draft_diagnostics)
            fixed=getattr(browser,'fixed_chat_id',None)
            if isinstance(fixed,str):update(fixed_chat_id=fixed,copy_idle_evidence=getattr(browser,'copy_idle_evidence','native'))
        # Publish substage transitions while waiting on the exact editor.
        if hasattr(browser,'verify_doubao_draft'):
            browser.draft_progress=lambda stage:update(draft_step=stage,doubao_draft_diagnostics=browser.draft_diagnostics)
        if not recovered:
            update(phase='paste_ai',paste_intent=True)
            try:browser.paste_prompt(prompt)
            finally:
                if getattr(browser,'draft_diagnostics',None):update(doubao_draft_diagnostics=browser.draft_diagnostics)
        update(phase='send_ai',paste_verified=True,send_intent=True)
        try:browser.send()
        finally:
            if getattr(browser,'draft_diagnostics',None):update(doubao_draft_diagnostics=browser.draft_diagnostics)
        update(phase='wait_ai_reply',send_dispatched=True)
        if platform=='豆包' and isinstance(getattr(browser,'fixed_chat_id',None),str) and hasattr(browser,'read_bound_reply'):
            reply_diag={}
            def progress(diag,elapsed):
                update(doubao_reply_diagnostics=diag,wait_seconds=elapsed,last_reply_check=diag.get('state',''))
            try:result=browser.read_bound_reply(pid,token,reply_diag,timeout,progress)
            finally:update(doubao_reply_diagnostics=reply_diag)
            update(reply_read_method='verified_fixed_reply_dom')
        else:
            start=clock();last=None;since=0;attempt=0;result=None
            while clock()-start<timeout:
                try:
                    txt=browser.response_text()
                    copied_reply=False
                    try:candidate=extract_reply(txt,pid,token,allow_json=False)
                    except ValueError:
                        if not hasattr(browser,'copy_current_reply') or attempt%4!=0:raise
                        txt=browser.copy_current_reply(pid,token)
                        candidate=extract_reply(txt,pid,token,allow_json=False)
                        copied_reply=True
                    if browser.idle():
                        if copied_reply:
                            # A newly received, task-bound clipboard reply was
                            # copied from the verified completed response itself.
                            update(reply_read_method='verified_response_copy_button')
                            result=candidate;break
                        if candidate!=last:last=candidate;since=clock()
                        elif clock()-since>=1.5:update(reply_read_method='verified_readonly_uia');result=candidate;break
                    else:last=None
                except Exception as e:
                    last=None
                    if attempt%8==0:update(last_reply_check=str(e)[:250])
                    if type(e).__name__=='BrowserIdentityChanged':raise
                attempt+=1
                if attempt%5==0:update(wait_seconds=round(clock()-start))
                sleep(1.25)
        require(result is not None,'等待本次完整AI回复超时；不重发、不写入智赢')
        from copy_contract_v39 import require_v2
        require_v2(result)
        if hasattr(browser,'record_copy_complete'):
            try:browser.record_copy_complete()
            except Exception as e:update(copy_tab_reuse_warning=str(e)[:300])
        # Store plain text independently of ERP writing (no identifiers/markers).
        from copy_contract_v39 import result_text
        from prompt_editor import atomic_text
        result_path=history.parent/'generated_copy.txt'
        atomic_text(result_path,result_text(result)+'\n\nKeywords:\n'+field_values(result)['txtKeys'])
        update(result=result,keywords=field_values(result)['txtKeys'],keyword_method='ai_keywords_v2' if 'keywords' in result else 'legacy_title_terms_v1',format_validated=True,result_text_file=str(result_path.relative_to(root)))
        if test_only:
            update(phase='test_complete',status='copy_test_passed',result=result,format_validated=True,erp_modified=False,submit_clicked=False)
            return r
        update(phase='return_erp',result=result,format_validated=True)
        commit(erp,pid,url,result,r,update,require_empty=expected_product_id is not None)
        return r
    except Exception as e:
        known_unsent=(r.get('doubao_draft_diagnostics') or {}).get('send_action_started') is False
        status='submit_outcome_unverified' if r.get('submit_intent') else 'erp_write_incomplete' if r.get('write_started') else 'stopped_before_erp_write' if r.get('format_validated') and not test_only and not source_only else 'ai_outcome_unverified' if r.get('send_intent') and not known_unsent else 'stopped_before_send'
        update(status=status,error=str(e)[:600])
        return r

def resume(root=ROOT,run_id=None,reply_text=None,*,erp_factory=None):
    # Compatibility entry point now follows the same current-product router.
    # It never opens the global latest report as an instruction to write.
    return run(root,run_id,erp_factory=erp_factory,recover_only=True,reply_text=reply_text)

def main():
    from workbench_visibility import InstanceLock,AlreadyRunning
    args=sys.argv[1:];expected=None
    if len(args)>=2 and args[-2]=='--expected-product':
        expected=args[-1];args=args[:-2]
        if not __import__('re').fullmatch(r'[0-9]{9}',expected):return 2
    run_id=args[0] if len(args) in (1,2) else ''
    if not run_id or not __import__('re').fullmatch('[a-f0-9]{32}',run_id):return 2
    mode=args[1] if len(args)==2 else ''
    if mode not in ('','resume','recover','test','source','supplement') or (expected is not None and mode):return 2
    history_name=SOURCE_HISTORY if mode=='source' else TEST_HISTORY if mode=='test' else 'copy_history'
    try:
        with InstanceLock(ROOT/'data'/'workbench_copy.lock'):
            if mode in ('resume','recover'):
                req=ROOT/'data'/'copy_history'/run_id/'resume_request.txt'
                result=run(run_id=run_id,recover_only=True,reply_text=req.read_text(encoding='utf-8') if mode=='resume' and req.exists() else None)
            elif mode=='supplement':result=run(run_id=run_id,supplement_only=True)
            elif mode=='test':result=run(run_id=run_id,test_only=True)
            elif mode=='source':result=run(run_id=run_id,source_only=True)
            else:result=run(run_id=run_id,expected_product_id=expected)
            write_json(ROOT/'data'/history_name/run_id/'completion.json',result)
    except AlreadyRunning as e:
        result={'status':'blocked_parallel_task','error':str(e),'run_id':run_id,'test_only':mode=='test','source_only':mode=='source','send_intent':False,'write_started':False,'submit_intent':False}
        # Never overwrite the active task's latest report.
        write_json(ROOT/'data'/history_name/run_id/'completion.json',result)
    return 0 if result.get('status') in ('submission_ui_completed','submit_dispatched_unverified','copy_test_passed','amazon_source_saved','already_saved') else 2

if __name__=='__main__':sys.exit(main())
