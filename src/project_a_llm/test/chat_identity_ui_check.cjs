// Verify real page handlers without contacting a running user's session.
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const page = fs.readFileSync(require('path').join(__dirname, '../project_a_llm/chat.html'), 'utf8');
const script = page.match(/<script>([\s\S]*?)<\/script>/)[1];
const elements = new Map();
const requests = [];
const element = id => {
  if (!elements.has(id)) elements.set(id, {value:'', checked:false, disabled:false,
    dataset:{}, textContent:'', style:{}, scrollHeight:0, scrollTop:0, clientHeight:0,
    children:[], replaceChildren(...items){this.children=items}, append(...items){this.children.push(...items)},
    querySelectorAll(){return []}});
  return elements.get(id);
};
const context = vm.createContext({console, Date, JSON, Number, Set,
  Option:function(label,value){this.label=label;this.value=value},
  sessionStorage:{getItem(){return 'test-session'},setItem(){}},
  document:{getElementById:element,createElement:()=>({children:[],append(...items){this.children.push(...items)}})},
  setTimeout(){}, fetch:async(path, options)=>{
    requests.push([path,options?.body && JSON.parse(options.body)]);
    return {ok:true,json:async()=>path==='/api/session'?{session_id:'new-session'}:
      path==='/api/voice/devices'?{devices:[{id:'',label:'預設'},{id:'wasapi:14',label:'Windows 測試麥克風'}],warnings:[]}:
      path==='/api/identity'?{ok:true}:{session_id:'test-session',actor:'',identity_source:'speaker',
        speaker_diagnostics:{status:'unknown',score:.61,threshold:.65,score_gap:.02,scores:{second:.59,first:.61}},
        busy:false,voice:{active:false,phase:'off'},turns:[],events:[],service_ready:true}};
  }});
(async()=>{
  vm.runInContext(script,context);
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(element('identityStatus').textContent,'目前：聲紋身分 · 等待有效觀測');
  assert.equal(element('voiceMic').children[1].value,'wasapi:14');
  element('voiceMic').value='wasapi:14';
  await element('voiceStart').onclick();
  assert.equal(requests.find(([path])=>path==='/api/voice')[1].microphone,'wasapi:14');
  assert.equal(element('speakerScoreRows').children[0].children[0].textContent,'first');
  assert.equal(element('speakerScores').hidden,false);
  assert(element('speakerScoreMetrics').textContent.includes('最高分低於門檻'));
  vm.runInContext("renderSpeakerScores({status:'unavailable'})",context);
  assert.equal(element('speakerScores').hidden,true);
  element('identityBypass').checked=true;
  element('bypassActor').value='U_A';
  await element('applyIdentity').onclick();
  const body=requests.find(([path])=>path==='/api/identity')[1];
  assert.equal(body.bypass_speaker_identity,true);
  assert.equal(body.user_id,'U_A');
  element('actor').value='U_B';
  await element('actor').onchange();
  assert.equal(requests.find(([path])=>path==='/api/session')[1].user_id,'U_B');
  console.log('PASS chat UI microphone selection, score ranking/expiry and identity controls');
})().catch(error=>{console.error(error);process.exitCode=1});
