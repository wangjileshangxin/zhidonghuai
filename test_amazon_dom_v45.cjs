// Offline mock DOM + extension API regression. No live pages, network or browser.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const url='https://amazon.com/dp/B0HRFQF5V3';
const job={job_id:'1'.repeat(32),url},client='2'.repeat(32);
const worker=fs.readFileSync(path.join(__dirname,'amazon_dom_extension','worker.js'),'utf8');
class Element {
  constructor(tag,id,text='',opts={}){
    Object.assign(this,{tag,id,innerText:text,hidden:false,main:false,children:[],parentElement:null,nodeType:1,isConnected:true},opts);
    for(const c of this.children)c.parentElement=this;
  }
  getAttribute(){return null;}
  getClientRects(){return this.hidden?[]:[{}];}
  closest(q){if(q==='ul')return this.tag==='ul'?this:this.parentElement?.closest(q)||null;return this.main||this.parentElement?.closest(q)?this:null;}
  querySelectorAll(q){
    if(q===':scope > ul')return this.children.filter(x=>x.tag==='ul');
    if(q===':scope > li')return this.children.filter(x=>x.tag==='li');
    if(q===':scope > span.a-list-item')return this.children.filter(x=>x.tag==='span');
    if(q==='ul')return this.children.flatMap(x=>[...(x.tag==='ul'?[x]:[]),...x.querySelectorAll(q)]);
    return [];
  }
  querySelector(q){return this.querySelectorAll(q)[0]||null;}
}
const title=(t,opts={})=>new Element('span','productTitle',t,opts);
const feature=(texts,opts={})=>new Element('div','feature-bullets','',{...opts,children:[new Element('ul','', '',{children:texts.map(t=>new Element('li','','',{children:[new Element('span','',t)]}))})]});
const desc=(t,opts={})=>new Element('div','productDescription',t,opts);
function context({nodes=[],existing=true,challenge=false,ready='complete'}={}){
  const calls=[],state={},results=[],progress=[];
  const doc={title:challenge?'Robot Check':'Product page',readyState:ready,querySelectorAll(sel){return nodes.filter(x=>'#'+x.id===sel);}};
  const noopEvent={addListener(){}};
  let current=existing?{id:77,url,status:'complete',active:false}:null,time=100000;
  const chrome={
    storage:{session:{get:async k=>({[k]:state[k]}),set:async v=>Object.assign(state,structuredClone(v)),remove:async k=>delete state[k]}},
    tabs:{query:async()=>current?[current]:[],get:async()=>current,create:async opts=>{calls.push(['create',opts]);current={id:77,url:opts.url,status:'complete',active:opts.active};return current;},
    update:async()=>{throw Error('must not activate tab')},remove:async id=>calls.push(['remove',id])},
    windows:{update:async()=>{throw Error('must not focus window')}},
    scripting:{executeScript:async({func})=>[{frameId:0,result:func()}]},
    alarms:{get:async()=>({}),create(){},onAlarm:noopEvent},runtime:{onInstalled:noopEvent,onStartup:noopEvent,onMessage:noopEvent},action:{onClicked:noopEvent}
  };
  const c=vm.createContext({chrome,URL,structuredClone,Date:{now:()=>time},location:{href:url},document:doc,
      getComputedStyle:e=>({display:e.hidden?'none':'block',visibility:'visible'}),
      importScripts(){},AMAZON_HOSTS:['amazon.com','www.amazon.com'],BRIDGE_KEY:'test',AbortSignal,
      fetch:async(u,o)=>{const data=JSON.parse(o.body);if(u.endsWith('/result'))results.push(data);if(u.endsWith('/progress'))progress.push(data);return {ok:true,json:async()=>({accepted:true})}}});
  vm.runInContext(worker,c);
  return {read:()=>JSON.parse(JSON.stringify(c.extractAmazonDOM())),process:()=>c.processJob(client,job),
    advance:n=>{time+=n;},calls,results,progress,setURL:newUrl=>{current.url=newUrl;}};
}
async function run(){
  const t=title('TF229C Thermal Cutoff',{main:true}),b=feature(['Model G4A01229C','Thermal cutoff component']),d=desc('Reference Number:\nG4A01229C');
  let r=context({nodes:[t,title('TF229C',{main:false}),b,d]}).read();
  assert.equal(r.source.title,t.innerText);assert.equal(r.raw_counts.title,2);assert.equal(r.counts.title,1);assert.equal(r.available_sections,3);
  r=context({nodes:[t,title('old hidden title',{hidden:true}),b,d]}).read();assert.equal(r.source.title,t.innerText);
  r=context({nodes:[title('identical title'),title('identical title')]}).read();assert.equal(r.source.title,'identical title');
  r=context({nodes:[t,title('Different product title',{main:true}),b,d]}).read();assert.equal(r.source.title,'');assert.equal(r.available_sections,2);assert.equal(r.field_status.title,'ambiguous_omitted');
  r=context({nodes:[t,feature(['different']),b,d,desc('conflict')]}).read();assert.equal(r.available_sections,1);assert.equal(r.field_status.bullets,'ambiguous_omitted');
  r=context({nodes:[t,feature(['duplicate']),feature(['duplicate'])]}).read();assert.deepEqual(r.source.bullets,['duplicate']);
  for(let mask=0;mask<8;mask++){
    const nodes=[t,b,d].filter((_,i)=>mask&(1<<i));
    const doc=context({nodes}).read();
    assert.equal(doc.available_sections,nodes.length);
    assert.equal(doc.status,nodes.length?'extracted':'waiting_any_field');
  }
  assert.equal(context({nodes:[t,b,d],challenge:true}).read().status,'blocked_page');
  let c=context({nodes:[t,b,d],existing:false});await c.process();assert.equal(c.results.length,0);
  assert.equal(c.calls[0][0],'create');assert.equal(c.calls[0][1].active,false);
  c.advance(1500);await c.process();assert.equal(c.results.length,1);assert.equal(c.results[0].background_only,true);assert.equal(c.calls[1][0],'remove');
  c=context({nodes:[b],existing:true});await c.process();c.advance(1500);await c.process();assert.equal(c.results.length,0);
  c.advance(4500);await c.process();assert.equal(c.results.length,1);assert.equal(c.results[0].source.title,'');assert.equal(c.calls.length,0);
  c=context({nodes:[]});await c.process();c.advance(10000);await c.process();assert.equal(c.results.length,0);
  c=context({nodes:[d]});await c.process();c.setURL('https://amazon.com/dp/B000000000');c.advance(6500);await c.process();assert.equal(c.results[0].status,'error');
  console.log('PASS: DOM duplicate title, seven nonempty combinations, zero fields, challenge, background creation/reuse, stable wait and ASIN rejection.');
}
run().catch(e=>{console.error(e);process.exitCode=1});
