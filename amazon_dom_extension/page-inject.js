// MAIN world. Keep only image associations, never pass response bodies to the extension.
(()=>{
 if(window.__zyOriginalV1)return;
 const cache=new Map();
 const safe=s=>{try{const u=new URL(s);return u.protocol==='https:'&&!u.username&&!u.password&&/(^|\.)(doubao\.com|byteimg\.com|bytedance\.com|volces\.com|ibytedtos\.com|bytedance\.net|doubao\.cn|bytecdn\.cn)$/i.test(u.hostname)?u.href:null}catch{return null}};
 // Associate exact URLs only within one image record. Never pair by response order.
 function field(obj){
   const ori=safe(obj?.image_ori_raw?.url);
   const raw=safe(obj?.image_raw?.url);
   return ori?{url:ori,field:'image_ori_raw',rank:2}:raw?{url:raw,field:'image_raw',rank:1}:null;
 }
 function index(obj){
   const entry=field(obj);if(!entry)return;
   for(const [name,v] of Object.entries(obj)){
     if(!/image|thumb|preview|url|cover/i.test(name))continue;
     const src=safe(v?.url||v);if(!src)continue;
     const prev=cache.get(src);
     if(!prev||prev.rank<entry.rank)cache.set(src,entry);
     else if(prev.rank===entry.rank&&prev.url!==entry.url)
       cache.set(src,{rank:entry.rank,conflict:true});
   }
   while(cache.size>1000)cache.delete(cache.keys().next().value);
 }
 function walk(o,d=0){
  if(d>18)return;
  if(typeof o==='string'&&o.length<2000000&&/^[{[]/.test(o)&&o.includes('image_')){try{walk(JSON.parse(o),d+1)}catch{}return}
  if(!o||typeof o!=='object')return;
  if(o.image_ori_raw||o.image_raw)index(o);
  for(const v of Object.values(o))walk(v,d+1);
 }
 function parse(s){try{walk(JSON.parse(s.replace(/^data:\s*/,'')))}catch{}}
 async function tap(r){
  if(!r.url||!/(^|\.)doubao\.com$/.test(new URL(r.url).hostname))return;
  const type=r.headers.get('content-type')||'';
  if(!/json|event-stream|ndjson/i.test(type))return;
  const rd=r.clone().body.getReader(),dec=new TextDecoder();let buf='';
  while(true){
   const {done,value}=await rd.read();buf+=dec.decode(value,{stream:!done});
   if(buf.length>8000000){rd.cancel();return}
   if(/event-stream|ndjson/.test(type)){const lines=buf.split('\n');buf=lines.pop();lines.forEach(parse)}
   if(done){parse(buf);return}
  }
 }
 const original=window.fetch;
 window.fetch=function(...args){const p=original.apply(this,args);p.then(tap).catch(()=>{});return p};
 const send=XMLHttpRequest.prototype.send;
 XMLHttpRequest.prototype.send=function(...args){
  this.addEventListener('load',()=>{try{
   if(!/(^|\.)doubao\.com$/.test(new URL(this.responseURL).hostname))return;
   if(this.responseType==='json')walk(this.response);
   else if(!this.responseType||this.responseType==='text')parse(this.responseText)
  }catch{}},{once:true});return send.apply(this,args)
 };
 function resolve(srcs){
   const choices=[];
   for(const src of srcs){
     const record=cache.get(src);
     if(record)choices.push({...record,via:'api'});
     const matches=[...document.images].filter(el=>(el.currentSrc||el.src)===src);
     if(matches.length!==1)continue;
     const el=matches[0];
     for(let n=el,i=0;n&&i<6;i++,n=n.parentElement){
       if(n!==el&&n.querySelectorAll('img').length>1)break;
       for(const k of Object.keys(n).filter(k=>/^__react(Props|Fiber)/.test(k))){
         const p=n[k]?.memoizedProps||n[k];
         for(const obj of [p?.realImageInfo,p?.image?.realImageInfo,p?.data?.realImageInfo]){
           const hit=field(obj);if(hit)choices.push({...hit,via:'component'});
         }
       }
     }
   }
   choices.sort((a,b)=>b.rank-a.rank);
   const best=choices[0];if(!best)return {method:'missing'};
   if(choices.some(x=>x.rank===best.rank&&(x.conflict||x.url!==best.url)))return {method:'conflict'};
   return {url:best.url,method:best.via+'_'+best.field};
 }
 window.__zyOriginalV1=el=>resolve([el.currentSrc||el.src]);
 window.addEventListener('message',e=>{
   if(e.source!==window||e.origin!==location.origin||e.data?.type!=='zy:lookup')return;
   const {id,srcs}=e.data;
   if(!Array.isArray(srcs)||!srcs.length||srcs.length>16)return;
   const result=resolve(srcs);
   window.postMessage({type:'zy:found',id,...result},location.origin);
 });
})();
