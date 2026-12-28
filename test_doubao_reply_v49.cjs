const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const worker=fs.readFileSync(path.join(__dirname,'amazon_dom_extension','worker.js'),'utf8');
const pid='986682379',token='2c7595ddd1614b268aabbd3d3cab47d4',other='a'.repeat(32),url='https://doubao.com/chat/38459492191987714';
const start=t=>'文案开始： '+pid+' '+t,end=t=>'文案结束： '+pid+' '+t;
class Text{
 constructor(s){this.nodeType=3;this.nodeValue=s;this.textContent=s;}
}
class Element{
 constructor(tag,kids=[],attrs={}){
  this.nodeType=1;this.tagName=tag.toUpperCase();this.attrs=attrs;this.isConnected=true;this.isContentEditable=attrs.contenteditable==='true';this.hidden=!!attrs.hidden;
  this.childNodes=kids.map(x=>typeof x==='string'?new Text(x):x);this.children=this.childNodes.filter(n=>n.nodeType===1);
  for(const c of this.childNodes)c.parentElement=this;
 }
 get textContent(){return this.childNodes.map(x=>x.textContent||'').join('');}
 get innerText(){return this.textContent;}
 getAttribute(k){return this.attrs[k]??null;}
 hasAttribute(k){return k in this.attrs;}
 getClientRects(){return this.hidden?[]:[{}];}
 closest(q){let p=this;while(p){if(['NAV','ASIDE','TEXTAREA'].includes(p.tagName)||p.isContentEditable)return p;p=p.parentElement;}return null;}
}
const el=(tag,...kids)=>new Element(tag,kids);
const p=s=>el('p',s);
const answer=(t,desc='Replacement seal.')=>el('div',p(start(t)),p('Short Title: Oil Seal'),p('Long Title: Oil Seal Replacement Part'),p('Five Bullet Points:'),
 el('ol',...['Size: 25x52x9.5','Type: Oil seal','Design: Shaft seal','Use: Replacement','Fit: Check dimensions'].map(s=>el('li',p(s)))),
 p('Product Description: '+desc),p(end(t)));
const skeleton=el('div',p(start(token)),p('Short Title:'),p('Long Title:'),p('Five Bullet Points:'),p('Product Description:'),p(end(token)));
function context(nodes,{tabs=null,afterURL=url,stop=false}={}){
 const body=el('body',...nodes);
 let texts=[];function traverse(n){if(n.nodeType===3)texts.push(n);else n.childNodes.forEach(traverse);}traverse(body);
 const doc={body,documentElement:{},createTreeWalker(){let i=0;return {nextNode:()=>texts[i++]||null}},querySelectorAll(){return stop?[new Element('button',['停止生成'])]:[]}};
 const calls=[],results=[],event={addListener(){}};
 const c=vm.createContext({document:doc,NodeFilter:{SHOW_TEXT:4},location:{href:url},URL,
  getComputedStyle(e){return {display:e.tagName==='SPAN'?'inline':'block',visibility:e.hidden?'hidden':'visible'}},
  chrome:{tabs:{query:async()=>tabs||[{id:12,url,active:false}],get:async()=>({id:12,url:afterURL,active:false}),create:async()=>{throw Error('new tab')},update:async()=>{throw Error('activate')}},
   scripting:{executeScript:async({target,func,args})=>{calls.push(target.tabId);return [{frameId:0,result:func(...args)}]}},
   alarms:{get:async()=>({}),create(){},onAlarm:event},runtime:{onInstalled:event,onStartup:event,onMessage:event},action:{onClicked:event}},
  importScripts(){},BRIDGE_KEY:'test',AbortSignal,fetch:async(u,o)=>{results.push(JSON.parse(o.body));return {ok:true,json:async()=>({accepted:true})}}});
 vm.runInContext(worker,c);
 return {extract:()=>c.extractDoubaoReply(pid,token),process:()=>c.processReplyJob('b'.repeat(32),{url,job_id:'a'.repeat(32),product_id:pid,task_token:token}),calls,results};
}
(async()=>{
 let c=context([answer(other),skeleton,answer(token)]);
 let r=c.extract();assert.equal(r.status,'ok');assert.match(r.text,/1\. Size: 25x52x9\.5/);assert.match(r.text,/5\. Fit: Check dimensions/);assert(!r.text.includes(other));assert(r.text.includes('Product Description: Replacement seal.'));
 await c.process();assert.equal(c.results[0].status,'ok');assert.deepEqual(c.calls,[12]);
 assert.equal(context([answer(other),skeleton]).extract().status,'waiting_reply');
 assert.equal(context([answer(token),answer(token,'Different seal.')]).extract().status,'ambiguous_reply');
 assert.equal(context([answer(token)],{stop:true}).extract().status,'generating');
 c=context([answer(token)],{tabs:[{id:1,url},{id:2,url}]});await c.process();assert.equal(c.results[0].status,'ambiguous_tab');assert.equal(c.calls.length,0);
 c=context([answer(token)],{afterURL:'https://doubao.com/chat/38461098374282242'});await c.process();assert.equal(c.results[0].status,'page_changed');
 console.log('PASS: exact reply marker, prompt skeleton ignored, ordered-list numbering, no foreground or new tab, generation/ambiguity rejection.');
})().catch(e=>{console.error(e);process.exitCode=1});
