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
    replaceChildren(){}, append(){}, querySelectorAll(){return []}});
  return elements.get(id);
};
const context = vm.createContext({console, Date, JSON, Number, Set,
  sessionStorage:{getItem(){return 'test-session'},setItem(){}},
  document:{getElementById:element,createElement:()=>element('temporary')},
  setTimeout(){}, fetch:async(path, options)=>{
    requests.push([path,options?.body && JSON.parse(options.body)]);
    return {ok:true,json:async()=>path==='/api/session'?{session_id:'new-session'}:
      path==='/api/identity'?{ok:true}:{session_id:'test-session',actor:'',identity_source:'speaker',
        busy:false,voice:{active:false,phase:'off'},turns:[],events:[],service_ready:true}};
  }});
(async()=>{
  vm.runInContext(script,context);
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(element('identityStatus').textContent,'目前：聲紋身分');
  element('identityBypass').checked=true;
  element('bypassActor').value='U_A';
  await element('applyIdentity').onclick();
  const body=requests.find(([path])=>path==='/api/identity')[1];
  assert.equal(body.bypass_speaker_identity,true);
  assert.equal(body.user_id,'U_A');
  element('actor').value='U_B';
  await element('actor').onchange();
  assert.equal(requests.find(([path])=>path==='/api/session')[1].user_id,'U_B');
  console.log('PASS identity UI rendering, override handler, actor selection starts new session');
})().catch(error=>{console.error(error);process.exitCode=1});
