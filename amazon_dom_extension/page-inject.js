// MAIN world. Keep only image associations, never pass response bodies to the extension.
(()=>{
 if(window.__zyOriginalV1)return;
 const cache=new Map(), aliases=new Map();
 const safe=s=>{try{const u=new URL(s);return u.protocol==='https:'&&!u.username&&!u.password&&/(^|\.)(doubao\.com|byteimg\.com|bytedance\.com|volces\.com|ibytedtos\.com|bytedance\.net|doubao\.cn|bytecdn\.cn)$/i.test(u.hostname)?u.href:null}catch{return null}};
 function key(s){try{return new URL(s).pathname.split('~')[0]}catch{return ''}}
 function index(obj){
  const raw=safe(obj.image_ori_raw?.url)||safe(obj.image_raw?.url);
  if(!raw)return;
  for(const [name,v] of Object.entries(obj)){
   if(!/image|thumb|preview|url|cover/i.test(name))continue;
   const url=safe(v?.url||v);if(!url)continue;
   cache.set(url,raw);
   const k=key(url);
   if(k.length>12)aliases.set(k,aliases.has(k)&&key(aliases.get(k))!==key(raw)?null:raw);
  }
  for(const map of [cache,aliases])while(map.size>500)map.delete(map.keys().next().value);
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
 function resolve(el){
  const src=el.currentSrc||el.src,raw=cache.get(src)||aliases.get(key(src));
  if(raw)return {url:raw,source:'接口原图'};
  for(let n=el,i=0;n&&i<6;i++,n=n.parentElement){
   if(n!==el&&n.querySelectorAll('img').length>1)break;
   for(const k of Object.keys(n).filter(k=>/^__react(Props|Fiber)/.test(k))){
    const p=n[k]?.memoizedProps||n[k];
    for(const r of [p?.realImageInfo,p?.image?.realImageInfo,p?.data?.realImageInfo]){
     const url=safe(r?.image_ori_raw?.url||r?.image_raw?.url||r?.downloadUrl||r?.url||r?.src);
     if(url&&url!==src)return {url,source:'组件原图'};
    }
   }
  }
  return {source:'缩略图'};
 }
 window.__zyOriginalV1=resolve;
 window.addEventListener('message',e=>{
  if(e.source!==window||e.origin!==location.origin||e.data?.type!=='zy:lookup')return;
  const el=[...document.images].find(i=>(i.currentSrc||i.src)===e.data.src);
  const result=el?resolve(el):{};
  window.postMessage({type:'zy:found',id:e.data.id,...result},location.origin)
 });
})();
