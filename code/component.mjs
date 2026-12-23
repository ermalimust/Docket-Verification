// A controlled, single-process component diagnostic. The live replica never
// loads the sort-once counterfactual. All histories are generated from signed
// inputs and every measurement checks the resulting reference bytes.
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import assert from "node:assert/strict";
import { fileURLToPath, pathToFileURL } from "node:url";
import * as model from './experiments/code/reference_model/reference_model.mjs';
import {CheckpointStore} from './experiments/code/bft_prototype/checkpoint.mjs';
const root=path.resolve(process.cwd());
assert(path.basename(root).startsWith('docket_component_') && fs.readdirSync(root).length===0);
assert(!/onedrive/i.test(root));
const rep=Number(process.argv[2]);
assert([1,2,3,4].includes(rep));
const h=x=>crypto.createHash("sha256").update(x).digest("hex");
const emit=o=>process.stdout.write(JSON.stringify(o)+'\n');
const profile=process.argv.includes('--pilot')?{blocks:16,cycles:10}:{blocks:400,cycles:20};
const src=fileURLToPath(new URL('./experiments/code/reference_model/reference_model.mjs',import.meta.url));
const orig=fs.readFileSync(src,'utf8');
const once=(s,from,to)=>{assert.equal(s.split(from).length,2);return s.replace(from,to)};
const lib=path.dirname(src);
const tmp=path.join(root,'model');fs.mkdirSync(tmp);
const common=path.join(root,'common');fs.mkdirSync(common);
fs.copyFileSync(path.join(lib,'../common/canonical_json.mjs'),path.join(common,'canonical_json.mjs'));
let cmp=once(orig,'    state.lambda.accepted_ids.sort();','');
cmp=once(cmp,'      state.lambda.consumed_nullifiers.sort();','');
const pt='  const baseline = parseUint(state.omega.parameters.baseline_weight, "baseline_weight");';
const start=cmp.indexOf('function applyWorkAdmissionsMutable(');
const end=cmp.indexOf('function tieHash',start);
assert(start>0 && end>start);
assert(cmp.includes('!state.lambda.accepted_ids.includes(work.work_id)')&&
  cmp.includes('!state.lambda.consumed_nullifiers.includes(work.semantic_nullifier)'));
cmp=cmp.slice(0,start)+once(cmp.slice(start,end),pt,[
 '  if (works.length) {',
 '    state.lambda.accepted_ids.sort();',
 '    if (state.omega.parameters.semantic_replay_protection) state.lambda.consumed_nullifiers.sort();',
 '  }',pt].join('\n'))+cmp.slice(end);
const variant=path.join(tmp,'control.mjs');
fs.writeFileSync(variant,cmp,{flag:'wx'});
const deferred=await import(pathToFileURL(variant).href);
const validators=Array.from({length:7},(_,i)=>model.generateSigningIdentity('v'+(i+1)));
const policy=model.generateSigningIdentity('policy-main');
const genesis=model.createGenesis({validators:validators.map(({identity_id,public_key_pem})=>({identity_id,public_key_pem})),
    policyAuthorities:[{policy_id:policy.identity_id,public_key_pem:policy.public_key_pem}],f:2,q:5});
