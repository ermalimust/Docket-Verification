// A deliberately non-progressing schedule, with real loopback voters.
// Restart the responsive cohort before restoring prepare delivery.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {setTimeout as wait} from 'node:timers/promises';
import {fileURLToPath} from 'node:url';
import {gzipSync} from 'node:zlib';
import {once} from 'node:events';
import {authorizationHash,createGenesis,currentProposer,generateSigningIdentity}
  from './experiments/code/reference_model/reference_model.mjs';
import {controlRequestHeaders,createControlToken,replicaEnvironment}
  from './experiments/runners/control_auth.mjs';
import {provision,checkFlight} from './experiments/code/bft_prototype/flight.mjs';
const dir=path.resolve('.');
assert(/^DocketLock_/.test(path.basename(dir))&&!/onedrive/i.test(dir)&&!fs.readdirSync(dir).length);
const replica=fileURLToPath(new URL('./experiments/code/bft_prototype/replica.mjs',import.meta.url));
const read=f=>JSON.parse(fs.readFileSync(f,'utf8'));
const lines=f=>fs.readFileSync(f,'utf8').trim().split('\n').map(x=>JSON.parse(x));
const save=(p,v)=>fs.writeFileSync(p,JSON.stringify(v)+'\n',{flag:'wx',mode:0o600});
const ended=p=>p.exitCode!==null||p.signalCode!==null;
async function until(fn,label,ms=14000){
 const to=Date.now()+ms;
 while(Date.now()<to){const v=await fn();if(v)return v;await wait(15)}
 throw Error('timed out at '+label);
}
async function stop(p){
 if(ended(p))return;
 const e=once(p,'exit');p.kill('SIGKILL');await e;
}
async function trial(n,cut,rep){
 const name=[n,cut,rep].join('-'),where=path.join(dir,name);fs.mkdirSync(where);
 const f=(n-1)/3,q=2*f+1,names=Array.from({length:n},(_,i)=>'v'+(i+1));
 const credentials=names.map(k=>generateSigningIdentity(k)),issuer=generateSigningIdentity('test-issuer');
 const g=createGenesis({validators:credentials.map(({identity_id,public_key_pem})=>({identity_id,public_key_pem})),
  policyAuthorities:[{policy_id:issuer.identity_id,public_key_pem:issuer.public_key_pem}],f,q,parameters:{baseline_weight:1,weight_cap:2,g_max:2}});
 const first=names.indexOf(currentProposer(g,[]));assert(first>=0);
 const token=createControlToken()
 const peers=names.map((identity_id,i)=>({identity_id,port:21491+i}));
 const dirs=names.map(id=>path.join(where,id));
 const handles=[],all=[],journal=i=>lines(path.join(dirs[i],'decisions.ndjson'));
 const cfg=i=>path.join(where,names[i]+'.json');
 async function req(i,url,value,ok=true){
  const post=value!==undefined;
  const headers=url.startsWith('/control/')?controlRequestHeaders(token,post):(post?{'content-type':'application/json'}:{});
  const v=await fetch('http://127.0.0.1:'+peers[i].port+url,{method:post?'POST':'GET',headers,
     signal:AbortSignal.timeout(13000),body:post?JSON.stringify(value):undefined});
  if(ok)assert(v.ok,'HTTP '+v.status+' on '+i+' '+url);
  return v.json();
 }
 const order=[first,...names.map((_,i)=>i).filter(i=>i!==first)];
 const live=order.slice(0,q),locks=live.slice(0,f+1),expired=live.slice(f+1),absent=order.slice(q);
 function launch(i,gate=false){
  const env=replicaEnvironment(token);
  if(gate)env.DOCKET_DELAY_PORTS=expired.map(j=>peers[j].port).join(',');
  const args=[...(gate?['--import',new URL('./withhold.mjs',import.meta.url).href]:[]),replica,'--config',cfg(i)];
  const p=spawn(process.execPath,args,{cwd:where,env,windowsHide:true,stdio:['ignore','ignore','inherit']});
  handles[i]=p;all.push(p);return p;
 }
 async function ready(i){
  return until(async()=>{
    assert(!ended(handles[i]),'process exited '+i);
    try{const s=await req(i,'/status');return s.ready&&s.profile==='L1'&&s.identity_id===names[i]&&s.journal_height===s.height&&s.persisted_height===s.height?s:null}
    catch{return false}
  },'readiness '+i);
 }
 const drives=()=>Promise.all(live.map(i=>req(i,'/control/drive',{})));
 function snapshot(){
  return live.map(i=>{
   const a=read(path.join(dirs[i],'inflight.json'));const b=checkFlight(g,a,names[i]);
   assert(b.prepare&&b.proposal&&b.prefix.length===0&&b.height==='1');
   assert.equal(Boolean(b.timeout),expired.includes(i));assert.equal(Boolean(b.lock),locks.includes(i));
   assert.equal(journal(i).length,1);
   return a;
  });
 }
 try{
  for(const i of live){
   const c={...peers[i],peers,private_key_pem:credentials[i].private_key_pem,genesis_state:g,bind_host:'127.0.0.1',
    timeout_ms:1500,enable_timeout_recovery:true,auto_drive_until_height:null,data_dir:dirs[i],silent_heights:[]};
   save(cfg(i),c);provision(c);launch(i,true);
  }
  const init=await Promise.all(live.map(ready));assert(init.every(s=>s.height==='0'&&s.state_root===g.state_root));
  await Promise.all(live.filter(i=>i!==first).map(i=>req(i,'/control/drive',{})));
  await req(first,'/control/drive',{});
  await until(async()=>{
   const z=await Promise.all(live.map(ready));
   return z.every((s,j)=>s.height==='0'&&s.prepared_digest&&
      (locks.includes(live[j])?!!s.locked_digest:s.timeout_signed));
  },'visible split',8500);
  const before=snapshot();await Promise.all(live.map(i=>stop(handles[i])));
  for(const i of live)launch(i);
  await Promise.all(live.map(ready));assert.deepEqual(snapshot(),before);
  const start=performance.now();
  await drives();await wait(1700);await drives();await wait(1700);
  const after=snapshot(),elapsed=performance.now()-start;
  assert.deepEqual(before,after);
  const confirmed=await Promise.all(live.map(ready));
  assert(confirmed.every(s=>s.height==='0'&&s.timeout_prefix_length===0&&s.state_root===g.state_root));
  const labels=a=>a.map(i=>names[i]);
  const sent=live.map(i=>lines(path.join(dirs[i],'events.ndjson')).filter(x=>['LOCK_DURABLE','TIMEOUT_VOTE_SENT'].includes(x.type)).map(x=>x.type));
  assert(sent.every((x,j)=>x.length===1&&x[0]===(j<f+1?'LOCK_DURABLE':'TIMEOUT_VOTE_SENT')));
  return {n,rep,genesis:g,missing:labels(absent),responsive:labels(live),before,after,sent,elapsed_ms:Math.floor(elapsed),heights:confirmed.map(s=>s.height)};
 }finally{await Promise.all(all.map(stop))}
}
const cases=JSON.parse(process.argv[2]),out=[];
for(const [n,cut,rep] of cases)out.push(await trial(n,cut,rep));
fs.writeFileSync(path.join(dir,'witnesses.json.gz'),gzipSync(JSON.stringify(out)));