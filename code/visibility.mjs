// Visibility of a single tagged request under two caps. Same keys within a set.
// Run only through visibility.py in a new system temporary directory.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {setTimeout as wait} from 'node:timers/promises';
import {createHash} from 'node:crypto';
import {authorizationHash, createGenesis, generateSigningIdentity, signWorkAdmission, stateRoot}
  from './guarded/experiments/code/reference_model/reference_model.mjs';
import {controlRequestHeaders, createControlToken, replicaEnvironment}
  from './guarded/experiments/runners/control_auth.mjs';
import {fileURLToPath} from 'node:url';
const dir=path.resolve('.');
assert(/^DocketVisibility_/.test(path.basename(dir)) && !/onedrive/i.test(dir) && !fs.readdirSync(dir).length);
const jobs=JSON.parse(process.argv[2]);
const replica=fileURLToPath(new URL('./guarded/experiments/code/bft_prototype/replica.mjs',import.meta.url));
const save=(p,v)=>fs.writeFileSync(p,JSON.stringify(v)+'\n',{flag:'wx',mode:0o600});
const names=['v1','v2','v3','v4'];
const peers=names.map((identity_id,i)=>({identity_id,port:19371+i}));
const keys=names.map(id=>generateSigningIdentity(id));
const policy=generateSigningIdentity('test-issuer');
const id=s=>createHash('sha256').update(s).digest('hex');
const claims=Array.from({length:5},(_,i)=>signWorkAdmission({
  version:'accuchain-rc7-work-v1',epoch:'1',subject_validator:'v1',policy_id:policy.identity_id,
  replay_domain:'visibility',semantic_commitment:id('task'+i),amount:i===4?'1':'16',
  source_height:i===4?'5':'4',expiry_height:i===4?'200':'4',payload_digest:id('sample'+i),
  binding_digest:id('context'+i),submitter_nonce:'task'+i},policy.private_key_pem));
