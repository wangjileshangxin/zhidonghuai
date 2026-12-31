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
 let reason='no_images';
 function fail(s){reason=s;return null}
 function find(){
  pending=null;diag={};layered=new Set();
  if(!same())return fail('chat_not_visible');
  const marks=[...document.querySelectorAll('p,span,div,li,code,strong')].filter(e=>!e.closest(excluded)&&e.children.length<16&&e.getClientRects().length&&e.textContent.length<180&&(clean(e.textContent)===marker||(!e.querySelector('img')&&clean(e.innerText||'').endsWith(marker)&&!e.innerText.includes('本批图号'))));
  const leaves=marks.filter(e=>!marks.some(m=>m!==e&&e.contains(m)));
  if(leaves.length!==1)return fail(leaves.length?'duplicate_marker':'marker_not_loaded');
  const m=leaves[0];
  for(let p=m.parentElement;p&&p!==document.body;p=p.parentElement){
   const txt=clean(p.innerText||'');
   if(p.querySelector('[contenteditable=true],textarea,[data-testid="attachment-image-card"],[data-message-author-role=user]')||
      p.querySelectorAll('[data-testid="message_action_copy"]').length>1||
      (txt.match(/本批完成[:：][0-9a-f]{20}/ig)||[]).length!==1||/本批图号[:：][0-9a-f]{20}/i.test(txt))return fail('reply_boundary');
   const groups=[];
   for(const e of p.querySelectorAll('img')){
    const r=e.getBoundingClientRect();
    if(r.width<96||r.height<96||e.closest('[role=button][aria-label="avatar"]')||!painted(e,p))continue;
    if(!(e.compareDocumentPosition(m)&4))return fail('image_after_marker');
    let g=groups.find(g=>['left','top','width','height'].every(k=>Math.abs(g.r[k]-r[k])<3));
    if(!g){g={r,items:[]};groups.push(g)}
    g.items.push(e)
   }
   if(!groups.length)continue;
   if(groups.length<job.count)continue;
   if(groups.length!==job.count)return fail('image_count_'+groups.length+'_of_'+job.count);
   const result=[],seen=new Set();
   for(const g of groups){
    const src=e=>e.currentSrc||e.src;
    const ready=g.items.filter(e=>e.complete&&e.naturalWidth>=96&&e.naturalHeight>=96&&/^(https:|blob:)/.test(src(e)));
    const options=ready;
    // Never substitute the back layer while another layer is still loading.
    if(options.length!==g.items.length){
      pending=g.items.find(e=>!options.includes(e));
      diag={position:result.length+1,total:groups.length};
      return fail('images_loading');
    }
    const sources=new Set(options.map(src));
    const e=options[0];
    if(sources.size>1){
      // Use this card only as a position for the site's own original-file action.
      // Never fetch an arbitrary URL from a stack of overlapping layers.
      layered.add(e);
    }
    if([...sources].some(u=>seen.has(u)))return fail('duplicate_source');
    for(const u of sources)seen.add(u);
    result.push(e)

   }
   return result;
  }
  return fail('no_images')
 }
 const signature=arr=>arr&&arr.map(e=>e.currentSrc||e.src).join('\n');
 let imgs=find(),previous=signature(imgs);
 for(let attempt=0;attempt<24;attempt++){
   if(!job.background&&pending&&same()&&pending.isConnected&&(lastMove!==diag.position||attempt%6===0)){
     lastMove=diag.position;
     if(pending.loading==='lazy')pending.loading='eager';
     pending.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});
   }
   if(attempt>=9&&!pending&&!imgs)return {status:reason};
   await new Promise(resolve=>setTimeout(resolve,300));
   const next=find();
   if(next&&imgs&&signature(next)===previous&&next.every((e,i)=>e===imgs[i])){imgs=next;break}
   imgs=next;previous=signature(next);
   if(attempt===23)return {status:imgs?'unstable_images':reason,diagnostic:diag};
 }
 if(!imgs)return {status:reason};
 if(job.index===-1)return {status:'ok',count:imgs.length};
 const i=job.index,el=imgs[i];
 if(!el)return {status:'no_image'};
 if(!job.background)el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});
 await new Promise(r=>setTimeout(r,400));
 if(find()?.[i]!==el||!el.complete||!el.naturalWidth)return {status:'not_ready'};
 const rect=el.getBoundingClientRect(),src=el.currentSrc||el.src;
 const result={status:'ok',count:imgs.length,rect:[rect.left,rect.top,rect.right,rect.bottom],vw:innerWidth,vh:innerHeight,dpr:devicePixelRatio};
 if(layered.has(el))return {...result,reason:'ambiguous_layers',card_only:true};
 const raw=await new Promise(resolve=>{
  const id=crypto.randomUUID();
  function end(url){clearTimeout(t);removeEventListener('message',on);resolve(url)}
  function on(e){if(e.source===window&&e.origin===location.origin&&e.data?.type==='zy:found'&&e.data.id===id)end(e.data.url)}
  const t=setTimeout(()=>end(null),1800);
  addEventListener('message',on);window.postMessage({type:'zy:lookup',id,src},location.origin);
 });
 if(!raw||!/^https:\/\/([a-z0-9-]+\.)*(doubao\.com|byteimg\.com|bytedance\.com|volces\.com|ibytedtos\.com|bytedance\.net|doubao\.cn|bytecdn\.cn)\//i.test(raw))return {...result,reason:'original_missing'};
 if(raw){
  try{
   const resp=await fetch(raw,{signal:AbortSignal.timeout(6500),credentials:'same-origin'});
   if(resp.ok&&/^image\/(jpeg|png|webp)\b/i.test(resp.headers.get('content-type')||'')){
    const blob=await resp.blob();
    if(blob.size<12582912){
     const uri=await new Promise((res,rej)=>{const f=new FileReader();f.onload=()=>res(f.result);f.onerror=rej;f.readAsDataURL(blob)});
     if(find()?.[i]!==el||layered.has(el)||(el.currentSrc||el.src)!==src)return {status:'changed'};
     result.bytes=uri.split(',')[1];
    }
   }
  }catch{result.reason='fetch_failed'}
 }
 if(!same()||find()?.[i]!==el||layered.has(el)||(el.currentSrc||el.src)!==src)return {status:'changed'};
 const r=el.getBoundingClientRect();result.rect=[r.left,r.top,r.right,r.bottom];
 if(!result.bytes&&!result.reason)result.reason='resource_unavailable';
 return result;
}
async function processImages(client,job){
 if(!/^\d{8,30}$/.test(job.cid)||!/^[a-f0-9]{20}$/.test(job.token)||!Number.isInteger(job.count)||job.count<1||job.count>20)return;
 const tabs=(await chrome.tabs.query(job.background?{}:{active:true})).filter(t=>canonicalDoubao(t.url)===job.url);
 const base={reader:'original-5',client_id:client,job_id:job.job_id};
 if(tabs.length!==1)return post('/result',{...base,status:'ambiguous'});
 const rows=await chrome.scripting.executeScript({target:{tabId:tabs[0].id,frameIds:[0]},func:imageTurn,args:[job]});
 const data=rows[0]?.result||{status:'error'};
 const cur=await chrome.tabs.get(tabs[0].id);
 if((!job.background&&!cur.active)||cur.pendingUrl||cur.windowId!==tabs[0].windowId||canonicalDoubao(cur.url)!==job.url)return post('/result',{...base,status:'changed'});
 const bytes=data.bytes||'';delete data.bytes;
 for(let i=0;i<bytes.length;i+=120000)await post('/progress',{...base,offset:i,chunk:bytes.slice(i,i+120000)});
 await post('/result',{...base,...data,size:bytes.length,token:job.token,cid:job.cid,index:job.index});
}