assert(genesis.omega.parameters.semantic_replay_protection);
assert(genesis.omega.parameters.work_weighted_scheduling);
function job(id,subject,amount,nonce=id){
  return model.signWorkAdmission({version:'accuchain-rc7-work-v1',epoch:'1',subject_validator:subject,
    policy_id:policy.identity_id,replay_domain:'component',semantic_commitment:h('s:'+id),amount:String(amount),
    source_height:'0',expiry_height:'10000',payload_digest:h('p:'+id),binding_digest:h('b:'+id),
    submitter_nonce:nonce},policy.private_key_pem);
}
const probe=Array.from({length:16},(_,i)=>job('probe'+i,'v'+(1+i%7),1));
const duplicate=job('probe0','v1',1,'other');
const order=[[1,4,16,8],[4,8,1,16],[8,16,4,1],[16,1,8,4]][rep-1];
function stripped(s){
  const v=structuredClone(s);
  delete v.state_root;delete v.lambda.accepted_ids;delete v.lambda.consumed_nullifiers;
  return h(JSON.stringify(v));
}
const set=[];
for(const g of order){
  let state=genesis;
  const schedule=[];
  for(let i=0;i<profile.blocks;i++){
    const items=Array.from({length:g},(_,j)=>job('b'+i+'u'+j+'g'+g,'v'+(1+i%7),16/g));
    const proposer=model.currentProposer(state,[]);
    const req={work_admissions:items,proposer};
    schedule.push(proposer);
    const next=model.finalizeCommittedBlock(state,req);
    // Compare every block to the counterfactual computed on the identical predecessor.
    assert.equal(JSON.stringify(next),JSON.stringify(deferred.finalizeCommittedBlock(state,req)));
    state=next;
  }
  const n=g*profile.blocks;
  assert.equal(state.lambda.accepted_ids.length,n);assert.equal(state.lambda.consumed_nullifiers.length,n);
  assert.equal(Object.values(state.lambda.work_balances).reduce((s,x)=>s+Number(x),0),16*profile.blocks);
  const info={g,n,blocks:profile.blocks,credit:16*profile.blocks,
     identical_except_lists:stripped(state),schedule:h(schedule.join('|')),predecessor:state.state_root};
  if(set.length){
    assert.equal(info.identical_except_lists,set[0].info.identical_except_lists);
    assert.equal(info.schedule,set[0].info.schedule);
  }
  set.push({state,info});
}
emit({kind:'header',rep,blocks:profile.blocks,cycles:profile.cycles,order,version:process.version,
  reference:h(orig),counterfactual:h(cmp),driver:h(fs.readFileSync(fileURLToPath(import.meta.url))),
  probe:h(JSON.stringify(probe)),prepared_blocks_compared:4*profile.blocks});
const runId=['empty','regular','once','old_image','new_image'];
for(const {state,info} of set){
  const proposer=model.currentProposer(state,[]);
  const req={work_admissions:probe,proposer},zero={work_admissions:[],proposer};
  const next=model.finalizeCommittedBlock(state,req);
  const blank=model.finalizeCommittedBlock(state,zero);
  const oldImage=path.join(root,'old-'+info.n);
  const newDir=path.join(root,'new-'+info.n);
  fs.mkdirSync(newDir);
  // Invoke install in isolation on a scratch destination. No event output.
  const stage=new CheckpointStore(newDir,'v1',genesis,()=>{});
  const bytes=JSON.stringify(next,null,2)+'\n';
  const regularImage=()=>{
    fs.writeFileSync(oldImage+'.tmp',JSON.stringify(next,null,2)+'\n','utf8');
    fs.renameSync(oldImage+'.tmp',oldImage);
  };
  for(const m of [model,deferred]){
    const apply=work_admissions=>m.finalizeCommittedBlock(state,{work_admissions,proposer});
    assert.throws(()=>apply([probe[0],probe[0]]),/work_id already accepted/);
    assert.throws(()=>apply([probe[0],duplicate]),/semantic commitment already consumed/);
    assert.deepEqual(apply(probe),next);
    assert.equal(state.state_root,m.stateRoot(state));
  }
  const actions=[
    ()=>model.finalizeCommittedBlock(state,zero),
    ()=>model.finalizeCommittedBlock(state,req),
    ()=>deferred.finalizeCommittedBlock(state,req),
    regularImage,
    ()=>stage.install(next)
  ];
  const reference=[JSON.stringify(blank),JSON.stringify(next),JSON.stringify(next)];
  const data=[];
  // Two directions of the five rotations. Locations of the five routines
  // are balanced in each ten-cycle group. The first ten cycles warm up.
  for(let i=-10;i<profile.cycles;i++){
    const shift=(i+10+rep-1)%5;
    const order=runId.map((_,j)=>([0,1,4,2,3][j]+shift)%5);
    if(Math.floor((i+10)/5)%2)order.reverse();
    for(const j of order){
      const begin=process.hrtime.bigint();
      const result=actions[j]();
      const ns=Number(process.hrtime.bigint()-begin);
      if(j<3)assert.equal(JSON.stringify(result),reference[j]);
      else assert.equal(fs.readFileSync(j===3?oldImage:stage.statePath,'utf8'),bytes);
      if(i>=0)data.push([i,runId[j],ns]);
    }
  }
  assert.equal(stage.retries,0);
  assert.equal(state.state_root,model.stateRoot(state));
  emit({kind:'case',rep,...info,proposer,post:next.state_root,probe_count:16,bytes:Buffer.byteLength(bytes),data});
}
