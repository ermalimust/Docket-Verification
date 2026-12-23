// Real loopback peers, a controlled kill and explicit delivery of a saved
// q-signed decision to rejoin. No live service, cloud or preexisting keys.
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
const pause=fileURLToPath(new URL('./pause.mjs',import.meta.url));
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
 const target=(first+1)%n,token=createControlToken(),silent=['timeout','prefix'].includes(cut);
 const peers=names.map((identity_id,i)=>({identity_id,port:21381+i}));
 const dirs=names.map(id=>path.join(where,id));
 const handles=[],all=[],journal=i=>lines(path.join(dirs[i],'decisions.ndjson'));
 const cfg=i=>path.join(where,names[i]+'.json');
 const flight=path.join(dirs[target],'inflight.json');
 async function req(i,url,value,ok=true){
  const post=value!==undefined;
  const headers=url.startsWith('/control/')?controlRequestHeaders(token,post):(post?{'content-type':'application/json'}:{});
  const v=await fetch('http://127.0.0.1:'+peers[i].port+url,{method:post?'POST':'GET',headers,
     signal:AbortSignal.timeout(13000),body:post?JSON.stringify(value):undefined});
  if(ok)assert(v.ok,'HTTP '+v.status+' on '+i+' '+url);
  return v.json();
 }
 function launch(i,gate=false,negative=false){
  const env=replicaEnvironment(token);
  if(gate){env.DOCKET_TEST_CUT=cut;env.DOCKET_TEST_DIR=dirs[i]}
  const args=[...(gate?['--import',new URL('./pause.mjs',import.meta.url).href]:[]),replica,'--config',cfg(i)];
  const p=spawn(process.execPath,args,{cwd:where,env,windowsHide:true,stdio:['ignore','ignore',negative?'pipe':'inherit']});
  handles[i]=p;all.push(p);return p;
 }
 async function ready(i){
  return until(async()=>{
    assert(!ended(handles[i]),'process exited '+i);
    try{const s=await req(i,'/status');return s.ready&&s.profile==='L1'&&s.identity_id===names[i]&&s.journal_height===s.height&&s.persisted_height===s.height?s:null}
    catch{return false}
  },'readiness '+i);
 }
 const indices=names.map((_,i)=>i),others=indices.filter(i=>i!==target);
 let evidence;
 try{
  for(const i of indices){
   const conf={...peers[i],peers,private_key_pem:credentials[i].private_key_pem,genesis_state:g,bind_host:'127.0.0.1',
    timeout_ms:silent?1400:7000,enable_timeout_recovery:true,auto_drive_until_height:null,
    data_dir:dirs[i],silent_heights:silent&&i===first?['1']:[]};
   save(cfg(i),conf);provision(conf);launch(i,i===target);
  }
  const init=await Promise.all(indices.map(ready));
  assert(init.every(s=>s.height==='0'&&s.state_root===g.state_root));
  await Promise.all(indices.filter(i=>i!==first).map(i=>req(i,'/control/drive',{})));
  const start=req(first,'/control/drive',{}).catch(()=>null);
  await until(()=>fs.existsSync(path.join(dirs[target],'paused')),'cut '+cut);
  await stop(handles[target]);await start;
  const bytes=fs.readFileSync(flight),before=JSON.parse(bytes);
  checkFlight(g,before,names[target]);
  // A corrupted record must not admit the interrupted signer, even
  // if an independently verified checkpoint is also available.
  const failed={...before,digest:'0'.repeat(64)};
  fs.writeFileSync(flight,JSON.stringify(failed)+'\n');
  const bad=launch(target,false,true);let msg='';bad.stderr.on('data',d=>{msg+=String(d)});
  await until(()=>ended(bad),'corrupt head rejection');
  assert(bad.exitCode!==0&&/flight:/.test(msg),'wrong rejection path');
  fs.writeFileSync(flight,bytes,{flush:true});
  await until(()=>others.every(i=>journal(i).length===2),'non-target decision');
  const reference=journal(others[0])[1];
  launch(target);
  const rejoin=await ready(target);
  const live=read(flight);
  if(cut!=='handoff'){
    assert.equal(rejoin.height,'0');assert.deepEqual(live,before);
    if(cut==='commit')assert.equal(rejoin.locked_digest,reference.proposal.digest);
    if(cut==='timeout')assert(rejoin.timeout_signed);
    if(cut==='prefix')assert.equal(rejoin.timeout_prefix_length,1);
    // Retry the retained exact logical operation, then explicitly relay
    // the signed proposal and commit proof. Peers never send state images.
    if(cut!=='prefix')await req(target,'/control/drive',{});
    await req(target,'/message',reference.proposal);
    for(const vote of reference.votes){
      const x=await ready(target);if(x.height==='1')break;
      await req(target,'/message',vote);
    }
  }else{
    assert.equal(rejoin.height,'1');assert.equal(live.body.height,'2');
  }
  const s=await Promise.all(indices.map(ready));
  assert(s.every(x=>x.height==='1'&&x.state_root===reference.state_root&&x.authorization_hash===authorizationHash(g)));
  const k=names.indexOf(s[0].current_proposer);
  await Promise.all(indices.filter(i=>i!==k).map(i=>req(i,'/control/drive',{})));
  await req(k,'/control/drive',{});
  const last=await until(async()=>{const a=await Promise.all(indices.map(ready));return a.every(x=>x.height==='2')?a:null},'next decision');
  assert(last.every(x=>x.state_root===last[0].state_root&&x.authorization_hash===authorizationHash(g)));
  evidence={id:name,n,cut,rep,genesis:g,target:names[target],before,live,
    rejected:bad.exitCode,after:read(flight),rejoin:{height:rejoin.height,locked:rejoin.locked_digest,prefix:rejoin.timeout_prefix_length,timeout:rejoin.timeout_signed},
    decisions:indices.map(i=>journal(i).slice(1)),roots:last.map(x=>x.state_root)};
 }finally{
  await Promise.all(handles.map((p,i)=>ended(p)?null:req(i,'/control/stop',{}).catch(()=>null)));
  await wait(150);
  await Promise.all(all.map(stop));
 }
 process.stderr.write('ok '+name+'\n');
 return evidence;
}
const cases=JSON.parse(process.argv[2]),out=[];
for(const [n,cut,rep] of cases)out.push(await trial(n,cut,rep));
fs.writeFileSync(path.join(dir,'witnesses.json.gz'),gzipSync(JSON.stringify(out)));
