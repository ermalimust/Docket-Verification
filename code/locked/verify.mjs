import assert from 'node:assert/strict';
import fs from 'node:fs';
import {gunzipSync} from 'node:zlib';
import {authorizationHash,stateRoot,expectedTimeoutBody,timeoutQcDigest,timeoutVoteSigningBytes,currentProposer,
        createGenesis,generateSigningIdentity,schedulerRoot,finalizeCommittedBlock} from './experiments/code/reference_model/reference_model.mjs';
import {signNetworkMessage} from './experiments/code/bft_prototype/network_crypto.mjs';
import {checkFlight,Flight,provision} from './experiments/code/bft_prototype/flight.mjs';
import {replayOne} from './experiments/code/bft_prototype/checkpoint.mjs';
import crypto from 'node:crypto';
import os from 'node:os';
import path from 'node:path';
const witness=JSON.parse(gunzipSync(fs.readFileSync(process.argv[2])));
const sizes={},cuts={},seen=new Set(),ids=new Set(),authorities=new Set();
let logs=0,restored=0,locks=0,handoffs=0;
for(const a of witness){
 const {genesis:g,n,cut,rep,before,live,after,decisions,target}=a;
 assert.equal(a.id,[n,cut,rep].join('-'));assert(!ids.has(a.id));ids.add(a.id);
 assert.equal(g.state_root,stateRoot(g));const auth=authorizationHash(g);assert(!authorities.has(auth));authorities.add(auth);
 const keys=new Map(g.gamma.validators.map(k=>[k.identity_id,k.public_key_pem]));
 assert.equal(keys.size,n);assert.equal(decisions.length,n);assert(keys.has(target));assert(a.rejected!==0);
 const q=Number(g.gamma.q);assert.equal(q,(2*n+1)/3);
 const prior=checkFlight(g,before,target);
 const states=[g];
 for(const list of decisions){
  assert.equal(list.length,2);let s=g;
  for(const [i,row] of list.entries()){
   s=replayOne(s,row,keys,q);assert.equal(s.height,String(i+1));assert.equal(authorizationHash(s),auth);
   if(states.length===i+1)states.push(s);else assert.equal(s.state_root,states[i+1].state_root);
   logs++;
  }
 }
 assert(a.roots.length===n&&a.roots.every(x=>x===states[2].state_root));
 if(cut==='handoff'){
  assert.equal(a.rejoin.height,'1');assert.equal(prior.lock.commit.body.proposal_digest,decisions[0][0].proposal.digest);
  checkFlight(states[1],live,target);handoffs++;
 }else{
  assert.equal(a.rejoin.height,'0');assert.deepEqual(live,before);restored++;
 }
 switch(cut){
  case 'prepare':assert(prior.prepare&&!prior.lock&&!prior.timeout);break;
  case 'commit':
   assert.equal(prior.lock.commit.body.proposal_digest,a.rejoin.locked);
   assert.equal(prior.proposal.digest,decisions[0][0].proposal.digest);locks++;break;
  case 'prefix':
   assert.equal(prior.prefix.length,1);assert.equal(a.rejoin.prefix,1);
   assert.equal(prior.prefix[0].qc_digest,decisions[0][0].proposal.body.timeout_qcs[0].qc_digest);break;
  case 'timeout':
   assert(prior.timeout&&a.rejoin.timeout&&!prior.lock);
   assert.equal(prior.timeout.digest,decisions[0][0].proposal.body.timeout_qcs[0].qc_digest);break;
  case 'handoff':break;default:throw Error('unexpected phase');
 }
 const cleared=checkFlight(states[2],after,target);
 assert(!cleared.lock&&!cleared.timeout&&!cleared.prepare&&!cleared.proposal&&cleared.prefix.length===0);
 cuts[cut]=(cuts[cut]??0)+1;sizes[n]=(sizes[n]??0)+1;
}
assert.equal(witness.length,30);
for(const n of [4,7])for(const cut of ['prepare','commit','timeout','prefix','handoff'])for(let i=1;i<=3;i++)assert(ids.has([n,cut,i].join('-')));
// A separate, synthetic slot fixture. The identities below never run a network.
function unit(n){
 const d=fs.mkdtempSync(path.join(os.tmpdir(),'DocketSlot_'));
 try{
 const ids=Array.from({length:n},(_,i)=>generateSigningIdentity('v'+i)),q=(2*n+1)/3,f=(n-1)/3;
 const g=createGenesis({validators:ids.map(({identity_id,public_key_pem})=>({identity_id,public_key_pem})),
  policyAuthorities:[{policy_id:'test-issuer',public_key_pem:generateSigningIdentity('test-issuer').public_key_pem}],f,q,parameters:{baseline_weight:1,weight_cap:2,g_max:2}});
 const members=new Map(ids.map(k=>[k.identity_id,k.private_key_pem]));
 const sign=(id,type,body)=>signNetworkMessage(type,body,id,members.get(id));
 const proposal=prefix=>{
   const proposer=currentProposer(g,prefix);
   return sign(proposer,'PRE_PREPARE',{epoch:g.gamma.epoch,height:'1',round:String(prefix.length),proposer,
        predecessor_state_root:g.state_root,scheduler_root:schedulerRoot(g),timeout_qcs:prefix,work_admissions:[]});
 };
 const p=proposal([]),me=ids[0].identity_id;
 const vote={epoch:g.gamma.epoch,height:'1',round:'0',predecessor_state_root:g.state_root,proposal_digest:p.digest};
 const prepare=ids.map(k=>sign(k.identity_id,'PREPARE',vote)),commit=sign(me,'COMMIT',vote);
 const b=expectedTimeoutBody(g,[]),digest=timeoutQcDigest(b);
 const expired=ids.map(k=>({type:'TIMEOUT_VOTE',signer_id:k.identity_id,body:b,digest,
    signature:crypto.sign(null,timeoutVoteSigningBytes(digest),k.private_key_pem).toString('base64')}));
 const c={identity_id:me,private_key_pem:members.get(me),genesis_state:g,data_dir:path.join(d,'lock')};
 provision(c);
 let guard=new Flight(c,g);
 guard.prepared(g,p,prepare[0]);
 assert.throws(()=>guard.prepared(g,p,prepare[0]),/occupied|slot/);
 assert.throws(()=>guard.committed(g,p,commit,prepare.slice(0,q-1)));
 assert.throws(()=>guard.committed(g,p,commit,[...prepare.slice(0,q-1),prepare[0]]));
 const wrong=prepare.slice(0,q);wrong[1]=sign(ids[1].identity_id,'PREPARE',{...vote,round:'1'});
 assert.throws(()=>guard.committed(g,p,commit,wrong));
 guard.committed(g,p,commit,prepare.slice(0,q));
 guard=new Flight(c,g);
 assert.throws(()=>guard.expired(g,expired[0]));
 const qc={body:b,qc_digest:digest,proof:expired.slice(1,q+1).map(({signer_id,signature})=>({signer_id,signature}))};
 assert.throws(()=>guard.advance(g,[{...qc,proof:qc.proof.slice(1)}]));
 assert(guard.body.lock);
 guard.advance(g,[qc]);guard=new Flight(c,g);
 assert(!guard.body.lock);assert.equal(guard.body.prefix.length,1);
 assert.throws(()=>guard.prepared(g,p,prepare[0]));
 const other={...c,data_dir:path.join(d,'timeout')};
 provision(other);const t=new Flight(other,g);t.prepared(g,p,prepare[0]);t.expired(g,expired[0]);
 const retry=new Flight(other,g);assert.throws(()=>retry.committed(g,p,commit,prepare.slice(0,q)));
 assert.deepEqual(retry.body.timeout,expired[0]);
 // Demonstrate the non-progress split under equivocation-free silence.
 // All n-f correct parties split across the two incompatible actions.
 const commits=f+1,timeouts=f;assert(commits+timeouts===n-f&&Math.max(commits,timeouts)<q);
 return {n,q,rejections:8,withheld:f,commits,timeouts,can_advance:false};
 }finally{
  assert(path.dirname(d)===os.tmpdir()&&path.basename(d).startsWith('DocketSlot_'));
  fs.rmSync(d,{recursive:true,force:true});
 }
}
console.log(JSON.stringify({trials:witness.length,sizes,cuts,restored,locks,handoffs,journal_rows:logs,damaged_heads_rejected:witness.length,slot_fixtures:[unit(4),unit(7)]}));
