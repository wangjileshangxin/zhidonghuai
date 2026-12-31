/* Read-only, exact product DOM or exact Doubao current draft; no send, account or ERP actions. */
importScripts('bridge_config.js');
importScripts('images.js');
const ENDPOINT='http://127.0.0.1:18761';
const ALARM='zhiying-amazon-poll';
const STATE='amazon_dom_active';
let busy=false, nextPoll=0;

function canonical(raw) {
  try {
    const u=new URL(raw);
    if(u.protocol!=='https:' || !AMAZON_HOSTS.includes(u.hostname) || u.username || u.password || u.port) return null;
    const m=u.pathname.match(/\/(?:dp|gp\/product)\/([A-Z0-9]{10})(?:\/|$)/i);
    return m ? 'https://'+u.hostname.replace(/^www\./,'')+'/dp/'+m[1].toUpperCase() : null;
  } catch {return null;}
}

// Executes only in top frame of a verified target product tab.
// No HTML capture, script injection from the backend, or page mutation.
function extractAmazonDOM() {
  const clean=s=>String(s||'').replace(/\s+/g,' ').trim();
  const lines=s=>String(s||'').replace(/\r\n?/g,'\n').split('\n').map(clean).filter(Boolean).join('\n');
  function visible(e) {
    if(!e || !e.isConnected) return false;
    for(let p=e;p && p.nodeType===1;p=p.parentElement) {
      const css=getComputedStyle(p);
      if(p.hidden || p.getAttribute('aria-hidden')==='true' || css.display==='none' || css.visibility==='hidden') return false;
    }
    return e.getClientRects().length>0;
  }
  const titleNodes=[...document.querySelectorAll('#productTitle')];
  const bulletNodes=[...document.querySelectorAll('#feature-bullets')];
  const descNodes=[...document.querySelectorAll('#productDescription')];
  const rawCounts={title:titleNodes.length,bullets:bulletNodes.length,description:descNodes.length};
  // Keep the selected variant separate from the original title.
  // Duplicate responsive or sticky copies must not stop unrelated fields.
  const candidates=titleNodes.filter(visible).map(node=>({node,text:clean(node.innerText)})).filter(x=>x.text);
  const main=candidates.filter(x=>x.node.closest('h1#title, #titleSection, #title_feature_div'));
  const pool=main.length?main:candidates;
  const unique=[...new Set(pool.map(x=>x.text))];
  const title=unique.length===1?unique[0]:'';
  const titleStrategy=unique.length>1?'ambiguous_omitted':!title?'missing':
    main.length?'main_product_heading':pool.length>1?'identical_visible_titles':'unique_visible_title';
  // Do not accept a login/challenge page even when its URL retains an ASIN.
  if([...document.querySelectorAll('#captchacharacters, #authportal-main-section, form[action*="validateCaptcha"]')].some(visible)
     || /robot check|captcha|amazon sign.in/i.test(document.title||'')) {
    return {url:location.href,ready_state:document.readyState,status:'blocked_page',raw_counts:rawCounts};
  }
  function readBullets(area) {
    // Only list rows in the user's highlighted #feature-bullets region.
    let lists=[...area.querySelectorAll(':scope > ul')].filter(visible);
    if(!lists.length) lists=[...area.querySelectorAll('ul')].filter(x=>visible(x)&&!x.parentElement.closest('ul'));
    const result=[];
    for(const list of lists) {
      const rows=[];
      for(const li of list.querySelectorAll(':scope > li')) {
        if(!visible(li)) continue;
        const span=li.querySelector(':scope > span.a-list-item');
        const text=clean((span&&visible(span)?span:li).innerText);
        if(text && !/^(see more|show more|about this item|make sure this fits by entering your model number\.)$/i.test(text)) rows.push(text);
      }
      if(rows.length) result.push(rows);
    }
    return result;
  }
  const bulletChoices=[...new Set(bulletNodes.filter(visible).flatMap(readBullets).map(x=>JSON.stringify(x)))];
  const bullets=bulletChoices.length===1?JSON.parse(bulletChoices[0]):[];
  const descriptions=[...new Set(descNodes.filter(visible).map(n=>lines(n.innerText)).filter(Boolean))];
  const description=descriptions.length===1?descriptions[0]:'';
  const counts={title:Number(Boolean(title)),bullets:Number(bullets.length>0),description:Number(Boolean(description))};
  const fieldStatus={title:titleStrategy,bullets:bulletChoices.length>1?'ambiguous_omitted':bullets.length?'verified':'missing',
    description:descriptions.length>1?'ambiguous_omitted':description?'verified':'missing'};
  const available=counts.title+counts.bullets+counts.description;
  const base={url:location.href,ready_state:document.readyState,counts,raw_counts:rawCounts,
    visible_title_count:candidates.length,main_title_count:main.length,title_strategy:titleStrategy,
    field_status:fieldStatus,available_sections:available};
  // Read the selected label, never the list of swatches or hover previews.
  const values=new Set();
  const add=v=>{v=clean(v);if(v&&v.length<=80)values.add(v)};
  for(const el of document.querySelectorAll('#inline-twister-expanded-dimension-text-color_name,#variation_color_name .selection,#variation_color_name select')){
    if(visible(el))add(el.tagName==='SELECT'?el.selectedOptions?.[0]?.textContent:el.innerText);
  }
  for(const el of document.querySelectorAll('#inline-twister-expander-header-color_name[aria-label]')){
    if(visible(el))add(/^Selected Colou?r is (.+?)(?:\. Tap to .*|\.?$)/i.exec(clean(el.getAttribute('aria-label')))?.[1]);
  }
  if(!values.size){
    for(const row of document.querySelectorAll('#productOverview_feature_div tr,#productOverview tr,#productDetails_techSpec_section_1 tr')){
      if(!visible(row)||row.cells.length!==2)continue;
      if(/^(colou?r|颜色|顏色|色|farbe|couleur|colore)\s*[:：]?$/i.test(clean(row.cells[0].innerText)))add(row.cells[1].innerText);
    }
  }
  const asin=/\/(?:dp|gp\/product)\/([a-z0-9]{10})/i.exec(location.href)?.[1];
  const mismatch=[...document.querySelectorAll('input#ASIN')].some(e=>e.value&&asin&&e.value.toUpperCase()!==asin.toUpperCase());
  if(mismatch||values.size>1)return {...base,status:'waiting_any_field'};
  // Only labelled model fields, never options, recommendations or compatibility lists.
  const models=new Set();
  const recordModel=(label,value)=>{
    const k=clean(label).replace(/[\u200e\u200f:：]/g,'').trim();
    const v=clean(value).replace(/[\u200e\u200f]/g,'').trim();
    if(/^(?:item model number|model number|model name|model|型号|商品型号|型番|modellnummer|numéro du modèle)$/i.test(k)&&v&&v.length<=80)models.add(v);
  };
  for(const row of document.querySelectorAll('#productOverview_feature_div tr,#productOverview tr,#productDetails_techSpec_section_1 tr,#productDetails_detailBullets_sections1 tr')){
    if(visible(row)&&row.cells.length===2)recordModel(row.cells[0].innerText,row.cells[1].innerText);
  }
  for(const label of document.querySelectorAll('#detailBullets_feature_div li .a-text-bold')){
    if(visible(label)&&visible(label.nextElementSibling))recordModel(label.innerText,label.nextElementSibling.innerText);
  }
  const variant=values.size?{selected_color:[...values][0]}:{};
  if(models.size===1)variant.item_model=[...models][0];
  return {...base,status:available?'extracted':'waiting_any_field',source:{title,bullets,description,...variant}};
}
// Concurrent first poll and toolbar click must share one storage write.
let clientPromise;
function clientId(){
 if(!clientPromise)clientPromise=loadClient().catch(err=>{clientPromise=null;throw err});
 return clientPromise;
}
async function loadClient() {
  const {amazon_bridge_client:id}=await chrome.storage.local.get('amazon_bridge_client');
  if(typeof id==='string' && /^[a-f0-9]{32}$/.test(id)) return id;
  const next=Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,'0')).join('');
  await chrome.storage.local.set({amazon_bridge_client:next});return next;
}
async function post(path,body) {
  const r=await fetch(ENDPOINT+path,{method:'POST',headers:{'Content-Type':'application/json','X-ZYing-Bridge-Key':BRIDGE_KEY},body:JSON.stringify(body),cache:'no-store',credentials:'omit',signal:AbortSignal.timeout(3500)});
  if(!r.ok) throw Error('bridge HTTP '+r.status);
  return r.json();
}
async function setState(s) {await chrome.storage.session.set({[STATE]:s});}
async function findTab(url) {
  const matches=(await chrome.tabs.query({url:AMAZON_HOSTS.map(h=>'https://'+h+'/*')}))
    .filter(t=>canonical(t.url)===url || canonical(t.pendingUrl)===url);
  matches.sort((a,b)=>Number(b.active)-Number(a.active)||(b.lastAccessed||0)-(a.lastAccessed||0)||a.id-b.id);
  return matches[0]||null;
}
async function bounded(request,ms,label){
  let timer;
  try{return await Promise.race([request,new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error(label)),ms)})])}
  finally{clearTimeout(timer)}
}
async function cleanupAmazon(s) {
  if(!s?.owned || !s.url || canonical(s.url)!==s.url || !Number.isInteger(s.tab_id) || s.blocked) return;
  try {
    const t=await chrome.tabs.get(s.tab_id);
    if(t.id===s.tab_id && !t.active && !t.pinned && !t.pendingUrl &&
       t.windowId===s.windowId && canonical(t.url)===s.url) await chrome.tabs.remove(t.id);
  } catch {} // No fallback to an active or similar tab.
}
async function expireAmazon(){
  const s=(await chrome.storage.session.get(STATE))[STATE];
  if(s?.url && Date.now()-s.started>125000){
    await cleanupAmazon(s);
    await chrome.storage.session.remove(STATE);
  }
}
async function processJob(client,job) {
  const url=canonical(job.url);
  if(!url || url!==job.url || !/^[a-f0-9]{32}$/.test(job.job_id)) return;
  let s=(await chrome.storage.session.get(STATE))[STATE];
  if(!s || s.job_id!==job.job_id) {
    if(s) await cleanupAmazon(s);
    s={url,job_id:job.job_id,tab_id:null,owned:false,opening:false,started:Date.now(),previous:null,stable_at:0};
    await setState(s);
  }
  const report=async(status,extra={})=>post('/progress',{client_id:client,job_id:job.job_id,status,...extra});
  const send=async(status,extra={})=>{
    try{return await post('/result',{client_id:client,job_id:job.job_id,status,...extra});}
    finally{if(status==='error')await cleanupAmazon(s);}
  };
  let tab;
  if(s.tab_id!==null) {
    try {tab=await chrome.tabs.get(s.tab_id);} catch {await send('error',{error:'本次目标 Amazon 标签已关闭，未重新打开'});return;}
  } else {
    tab=await findTab(url);
    if(!tab) {
      if(s.opening) {
        if(Date.now()-(s.openedAt||s.started)<12000){await report('waiting_created_tab');return;}
        await send('error',{error:'Amazon 创建标签后未找到目标，未重复开页，请检查原浏览器环境'});return;
      }
      s.openedAt=Date.now();
      s.opening=true;await setState(s);
      tab=await bounded(chrome.tabs.create({url,active:false}),10000,'创建标签超时，未重复开页');s.owned=true;s.windowId=tab.windowId;
    }
    s.tab_id=tab.id;await setState(s);
  }
  if(tab.discarded && s.owned && !s.woke && !tab.active && canonical(tab.url)===url && !tab.pendingUrl){
    s.woke=true;s.previous=null;await setState(s);
    await bounded(chrome.tabs.reload(tab.id),5000,'后台商品页恢复超时');
    await report('waiting_navigation');return;
  }
  if(tab.pendingUrl && canonical(tab.pendingUrl)!==url){await send('error',{error:'Amazon 正在离开本次商品，未采集'});return;}
  if(canonical(tab.url)!==url) {
    if(canonical(tab.pendingUrl)===url || ((tab.status==='loading'||s.owned)&&Date.now()-s.started<30000)) {await report('waiting_navigation');return;}
    await send('error',{error:'Amazon 标签已跳转到其他商品、登录或验证页，未采集'});return;
  }
  // Existing target tab stays exactly as it was; new tabs open inactive.
  // The user's ERP/other tabs are never focused or selected by source collection.
  let data;
  try {
    const records=await bounded(chrome.scripting.executeScript({target:{tabId:s.tab_id,frameIds:[0]},func:extractAmazonDOM}),6500,'Amazon DOM 读取超时');
    if(records.length!==1 || records[0].frameId!==0) throw Error('主文档不唯一');
    data=records[0].result;
  } catch(e) {
    s.previous=null;s.readFailures=(s.readFailures||0)+1;await setState(s);
    if(s.readFailures>=3){await send('error',{error:'Amazon 连续三次无法读取页面，请检查标签是否休眠或访问权限'});return;}
    await report('waiting_dom',{detail:String(e).slice(0,180)});return;}
  s.readFailures=0;
  if(!data || canonical(data.url)!==url) {await send('error',{error:'DOM 返回网址与本次 ASIN 不符'});return;}
  const evidence={counts:data.counts,raw_counts:data.raw_counts,visible_title_count:data.visible_title_count,
    main_title_count:data.main_title_count,title_strategy:data.title_strategy,field_status:data.field_status,
    available_sections:data.available_sections,background_only:true};
  if(data.status==='blocked_page') {
    s.blocked=true;await setState(s);
    await report('blocked_page',evidence);
    await send('error',{error:'Amazon 商品页出现登录或验证，请正常人工完成后再试。'});return;
  }
  if(data.status!=='extracted' || data.ready_state==='loading') {
    s.previous=null;await setState(s);
    await report(data.status==='extracted'?'waiting_page_load':data.status||'waiting_any_field',evidence);return;
  }
  const sig=JSON.stringify(data.source);
  if(s.previous!==sig) {s.previous=sig;s.stable_at=Date.now();await setState(s);}
  // Full source: two matching reads. Partial source: six stable seconds
  // allow delayed sections to appear, then archive whatever is verified.
  // No compulsory title, bullets, or description; zero fields never pass.
  const available=data.available_sections;
  const missing=available<3;
  if(Date.now()-s.stable_at<(missing?6000:1000)) {
    await report(missing?'waiting_optional_sections':'waiting_stable',{...evidence,bullet_count:data.source.bullets.length});return;
  }
  const current=await chrome.tabs.get(s.tab_id);
  if(current.discarded|| (current.pendingUrl&&canonical(current.pendingUrl)!==url)||canonical(current.url)!==url) {await send('error',{error:'采集结束时目标 ASIN 已变化'});return;}
  const ack=await send('ok',{url:data.url,...evidence,source:data.source,tab_reused:!s.owned});
  if(ack.accepted) await cleanupAmazon(s);
  await chrome.storage.session.remove(STATE);
}
function canonicalDoubao(raw) {
  try {
    const u=new URL(raw);
    if(u.protocol!=='https:' || !['doubao.com','www.doubao.com'].includes(u.hostname) ||
       u.username || u.password || u.port || u.search || u.hash) return null;
    const m=u.pathname.match(/^\/chat\/([0-9]{8,30})\/?$/);
    if(m)return 'https://doubao.com/chat/'+m[1];
    if(u.pathname==='/chat'||u.pathname==='/chat/')return 'https://doubao.com/chat/';
  }catch{}
  return null;
}
// Never read body text, messages, history, or the clipboard.
// A single visible focused editable in the main lower composer is required.
function extractDoubaoDraft(geometryOnly=false,action='inspect',expectedUrl='',prompt='') {
  const base={url:location.href};
  const selector='textarea,[contenteditable="true"],[contenteditable="plaintext-only"]';
  function visible(e) {
    if(!e.isConnected || e.disabled || e.readOnly || e.getAttribute('aria-disabled')==='true')return false;
    for(let p=e;p && p.nodeType===1;p=p.parentElement){
      const css=getComputedStyle(p);
      if(p.hidden||p.getAttribute('aria-hidden')==='true'||css.display==='none'||css.visibility==='hidden')return false;
    }
    const r=e.getBoundingClientRect();
    return r.width>=120 && r.height>=12 && r.bottom>=innerHeight*.55 &&
      r.top<innerHeight && r.right>innerWidth*.35 && r.left<innerWidth &&
      e.getClientRects().length>0;
  }
  const nodes=[...document.querySelectorAll(selector)].filter(e=>
    visible(e) && (e.tagName==='TEXTAREA'||e.isContentEditable) &&
    !e.parentElement?.closest(selector));
  if(!nodes.length)return {...base,status:'waiting_editor'};
  if(nodes.length!==1)return {...base,status:'ambiguous_editor'};
  const e=nodes[0];
  if(geometryOnly){
    const value=e.tagName==='TEXTAREA'?e.value:e.innerText;
    const readingCards=action==='attachments';
    if(typeof value!=='string'||(!readingCards&&value.trim())||e.querySelector('img,video,audio'))return {...base,status:'draft'};
    const r=e.getBoundingClientRect(),css=getComputedStyle(e);
    const x=r.left+(parseFloat(css.paddingLeft)||0),y=r.top+(parseFloat(css.paddingTop)||0);
    const hit=document.elementFromPoint(x+90,y+12);
    if((visualViewport&&visualViewport.scale!==1)||!hit||!(e===hit||e.contains(hit)))return {...base,status:'covered'};
    // Only inspect the compact composer, never the surrounding conversation.
    let layout='',box=null;
    for(let p=e.parentElement;p&&p!==document.body;p=p.parentElement){
      const bounds=p.getBoundingClientRect();
      if(bounds.height>innerHeight*.75||bounds.width>r.width+200)break;
      const local=(p.innerText||'').replace(/\s+/g,'');
      if(local.includes('图片生成')&&(/自动比例|Seedream|帮我写|PPT生成/.test(local))){
        box=p;layout=/自动比例|Seedream/.test(local)?'image_ready':'chat_ready';break;
      }
    }
    // Read only control labels around the editor, never chat text.
    let voice=false,busy=false;
    for(const button of document.querySelectorAll('button,[role="button"],[aria-label],[title],[data-testid]')){
      const q=button.getBoundingClientRect(),cx=q.left+q.width/2,cy=q.top+q.height/2;
      if(q.width<10||q.width>90||q.height<10||q.height>70||cy<y+18||cy>y+100||cx<r.right-86||cx>r.right+45)continue;
      const top=document.elementFromPoint(cx,cy);
      if(!top||!button.contains(top))continue;
      const label=['aria-label','title','data-testid'].map(k=>button.getAttribute(k)||'').join(' ');
      if(/停止生成|停止回答|中断生成|停止输出|stop[-_ ]?(generat|response|output)|stop_button/i.test(label))busy=true;
      if(!button.disabled&&button.getAttribute('aria-disabled')!=='true'&&/语音输入|语音转文字|麦克风|voice[-_ ]?input|microphone|dictation/i.test(label))voice=true;
    }
    const shown=n=>n.getClientRects().length&&getComputedStyle(n).visibility!=='hidden';
    if(box&&[...box.querySelectorAll('[aria-busy=true],[role=progressbar],[data-testid*=stop],button,[role=button]')].some(n=>shown(n)&&(n.matches('[aria-busy=true],[role=progressbar],[data-testid*=stop]')||/停止生成|停止回答|停止输出/.test(n.innerText||''))))busy=true;
    // Never return an image URL, a filename or editor text in a geometry probe.
    // Bind each thumb to this one composer, excluding previous messages.
    function attachments(){
      if(!box||box.querySelector('[data-message-author-role],[data-testid="message-list"]'))return null;
      const rects=[],scope=box.getBoundingClientRect();
      const card='[data-testid="attachment-image-card"],[data-testid*="attachment-image"],[data-testid*="upload-image"],[data-testid*="image-preview"]';
      const images=[...box.querySelectorAll('img')].filter(im=>{
        const q=im.getBoundingClientRect();
        return shown(im)&&q.width>=30&&q.height>=30&&q.bottom<=r.top+15&&
          !im.closest('aside,nav,[role=menu],[role=dialog]');
      });
      const holders=[...box.querySelectorAll(card)].filter(n=>shown(n)&&!n.parentElement.closest(card));
      if(!holders.length&&!images.length)return null;
      const problem='[aria-busy=true],[role=progressbar],[data-status=uploading],[data-status=error],[data-status=failed],[data-testid*=progress],[aria-label*="上传失败"]';
      if(busy||[...box.querySelectorAll(problem)].some(shown)||/上传失败|重新上传|正在上传/.test(box.innerText||''))return {state:'pending'};
      if(holders.some(n=>!images.some(im=>n.contains(im))))return {state:'pending'};
      for(const im of images){
        const q=im.getBoundingClientRect();
        if(!im.complete||!im.naturalWidth||!im.naturalHeight||q.width<36||q.width>120||
           q.height<36||q.height>120||q.left<scope.left-1||q.right>scope.right+1||
           q.top<scope.top-1||q.top<0||q.right>innerWidth||getComputedStyle(im).opacity==='0')return {state:'pending'};
        const target=document.elementFromPoint(q.left+q.width/2,q.top+q.height/2);
        if(!target||!box.contains(target))return {state:'covered'};
        if(!im.closest(card)&&!/^blob:|^data:image\//.test(im.currentSrc||im.src)&&
           !im.parentElement.querySelector('button,[aria-label*="删除"],[aria-label*="移除"]')&&
           !(q.width>=50&&q.width<=64&&Math.abs(q.width-q.height)<=3&&q.bottom>=r.top-45&&
             q.left>=x-25&&q.top-scope.top<=30))return null;
        rects.push([q.left,q.top,q.width,q.height]);
      }
      rects.sort((a,b)=>Math.abs(a[1]-b[1])>5?a[1]-b[1]:a[0]-b[0]);
      return rects.length&&rects.length<=20?{state:'loaded',rects}:{state:'pending'};
    }
    if(action!=='inspect'&&!readingCards){
      const exact=()=>location.href.replace('https://www.doubao.com/','https://doubao.com/').replace(/\/$/,'')===expectedUrl&&document.hasFocus()&&document.visibilityState==='visible';
      const current=attachments();
      if(!exact()||busy||(current&&current.state!=='loaded')||!['focus','write'].includes(action))return {...base,status:'blocked'};
      e.focus({preventScroll:true});
      const empty=()=>!(e.tagName==='TEXTAREA'?e.value:e.innerText).trim();
      if(!exact()||document.activeElement!==e||!e.isConnected||!empty())return {...base,status:'not_focused'};
      if(action==='write'){
        if(!prompt||prompt.length>40000||!(/本批图号[：:]\s*[a-f0-9]{20}/.test(prompt)))return {...base,status:'blocked'};
        document.execCommand('insertText',false,prompt);
        const norm=s=>s.replace(/[\s\u200b\ufeff]/g,'');
        if(!exact()||!e.isConnected||norm(e.tagName==='TEXTAREA'?e.value:e.innerText)!==norm(prompt))return {...base,status:'write_uncertain'};
      }
    }
    const geometry=[innerWidth,innerHeight,devicePixelRatio,x,y,r.right,r.bottom,busy?'busy':voice?'voice':layout||'unknown'];
    if(action==='inspect'||readingCards){
      const cards=attachments();
      if(cards||readingCards)geometry.push(cards||{state:'missing'});
    }
    return {...base,status:'ok',geometry};
  }
  if(!document.hasFocus() || !(document.activeElement===e||e.contains(document.activeElement)))
    return {...base,status:'not_focused'};
  if(e.querySelector('img,video,audio,input[type=file]'))return {...base,status:'editor_attachment'};
  const text=e.tagName==='TEXTAREA'?e.value:e.innerText;
  if(typeof text!=='string'||text.length>40000)return {...base,status:'editor_too_long'};
  return {...base,status:'ok',focused:true,count:1,text};
}
async function processDraftJob(client,job) {
  const url=canonicalDoubao(job.url);
  if(!url||url!==job.url||!(/^[a-f0-9]{32}$/.test(job.job_id)))return;
  const send=async(status,extra={})=>post('/result',{client_id:client,job_id:job.job_id,status,...extra});
  const tabs=(await chrome.tabs.query({url:['https://doubao.com/*','https://www.doubao.com/*'],active:true}))
    .filter(t=>t.active&&canonicalDoubao(t.url)===url);
  if(tabs.length!==1){await send(tabs.length?'ambiguous_tab':'waiting_active_tab');return;}
  const tab=tabs[0];
  const rows=await chrome.scripting.executeScript({target:{tabId:tab.id,frameIds:[0]},func:extractDoubaoDraft});
  const data=rows.length===1&&rows[0].frameId===0?rows[0].result:null;
  const current=await chrome.tabs.get(tab.id);
  if(!data||canonicalDoubao(data.url)!==url||canonicalDoubao(current.url)!==url||!current.active){
    await send('page_changed');return;
  }
  if(data.status==='ok')await send('ok',{url:data.url,count:data.count,focused:data.focused,text:data.text});
  else await send(data.status||'error');
}
// Read only the current task's bounded marked reply in its exact fixed chat.
// Render markdown ordered lists with their DOM numbering; never click or mutate.
function extractDoubaoReply(pid,token) {
  const base={url:location.href};
  if(!/^\d{9}$/.test(pid)||!(/^[a-f0-9]{32}$/.test(token)))return {...base,status:'error'};
  const start='文案开始：'+pid+' '+token,end='文案结束：'+pid+' '+token;
  function visible(e){
    for(let p=e;p&&p.nodeType===1;p=p.parentElement){
      const css=getComputedStyle(p);
      if(p.hidden||p.getAttribute('aria-hidden')==='true'||css.display==='none'||css.visibility==='hidden'||css.visibility==='collapse')return false;
    }
    return !!e&&e.isConnected&&e.getClientRects().length>0;
  }
  // No focus dependency or active-tab requirement. The stop signal is an
  // additional negative gate; the backend also requires a stable complete block.
  const stop=[...document.querySelectorAll('button,[role="button"]')].some(e=>{
    if(!visible(e)||e.disabled||e.getAttribute('aria-disabled')==='true')return false;
    const label=[e.getAttribute('aria-label'),e.getAttribute('title'),e.getAttribute('data-testid'),e.innerText].filter(Boolean).join(' ');
    return /停止生成|停止回复|停止响应|stop generating|stop responding|stop response|stop.generate/i.test(label);
  });
  if(stop)return {...base,status:'generating'};
  const markerRE=kind=>new RegExp('^[ \\t]*(?:\\*\\*)?文案'+kind+'[：:][ \\t]*'+pid+'[ \\t]+'+token+'(?:\\*\\*)?[ \\t]*$');
  const starts=markerRE('开始'),ends=markerRE('结束');
  function blocks(text){
    const lines=text.replace(/\r\n?/g,'\n').replace(/[\u200b\u200e\u200f\ufeff]/g,'').split('\n');
    const result=[];
    for(let i=0;i<lines.length;i++){
      if(!starts.test(lines[i]))continue;
      for(let j=i+1;j<lines.length;j++){
        if(starts.test(lines[j]))break;
        if(!ends.test(lines[j]))continue;
        const content=lines.slice(i+1,j).join('\n').trim();
        // Reject the empty four-heading skeleton in the user's prompt.
        // Python independently validates EVERY field, marker, limit and bullet.
        if(/short title\s*[:：]\s*\S/i.test(content)&&/long title\s*[:：]\s*\S/i.test(content)&&
           /five bullet points\s*[:：]?/i.test(content)&&/product description\s*[:：]?/i.test(content)&&
           /^[ \t]*1[.)、．][ \t]+\S/m.test(content)){
          result.push(start+'\n'+content+'\n'+end);
        }
        break;
      }
    }
    return result;
  }
  function rendered(root){
    let chunks=[],count=0,size=0;
    const add=s=>{size+=s.length;if(size>30000)throw Error('reply candidate too long');chunks.push(s)};
    const walk=n=>{
      if(++count>10000)throw Error('reply candidate too broad');
      if(n.nodeType===3){add(n.nodeValue||'');return;}
      if(n.nodeType!==1)return;
      const tag=n.tagName;
      if(['SCRIPT','STYLE','BUTTON','SVG','NOSCRIPT','INPUT','TEXTAREA','NAV','ASIDE'].includes(tag)||n.isContentEditable||n.getAttribute('aria-hidden')==='true'||n.hidden)return;
      const css=getComputedStyle(n);if(css.display==='none'||css.visibility==='hidden')return;
      if(tag==='BR'){add('\n');return;}
      const block=['P','DIV','SECTION','ARTICLE','MAIN','LI','OL','UL','PRE','H1','H2','H3','H4','H5','H6','BLOCKQUOTE'].includes(tag)||/^(block|list-item|flex|grid|table)/.test(css.display);
      if(block)add('\n');
      if(tag==='LI' && n.parentElement?.tagName==='OL'){
        let idx=Number(n.parentElement.getAttribute('start')||1);
        for(const li of n.parentElement.children){if(li===n)break;if(li.tagName==='LI')idx++;}
        if(n.hasAttribute('value'))idx=Number(n.getAttribute('value'));
        // If the visible list already contains a literal index, don't repeat it.
        if(!/^\s*\d+[.)、．]\s/.test(n.innerText||''))add(String(idx)+'. ');
      }
      for(const child of n.childNodes)walk(child);
      if(block)add('\n');
    };
    walk(root);return chunks.join('').replace(/[ \t]+\n/g,'\n').replace(/\n[ \t]+/g,'\n').replace(/(^|\n)([1-5][.)、．])[ \t]*\n+[ \t]*(?=\S)/g,'$1$2 ').replace(/\n{3,}/g,'\n\n');
  }
  const found=new Set(),seen=new Set();
  const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
  let node,scanned=0,anchors=0;
  while((node=walker.nextNode())){
    if(++scanned>120000)return {...base,status:'waiting_reply'};
    if(!(node.nodeValue||'').includes(token))continue;
    if(++anchors>32)return {...base,status:'ambiguous_reply'};
    let e=node.parentElement;
    for(let depth=0;e&&depth<18&&e!==document.body&&e!==document.documentElement;depth++,e=e.parentElement){
      if(!visible(e)||e.closest('textarea,[contenteditable="true"],[contenteditable="plaintext-only"],nav,aside'))break;
      if(seen.has(e))continue;seen.add(e);
      // textContent is only used as a bounded marker gate; unrelated text
      // never leaves the page. Avoid serializing oversized conversation roots.
      const raw=e.textContent||'';
      if(raw.length>30000)break;
      if(!raw.includes(token)||!raw.includes('文案开始')||!raw.includes('文案结束'))continue;
      let parsed=[];
      try{parsed=blocks(rendered(e));}catch{continue;}
      if(parsed.length){for(const b of parsed)found.add(b);break;}
    }
  }
  if(found.size!==1)return {...base,status:found.size?'ambiguous_reply':'waiting_reply'};
  return {...base,status:'ok',generating:false,text:[...found][0]};
}
async function processReplyJob(client,job) {
  const url=canonicalDoubao(job.url);
  if(!url||url.endsWith('/chat/')||url!==job.url||!(/^[a-f0-9]{32}$/.test(job.job_id)))return;
  const send=async(status,extra={})=>post('/result',{client_id:client,job_id:job.job_id,status,...extra});
  const tabs=(await chrome.tabs.query({url:['https://doubao.com/*','https://www.doubao.com/*']}))
    .filter(t=>canonicalDoubao(t.url)===url);
  if(tabs.length!==1){await send(tabs.length?'ambiguous_tab':'waiting_tab');return;}
  const tab=tabs[0];
  const rows=await chrome.scripting.executeScript({target:{tabId:tab.id,frameIds:[0]},func:extractDoubaoReply,args:[job.product_id,job.task_token]});
  const data=rows.length===1&&rows[0].frameId===0?rows[0].result:null;
  const current=await chrome.tabs.get(tab.id);
  if(!data||canonicalDoubao(data.url)!==url||canonicalDoubao(current.url)!==url){await send('page_changed');return;}
  if(data.status==='ok')await send('ok',{url:data.url,generating:data.generating,text:data.text});
  else await send(data.status||'error');
}
async function selectEdgeDialog(job) {
  const ids=job.dialogs, role=job.role, roles=['image','copy'];
  if(!ids||!roles.includes(role)||ids.image===ids.copy||
     !roles.every(k=>typeof ids[k]==='string'&&/^[0-9]{8,30}$/.test(ids[k])))return {status:'invalid'};
  const w=await chrome.windows.getLastFocused();
  if(!w.focused||w.type!=='normal')return {status:'focus'};
  const desired=k=>'https://doubao.com/chat/'+ids[k];
  const read=async()=>{
    const rows=await chrome.tabs.query({windowId:w.id});
    const pair={};
    for(const k of roles){
      const matches=rows.filter(t=>t.windowId===w.id&&canonicalDoubao(t.url)===desired(k));
      if(matches.length!==1)return {status:(matches.length?'duplicate_':'missing_')+k};
      if(matches[0].pendingUrl||!Number.isInteger(matches[0].id))return {status:'changed'};
      pair[k]=matches[0];
    }
    return pair;
  };
  const before=await read();
  if(before.status)return before;
  const target=before[role];
  const current=await chrome.windows.getLastFocused();
  if(!current.focused||current.id!==w.id)return {status:'focus'};
  if(!target.active)await chrome.tabs.update(target.id,{active:true});
  const after=await read(),end=await chrome.windows.getLastFocused();
  if(after.status||end.id!==w.id||!end.focused||!after[role].active||
     !roles.every(k=>before[k].id===after[k].id))return {status:'changed'};
  return {status:'ok',pair_verified:true,url:desired(role)};
}
async function poll() {
  if(busy || Date.now()<nextPoll) return;
  busy=true;nextPoll=Date.now()+1200;
  try {
    await expireAmazon();
    const client=await clientId();
    let job=await post('/job',{client_id:client,protocol:2,window_protocol:1,tabs_protocol:1,editor_protocol:1,focus_protocol:1,image_protocol:1,draft_protocol:1,reply_protocol:1});
    // Once a job connects, poll it immediately and then at short intervals,
    // not just on the next alarm or a background content-script heartbeat.
    const deadline=Date.now()+95000;
    while(job.job_id && Date.now()<deadline) {
      try {if(job.kind==='edge_tabs'){
        const result=await selectEdgeDialog(job);
        await post('/result',{client_id:client,job_id:job.job_id,...result});
        return;
      }else if(job.kind==='edge_window'||job.kind==='edge_editor'){
        const read=async()=>{
          const w=await chrome.windows.getLastFocused();
          if(!w.focused || w.type!=='normal')return null;
          const tabs=await chrome.tabs.query({active:true,windowId:w.id});
          if(tabs.length!==1 || tabs[0].pendingUrl)return null;
          const url=canonicalDoubao(tabs[0].url);
          return url&&!url.endsWith('/chat/')?{id:tabs[0].id,win:w.id,url}:null;
        };
        const a=await read();
        if(job.kind==='edge_editor'){
          let status='changed',geometry=null;
          if(a&&a.url===job.url){
            const frames=await chrome.scripting.executeScript({target:{tabId:a.id,frameIds:[0]},func:extractDoubaoDraft,args:[true,job.action||"inspect",job.url,job.prompt||""]});
            const data=frames.length===1&&frames[0].frameId===0&&frames[0].result;
            const b=await read();
            if(data&&b&&a.id===b.id&&a.win===b.win&&a.url===b.url&&canonicalDoubao(data.url)===a.url){
              status=data.status;geometry=data.geometry;
            }
          }
          await post('/result',{client_id:client,job_id:job.job_id,status,geometry,url:a?.url,tab_id:a?.id});
          return;
        }
        const b=await read();
        const ok=a&&b&&a.id===b.id&&a.win===b.win&&a.url===b.url;
        await post('/result',{client_id:client,job_id:job.job_id,status:ok?'ok':'unverified',url:ok?a.url:null,tab_id:ok?a.id:null});
        return;
      }else if(job.kind==='image_turn')await processImages(client,job);else if(job.kind==='doubao_draft')await processDraftJob(client,job);else if(job.kind==='doubao_reply')await processReplyJob(client,job);else await processJob(client,job);}
      catch(e) {
        try {await post('/result',{client_id:client,job_id:job.job_id,status:'error',error:'本地扩展执行异常：'+String(e).slice(0,250)});}catch{}
        return;
      }
      await new Promise(resolve=>setTimeout(resolve,1500));
      job=await post('/job',{client_id:client,protocol:2,window_protocol:1,tabs_protocol:1,editor_protocol:1,focus_protocol:1,image_protocol:1,draft_protocol:1,reply_protocol:1});
    }
  } catch { /* No running workbench: stay idle, no page actions. */ }
  finally {busy=false;if(Date.now()>=nextPoll)nextPoll=0;}
}
function setup() {chrome.alarms.create(ALARM,{periodInMinutes:0.5});void poll();}
chrome.runtime.onInstalled.addListener(setup);
chrome.runtime.onStartup.addListener(setup);
chrome.alarms.onAlarm.addListener(a=>{if(a.name===ALARM)void poll();});
chrome.runtime.onMessage.addListener((m,sender)=>{if(m?.type==='amazon-poll'&&(canonical(sender.url||sender.tab?.url)||canonicalDoubao(sender.url||sender.tab?.url)))void poll();});
chrome.action.onClicked.addListener(async tab=>{
  // A heartbeat can never request replacement of a local pairing.
  const url=canonicalDoubao(tab.url);
  if(url && tab.active && url!=='https://doubao.com/chat/'){
    try{
      const result=await post('/progress',{client_id:await clientId(),relink_click:true,image_protocol:1,cid:url.split('/').pop()});
      if(result.relink){
        if(result.check){
          const saved=(await chrome.storage.local.get('amazon_bridge_client')).amazon_bridge_client;
          if(saved===await clientId()){
            await post('/job',{client_id:saved,image_protocol:1,check:result.check});
          }
        }
        return;
      }
    }catch{}
  }
  if(!busy)nextPoll=0;void poll();
});
chrome.tabs.onUpdated.addListener((id,change,tab)=>{
  if(change.status==='complete' && canonical(tab.url) && !busy){nextPoll=0;void poll();}
});
void chrome.alarms.get(ALARM).then(a=>{if(!a)setup();});