const target=claims[4];
const timeout=800;
const read=(f)=>JSON.parse(fs.readFileSync(f,'utf8'));
function log(f,partial=false){
  const t=fs.readFileSync(f,'utf8');
  if(!partial)assert(t.endsWith('\n'));
  return t.split('\n').slice(0,-1).map(x=>JSON.parse(x));
}
async function until(f,limit,label){
  const stop=Date.now()+limit;
  while(Date.now()<stop){const res=await f();if(res)return res;await wait(12);}
  throw Error('timed out: '+label);
}
async function execute(job){
  const {cap,scope}=job;
  assert([1,64].includes(cap) && ['all','others','one'].includes(scope));
  const H=4+2*(4+cap);
  const genesis=createGenesis({validators:keys.map(({identity_id,public_key_pem})=>({identity_id,public_key_pem})),
  policyAuthorities:[{policy_id:policy.identity_id,public_key_pem:policy.public_key_pem}],
  f:1,q:3,parameters:{baseline_weight:1,weight_cap:cap,g_max:16}});
const auth=authorizationHash(genesis);
  let seen=0,last=0,firstOpen=null,recipientNames=[],included=null;

  const home=path.join(dir,'step'+cap+'_'+scope);
  fs.mkdirSync(home);
  const token=createControlToken();
  const dirs=names.map(n=>path.join(home,n));
  const logs=dirs.map(d=>path.join(d,'events.ndjson'));
  const processes=[];
  const endpoints=peers.map(p=>'http://127.0.0.1:'+p.port);
  async function call(i,api,value=undefined){
    const send=value!==undefined;
    const headers=api.startsWith('/control/')?controlRequestHeaders(token,send):
       (send?{'content-type':'application/json'}:{});
    const v=await fetch(endpoints[i]+api,{method:send?'POST':'GET',headers,signal:AbortSignal.timeout(5000),
        body:send?JSON.stringify(value):undefined});
    assert(v.ok,'unexpected response '+v.status+' to '+api);
    return await v.json();
  }
  const everyone=(p,v)=>Promise.all(names.map((_,i)=>call(i,p,v)));
  const exited=p=>p.exitCode!==null||p.signalCode!==null;
  let observations=[];
  try{
    for(let i=0;i<4;i++){
      const f=path.join(home,names[i]+'.json');
      const settings={...peers[i],bind_host:'127.0.0.1',peers,private_key_pem:keys[i].private_key_pem,
        genesis_state:genesis,timeout_ms:timeout,enable_timeout_recovery:true,
        silent_heights:[],max_block_work:4,auto_drive_until_height:null,data_dir:dirs[i]};
      save(f,settings);
      const p=spawn(process.execPath,[replica,'--config',f],{
        cwd:home,env:replicaEnvironment(token),windowsHide:true,stdio:['ignore','ignore','inherit']});
      processes.push(p);
    }
    let state=await until(async()=>{
      if(processes.some(exited))throw Error('replica exited during initialization');
      try{const s=await everyone('/status');return s.every(v=>v.ready&&v.height==='0')?s:false;}
      catch{return false;}
    },20000,'boot');
    for(let h=1;h<=H;h++){
      const first=state[0].current_proposer;
      assert(state.every(t=>t.current_proposer===first && t.ready && t.authorization_hash===auth));
      if(h===4)for(const work of claims.slice(0,4))await everyone('/client/work',work);
      // Offer immediately after the third non-beneficiary wins following activation.
      if(seen===3 && !firstOpen){
        firstOpen=h;
        recipientNames=scope==='all'?names:scope==='others'?names.slice(1):[last];
        for(const n of recipientNames){
          const ack=await call(names.indexOf(n),'/client/work',target);
          assert(ack.ok && ack.mempool_size===1);
        }
      }
      const before=(await everyone('/status')).map(t=>t.mempool_size);
      function expectedQueue(n){
        if(h===4)return 4;
        return Number(firstOpen!==null && included===null && recipientNames.includes(n));
      }
      assert.deepEqual(before,names.map(expectedQueue));
      const i=names.indexOf(first);assert(i>=0);
      await Promise.all([0,1,2,3].filter(x=>x!==i).map(x=>call(x,'/control/drive',{})));
      await call(i,'/control/drive',{});
      state=await until(async()=>{
        const s=await everyone('/status');
        assert(s.every(v=>v.ready && +v.height<=h && v.authorization_hash===auth));
        return s.every(v=>+v.height===h)?s:false;
      },8500,'height '+h);
      if(h>=5 && first!=='v1'){seen++;last=first;}
      if(state[0].consumed_nullifiers===5 && included===null)included=h;
      assert(state.every(v=>v.state_root===state[0].state_root && +v.persisted_height===h &&
             +v.journal_height===h && v.rename_retries===0 && v.consumed_nullifiers===(h<4?0:included?5:4)));
      const images=dirs.map(d=>read(path.join(d,'state.json')));
      assert(images.every(x=>x.state_root===state[0].state_root && stateRoot(x)===x.state_root));
      const out=images[0].omega;
      observations.push({h,first,root:state[0].state_root,auth:state[0].authorization_hash,
        before,priorities:names.map(k=>+out.scheduler_priorities[k]),weights:names.map(k=>+out.scheduler_weights[k])});
    }
  }finally{
    await Promise.all(processes.map((p,i)=>!exited(p)?call(i,'/control/stop',{}).catch(()=>null):null));
    await Promise.all(processes.map(p=>new Promise(resolve=>{
      if(exited(p))return resolve();
      p.once('exit',resolve);
      setTimeout(()=>{if(!exited(p))p.kill();},3500).unref();
    })));
  }
  assert(processes.every(p=>p.exitCode===0));
  assert(firstOpen && included>=firstOpen && included<=H);
  const records=dirs.map((d,i)=>{
    const journal=log(path.join(d,'decisions.ndjson'));
    const ev=log(logs[i]);
    const commits=ev.filter(e=>e.type==='COMMITTED');
    const reported=ev.filter(e=>e.type==='PERSIST_OK'&&+e.height>0);
    assert(!ev.some(v=>['PERSIST_FAILED','METRICS_WRITE_FAILED','RENAME_RETRY'].includes(v.type)));
    assert(!ev.some(e=>e.type==='SILENT_PROPOSER'||e.type==='TIMEOUT_QC_ACCEPTED'));
    const rejected=ev.filter(e=>e.type==='REQUEST_REJECTED');
    assert(journal.length===H+1 && commits.length===H && reported.length===H);
    return {name:names[i],journal,commits:commits.map((x,j)=>{
      assert(+x.height===j+1 && !x.recovered && x.state_root===observations[j].root &&
          x.state_root===reported[j].state_root && x.proposal_digest===journal[j+1].proposal.digest);
      return {h:+x.height,round:+x.round,author:x.proposer,root:x.state_root,digest:x.proposal_digest};
    }),qc_events:ev.filter(e=>e.type==='TIMEOUT_QC_ACCEPTED').length,
       rejections:rejected.reduce((r,e)=>{r[e.error]=(r[e.error]||0)+1;return r;},{})};
  });
  for(const t of records)assert.deepEqual(t.commits,records[0].commits);
  const rows=records[0].commits;
  assert(rows.every(x=>x.round===0));
  assert(records.every(t=>t.journal[included].proposal.body.work_admissions[0].work_id===target.work_id));

  return {job,genesis,auth,timeout,H,observations,firstOpen,recipientNames,included,records};
}
for(const j of jobs){
  const data=await execute(j);
  console.log(JSON.stringify(data));
}
