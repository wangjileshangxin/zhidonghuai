// Offline DOM + extension API checks: exactly one visible editor, exact tab,
// focus, no history, no browser activation or clicking.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const worker=fs.readFileSync(path.join(__dirname,'amazon_dom_extension','worker.js'),'utf8');
const url='https://doubao.com/chat/38459492191987714';
const job={kind:'doubao_draft',job_id:'a'.repeat(32),url};
const client='b'.repeat(32);
function editor(text,opts={}){
  const e={isConnected:true,tagName:'DIV',isContentEditable:true,nodeType:1,innerText:text,
    getAttribute:()=>null,getBoundingClientRect:()=>({width:800,height:30,bottom:900,top:870,left:550,right:1350}),
    getClientRects:()=>[{}],contains:x=>x===e,querySelector:()=>null,...opts};
  return e;
}
function context(nodes,{focused=true,tabURL=url,active=true,otherTabs=[],afterURL=tabURL}={}){
  const result=[],calls=[];
  const tab={id:5,url:tabURL,active};
  const event={addListener(){}};
  const c=vm.createContext({URL,location:{href:tabURL},innerHeight:1000,innerWidth:1800,
    document:{querySelectorAll:sel=>{assert.equal(sel,'textarea,[contenteditable="true"],[contenteditable="plaintext-only"]');return nodes;},activeElement:nodes[0],hasFocus:()=>focused},
    getComputedStyle:e=>({display:e.hidden?'none':'block',visibility:'visible'}),
    chrome:{tabs:{query:async()=>[tab,...otherTabs],get:async()=>({...tab,url:afterURL}),create:async()=>{throw Error('no new tab')},update:async()=>{throw Error('no tab switching')}},
      scripting:{executeScript:async({target,func})=>{calls.push(target.tabId);return [{frameId:0,result:func()}]}},
      alarms:{get:async()=>({}),create(){},onAlarm:event},runtime:{onInstalled:event,onStartup:event,onMessage:event},action:{onClicked:event}},
    importScripts(){},BRIDGE_KEY:'test',AbortSignal,
    fetch:async(u,o)=>{result.push(JSON.parse(o.body));return {ok:true,json:async()=>({accepted:true})}}});
  vm.runInContext(worker,c);
  return {read:()=>c.extractDoubaoDraft(),run:()=>c.processDraftJob(client,job),result,calls,canonical:c.canonicalDoubao};
}
(async()=>{
  let c=context([editor('Title: A')]);assert.equal(c.read().text,'Title: A');
  await c.run();assert.equal(c.result[0].status,'ok');assert.equal(c.result[0].text,'Title: A');
  assert.equal(c.canonical('https://www.doubao.com/chat/38459492191987714'),url);
  assert.equal(c.canonical(url+'?wrong'),null);
  assert.equal(c.canonical('https://doubao.com/chat/local_1234'),null);
  for(const [nodes,opts,status] of [
    [[],{},'waiting_editor'],
    [[editor('draft'),editor('other')],{},'ambiguous_editor'],
    [[editor('draft')],{focused:false},'not_focused'],
    [[editor('draft',{querySelector:()=>({})})],{},'editor_attachment'],
    [[editor('draft',{hidden:true})],{},'waiting_editor'],
    [[editor('draft')],{tabURL:'https://doubao.com/chat/38461098374282242'},'waiting_active_tab'],
    [[editor('draft')],{active:false},'waiting_active_tab'],
    [[editor('draft')],{otherTabs:[{id:6,url,active:true}]},'ambiguous_tab'],
    [[editor('draft')],{afterURL:'https://doubao.com/chat/38461098374282242'},'page_changed']
  ]) {
    c=context(nodes,opts);await c.run();assert.equal(c.result[0].status,status);assert.equal(c.result[0].text,undefined);
  }
  c=context([editor('irrelevant',{tagName:'TEXTAREA',value:'actual'})]);assert.equal(c.read().text,'actual');
  console.log('PASS: single focused editor, text-only, exact current tab, no new tab or navigation, rejection of ambiguous/hidden/changed pages.');
})().catch(e=>{console.error(e);process.exitCode=1});
