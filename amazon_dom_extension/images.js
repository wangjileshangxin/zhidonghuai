// Runs in the isolated world of the selected, paired Doubao chat only.
async function imageTurn(job){
 const same=()=>location.protocol==='https:'&&['doubao.com','www.doubao.com'].includes(location.hostname)&&location.pathname.replace(/\/$/,'')==='/chat/'+job.cid&&(job.background===true||document.visibilityState==='visible');
 const clean=s=>s.replace(/[\s\u200b\ufeff]/g,'').replace(/：/g,':');
 const excluded='[contenteditable=true],aside,nav,textarea,[data-message-author-role=user],[data-testid="attachment-image-card"],[data-testid="send_message"],[aria-hidden="true"]';
 const marker='本批完成:'+job.token;
 let pending=null,lastMove=-1,diag={},layered=new Set();
 function painted(e,box){
   for(let n=e;n&&n!==box;n=n.parentElement){
     const c=getComputedStyle(n);
     if(n.hidden||c.display==='none'||c.visibility==='hidden'||c.opacity==='0')return false;
   }
   return true;
 }
 const evidence={};
 const full=new Map();
 const mapped=new Map();
 async function lookup(src){
 return new Promise(resolve=>{
  const id=crypto.randomUUID();
  function end(url){clearTimeout(t);removeEventListener('message',on);resolve(url)}
  function on(e){if(e.source===window&&e.origin===location.origin&&e.data?.type==='zy:found'&&e.data.id===id){evidence.method=({"接口原图":"api","组件原图":"component","缩略图":"thumbnail"})[e.data.source]||"unknown";end(e.data.url)}}
  const t=setTimeout(()=>end(null),1800);
  addEventListener('message',on);window.postMessage({type:'zy:lookup',id,src},location.origin);
 });

 }
 async function resolvePending(){
   // Only a unique preview URL in this exact reply may prove an original exists.
   for(let i=0;i<job.count && pending;i++){
     const e=pending,src=e.currentSrc||e.src;
     if(!job.background||!diag.unique_source||!/^https:/.test(src))break;
     const original=await lookup(src);
     if(!original||original===src||!/^https:/.test(original)||!e.isConnected||(e.currentSrc||e.src)!==src)break;
     mapped.set(e,src);
     const found=find();
     if(found)return found;
   }
   return null;
 }
 let reason='no_images';
 function fail(s){reason=s;return null}
 function find(){
  pending=null;diag={};layered=new Set();full.clear();
  if(!same())return fail('chat_not_visible');
  const marks=[...document.querySelectorAll('p,span,div,li,code,strong')].filter(e=>e.children.length<16&&e.textContent.length<180&&clean(e.textContent).includes(job.token)&&!e.closest(excluded)&&e.getClientRects().length&&(clean(e.textContent)===marker||(!e.querySelector('img')&&clean(e.innerText||'').endsWith(marker)&&!e.innerText.includes('本批图号'))));
  const leaves=marks.filter(e=>!marks.some(m=>m!==e&&e.contains(m)));
  evidence.marker_count=leaves.length; evidence.group_count=0;evidence.slots=[];
  if(leaves.length!==1)return fail(leaves.length?'duplicate_marker':'marker_not_loaded');
  const m=leaves[0];

  // The gallery and footer can be siblings of the user prompt in one shared wrapper.
  // Bound the interval by the nearest generation header and this exact footer.
  const user='[data-message-author-role=user],[data-role=user],[data-testid="send_message"],[data-testid="attachment-image-card"],textarea,[contenteditable=true]';
  const assistant='[data-message-author-role=assistant],[data-role=assistant],[data-testid="receive_message"]';
  const before=(a,b)=>!a.contains(b)&&!b.contains(a)&&!!(a.compareDocumentPosition(b)&4);
  const visible=e=>e.getClientRects().length&&painted(e,document.body);
  function interval(){
   const titles=[...document.querySelectorAll('span,p,div,strong,label,h3,h4')].filter(e=>
    before(e,m)&&!e.closest(excluded+','+user)&&e.textContent.length<45&&
    /^(已完成图片生成|图片生成完成|已生成图片)$/.test(clean(e.textContent))&&visible(e));
   const h=titles.at(-1);
   if(!h)return fail('reply_boundary_no_header');
   const between=e=>before(h,e)&&before(e,m);
   const range=document.createRange();range.setStartAfter(h);range.setEndBefore(m);
   if(/本批(?:完成|图号):[a-f0-9]{20}/i.test(clean(range.toString())))return fail('reply_boundary_other_token');
   const parent=range.commonAncestorContainer;
   if([...parent.querySelectorAll(user+',[data-testid="message_action_copy"]')].some(e=>between(e)&&visible(e)))
     return fail('reply_boundary_message');
   const imgs=[...parent.querySelectorAll('img')].filter(e=>between(e)&&visible(e)&&!e.closest(excluded+','+user));
   const owners=new Set([h,...imgs,m].map(e=>e.closest(assistant)).filter(Boolean));
   if(owners.size>1)return fail('reply_boundary_multiple_replies');
   if(!imgs.length)return fail('reply_boundary_no_images');
   return imgs;
  }
  if(m.closest(user))return fail('reply_boundary_message');
  for(let p=m.parentElement;p;p=p.parentElement){
   const txt=clean(p.innerText||'');
   const shared=p===document.body||p.querySelector(user)||
      p.querySelectorAll('[data-testid="message_action_copy"]').length>1||
      (txt.match(/本批完成[:：][0-9a-f]{20}/ig)||[]).length!==1||/本批图号[:：][0-9a-f]{20}/i.test(txt);
   const candidates=shared?interval():p.querySelectorAll('img');
   if(!candidates)return null;
   const groups=[];
   for(const e of candidates){
    const r=e.getBoundingClientRect();
    if(r.width<96||r.height<96||e.closest('[role=button][aria-label="avatar"]')||!painted(e,p))continue;
    if(!(e.compareDocumentPosition(m)&4))return fail('image_after_marker');
    let g=groups.find(g=>['left','top','width','height'].every(k=>Math.abs(g.r[k]-r[k])<3));
    if(!g){g={r,items:[]};groups.push(g)}
    g.items.push(e)
   }
   // Dimensions and URL schemes only. Never record the resource address.
   if(groups.length){
    evidence.group_count=groups.length;
    evidence.slots=groups.slice(0,20).map((g,i)=>({
      slot:i+1,layers:g.items.length,width:Math.round(g.r.width),height:Math.round(g.r.height),
      elements:g.items.slice(0,8).map(e=>({
        complete:e.complete,lazy:e.loading==='lazy',natural_width:e.naturalWidth,natural_height:e.naturalHeight,
        source_kind:/^(https|blob|data):/.exec(e.currentSrc||e.src)?.[1]||(e.src?'other':'empty')
      }))
    }));
   }
   if(shared&&groups.length!==job.count)return fail('image_count_'+groups.length+'_of_'+job.count);
   if(!groups.length)continue;
   if(groups.length<job.count)continue;
   if(groups.length!==job.count)return fail('image_count_'+groups.length+'_of_'+job.count);
   const result=[],seen=new Set();
   for(const g of groups){
    const src=e=>e.currentSrc||e.src;
    const ready=g.items.filter(e=>e.complete&&e.naturalWidth>=96&&e.naturalHeight>=96&&/^(https:|blob:)/.test(src(e)));
    // Ignore only demonstrable placeholders or duplicate renderings of the same file.
    const options=ready;
    const unfinished=g.items.filter(e=>!ready.includes(e));
    for(const img of unfinished){
      if(job.background&&!img.complete&&img.loading==='lazy'&&/^https:/.test(src(img)))img.loading='eager';
    }
    // A broken overlay must not veto a complete image at the same coordinates.
    const distinct=new Set(g.items.map(src).filter(u=>/^https:|^blob:/.test(u)));
    if(!ready.length&&distinct.size===1){
      const match=g.items.find(e=>mapped.has(e)&&mapped.get(e)===src(e));
      if(match)options.push(match);
    }
    if(!options.length){
      pending=g.items.find(e=>/^https:/.test(src(e)))||g.items[0];
      diag={unique_source:distinct.size===1,slot:result.length+1,layers:g.items.length,ready_layers:ready.length,
       load_reason:!pending.complete?'pending':!pending.naturalWidth?'broken_or_empty':
        Math.min(pending.naturalWidth,pending.naturalHeight)<96?'small_preview':'unsupported_source'};
      return fail('images_loading');
    }
    const sources=new Set(options.map(src));
    let e=options[0];
    if(sources.size>1){
      // One rendered card may contain a data placeholder, a preview and a full asset.
      const unique=[...new Map(options.map(x=>[src(x),x])).values()];
      const high=unique.filter(x=>/^https:/.test(src(x))&&Math.max(x.naturalWidth,x.naturalHeight)>=1000);
      const h=high[0];
      if(high.length===1 && unique.every(x=>x===h||(
         Math.max(x.naturalWidth,x.naturalHeight)<=512 &&
         Math.abs(x.naturalWidth*h.naturalHeight/(x.naturalHeight*h.naturalWidth)-1)<0.02))){
        e=h;full.set(e,src(h));
      }else layered.add(e);
    }
    if([...sources].some(u=>seen.has(u)))return fail('duplicate_source');
    for(const u of sources)seen.add(u);
    result.push(e)

   }
   return result;
  }
  return fail('no_images')
 }
 async function measure(){
 const signature=arr=>arr&&arr.map(e=>e.currentSrc||e.src).join('\n');
 let imgs=find();if(!imgs&&pending)imgs=await resolvePending();let previous=signature(imgs);
 // Avoid background-tab timer throttling. Python already verifies twice.
 if(job.background&&job.index===-1){
   if(imgs)return {status:'ok',count:imgs.length};
   return {status:reason.startsWith('reply_boundary_')?'reply_boundary':reason,boundary:reason,...diag};
 }
 for(let attempt=0;attempt<24;attempt++){
   if(!job.background&&pending&&same()&&pending.isConnected&&(lastMove!==diag.position||attempt%6===0)){
     lastMove=diag.position;
     if(pending.loading==='lazy')pending.loading='eager';
     pending.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});
   }
   if(attempt>=9&&!pending&&!imgs)return {status:reason.startsWith('reply_boundary_')?'reply_boundary':reason,boundary:reason,...diag};
   await new Promise(resolve=>setTimeout(resolve,300));
   const next=find();
   if(next&&imgs&&signature(next)===previous&&next.every((e,i)=>e===imgs[i])){imgs=next;break}
   imgs=next;previous=signature(next);
   if(attempt===23)return {status:imgs?'unstable_images':reason,diagnostic:diag};
 }
 if(!imgs)return {status:reason.startsWith('reply_boundary_')?'reply_boundary':reason,boundary:reason,...diag};
 if(job.index===-1)return {status:'ok',count:imgs.length};
 const i=job.index,el=imgs[i];
 if(!el)return {status:'no_image'};
 if(!job.background)el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});
 await new Promise(r=>setTimeout(r,400));
 if(find()?.[i]!==el||(!mapped.has(el)&&(!el.complete||!el.naturalWidth)))return {status:'not_ready'};
 const rect=el.getBoundingClientRect(),src=el.currentSrc||el.src;
 const result={status:'ok',count:imgs.length,rect:[rect.left,rect.top,rect.right,rect.bottom],vw:innerWidth,vh:innerHeight,dpr:devicePixelRatio};
 if(layered.has(el))return {...result,reason:'ambiguous_layers',card_only:true};
 const selected=full.get(el);
 const raw=selected||await lookup(src);
 if(selected)evidence.method='unique_full_layer';
 if(!raw||!/^https:\/\/([a-z0-9-]+\.)*(doubao\.com|byteimg\.com|bytedance\.com|volces\.com|ibytedtos\.com|bytedance\.net|doubao\.cn|bytecdn\.cn)\//i.test(raw))return {...result,reason:'original_missing'};
 if(raw){
  try{
   const resp=await fetch(raw,{signal:AbortSignal.timeout(6500),credentials:'same-origin'});
   evidence.http_status=resp.status;evidence.resource_type=/^image\/(png|jpeg|webp)/i.exec(resp.headers.get("content-type")||"")?.[1]||"other";
   if(resp.ok&&/^image\/(jpeg|png|webp)\b/i.test(resp.headers.get('content-type')||'')){
    const blob=await resp.blob();evidence.resource_bytes=blob.size;
    if(selected){
      const bitmap=await createImageBitmap(blob);
      const valid=bitmap.width===el.naturalWidth&&bitmap.height===el.naturalHeight;
      bitmap.close();
      if(!valid)return {...result,reason:'dimension_mismatch'};
     }
     if(blob.size<12582912){
     const uri=await new Promise((res,rej)=>{const f=new FileReader();f.onload=()=>res(f.result);f.onerror=rej;f.readAsDataURL(blob)});
     if(find()?.[i]!==el||layered.has(el)||full.get(el)!==selected||(el.currentSrc||el.src)!==src)return {status:'changed'};
     result.bytes=uri.split(',')[1];
    }
   }
  }catch(err){evidence.fetch_error=err.name;result.reason='fetch_failed'}
 }
 if(!same()||find()?.[i]!==el||layered.has(el)||full.get(el)!==selected||(el.currentSrc||el.src)!==src)return {status:'changed'};
 const r=el.getBoundingClientRect();result.rect=[r.left,r.top,r.right,r.bottom];
 if(!result.bytes&&!result.reason)result.reason='resource_unavailable';
 return result;
 }
 const measured=await measure();return {...evidence,...measured};
}
async function processImages(client,job){
 if(!/^\d{8,30}$/.test(job.cid)||!/^[a-f0-9]{20}$/.test(job.token)||!Number.isInteger(job.count)||job.count<1||job.count>20)return;
 const tabs=(await chrome.tabs.query(job.background?{}:{active:true})).filter(t=>canonicalDoubao(t.url)===job.url);
 const base={reader:'original-5',layout_reader:'interval-159',extension_version:chrome.runtime.getManifest().version,tab_count:tabs.length,client_id:client,job_id:job.job_id};
 if(tabs.length!==1)return post('/result',{...base,status:'ambiguous'});
 const rows=await chrome.scripting.executeScript({target:{tabId:tabs[0].id,frameIds:[0]},func:imageTurn,args:[job]});
 const data=rows[0]?.result||{status:'error'};
 const cur=await chrome.tabs.get(tabs[0].id);
 if((!job.background&&!cur.active)||cur.pendingUrl||cur.windowId!==tabs[0].windowId||canonicalDoubao(cur.url)!==job.url)return post('/result',{...base,status:'changed'});
 const bytes=data.bytes||'';delete data.bytes;
 for(let i=0;i<bytes.length;i+=120000)await post('/progress',{...base,offset:i,chunk:bytes.slice(i,i+120000)});
 await post('/result',{...base,...data,size:bytes.length,token:job.token,cid:job.cid,index:job.index});
}
