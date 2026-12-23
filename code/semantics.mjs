// Positive, locally generated test credentials only. No file or network access.
import assert from "node:assert/strict";
import crypto from "node:crypto";
import {authorizationHash, createGenesis, currentProposer, expectedTimeoutBody,
        finalizeCommittedBlock, generateSigningIdentity, makeTimeoutQC, schedulerRoot,
        signWorkAdmission, validateTimeoutPrefix, validateWorkAdmission, workId} from "./experiments/code/reference_model/reference_model.mjs";
import { networkDigest } from "./experiments/code/bft_prototype/network_crypto.mjs";
const emit=(test,observations={})=>console.log(JSON.stringify({test,pass:true,...observations}));
const hash=x=>crypto.createHash("sha256").update(x).digest("hex");
const members=Array.from({length:7},(_,i)=>generateSigningIdentity("v"+(i+1)));
const policy=generateSigningIdentity("policy-main");
function initial(n=4,options={}){
  const f=(n-1)/3;
  return createGenesis({validators:members.slice(0,n).map(({identity_id,public_key_pem})=>({identity_id,public_key_pem})),
    policyAuthorities:[{policy_id:policy.identity_id,public_key_pem:policy.public_key_pem}],f,q:2*f+1,parameters:options});
}
const receipt=(args={})=>signWorkAdmission({
    version:"accuchain-rc7-work-v1",epoch:"1",subject_validator:"v1",policy_id:policy.identity_id,
    replay_domain:"release",semantic_commitment:hash("job-A"),amount:"4",source_height:"1",expiry_height:"4",
    payload_digest:hash("artifact"),binding_digest:hash("manifest"),submitter_nonce:"ticket01",...args
},policy.private_key_pem);
function apply(s,items=[],prefix=[]){
  const a=authorizationHash(s);
  const result=finalizeCommittedBlock(s,{proposer:currentProposer(s,prefix),work_admissions:items,timeout_qcs:prefix});
  assert.equal(authorizationHash(result),a);
  return result;
}
const keyOf=x=>x.semantic_nullifier;
const s=initial(), original=receipt(), first=apply(s,[original]);
assert.equal(first.omega.scheduler_weights.v1,"5");
assert.equal(first.lambda.work_balances.v1,"4");
assert.equal(s.omega.scheduler_weights.v1,"1");
emit("activation",{credit:4,before:1,after:5});
const reformatted=JSON.parse(JSON.stringify(Object.fromEntries(Object.entries(original).reverse()),null,4));
assert.equal(workId(reformatted),workId(original));
assert.throws(()=>apply(first,[reformatted]),/work_id already accepted/);
emit("format_retains_id");
const renewed=receipt({submitter_nonce:"ticket02"});
assert.notEqual(workId(renewed),workId(original));assert.equal(keyOf(renewed),keyOf(original));
assert.throws(()=>apply(first,[renewed]),/semantic commitment already consumed/);
emit("signed_nonce");
assert.throws(()=>apply(s,[original,renewed]),/semantic commitment already consumed/);
assert.equal(s.lambda.work_balances.v1,"0");
assert.equal(s.lambda.consumed_nullifiers.length,0);
emit("same_block_atomic_rejection");
const weak=apply(initial(4,{semantic_replay_protection:false}),[original,renewed]);
assert.equal(weak.lambda.work_balances.v1,"8");
assert.equal(weak.omega.scheduler_weights.v1,"9");
emit("exact_only",{credit:8,weight:9});
const change=receipt({subject_validator:"v2"});
assert.notEqual(workId(change),workId(original));assert.equal(keyOf(change),keyOf(original));
assert.throws(()=>apply(first,[change]),/semantic commitment already consumed/);
const other=apply(s,[change]);
assert.throws(()=>apply(other,[original]),/semantic commitment already consumed/);
assert.equal(other.lambda.work_balances.v2,"4");
emit("subject_first_valid_wins");
const epoch=receipt({epoch:"2"});
assert.equal(keyOf(epoch),keyOf(original));assert.notEqual(workId(epoch),workId(original));
assert.throws(()=>apply(s,[epoch]),/work epoch mismatch/);
emit("inactive_epoch");
const alias=receipt({semantic_commitment:hash('replacement-job-id')});
assert.notEqual(keyOf(alias),keyOf(original));
assert.equal(alias.payload_digest,original.payload_digest);
const doubled=apply(first,[alias]);
assert.equal(doubled.lambda.work_balances.v1,"8");
assert.equal(doubled.lambda.consumed_nullifiers.length,2);
emit("distinct_job_keys_same_payload",{credit:8,keys:2});
const mistaken=receipt({payload_digest:hash("artifact_2"),binding_digest:hash("manifest_2")});
assert.throws(()=>apply(first,[mistaken]),/semantic commitment already consumed/);
emit("distinct_work_shared_key");
const newDomain=receipt({replay_domain:"release_v2"});
assert.notEqual(keyOf(newDomain),keyOf(original));
assert.equal(apply(first,[newDomain]).lambda.work_balances.v1,"8");
emit("reference_separate_namespaces",{credit:8});
const interval=receipt({source_height:"2",expiry_height:"2"});
assert.throws(()=>validateWorkAdmission(s,interval,1n),/outside source\/expiry/);
const s2=apply(apply(s),[interval]);
assert.equal(s2.lambda.work_balances.v1,"4");
assert.throws(()=>validateWorkAdmission(s2,interval,3n),/outside source\/expiry/);
assert.equal(apply(s2).lambda.work_balances.v1,"4");
emit("inclusive_interval_retains_credit");
const tight=initial(4,{baseline_weight:2,weight_cap:3});
const c1=apply(tight,[original]),c2=apply(c1,[alias]);
assert.equal(c1.omega.scheduler_weights.v1,"5");assert.equal(c2.omega.scheduler_weights.v1,"5");
assert.deepEqual([c1.lambda.epoch_work.v1,c2.lambda.epoch_work.v1],["4","8"]);
emit("no_marginal_weight",{credit:[4,8],weights:[5,5]});
const above=Array.from({length:5},(_,i)=>receipt({semantic_commitment:hash("fresh"+i),amount:"16"}));
const sat=apply(s,above);
assert.equal(sat.omega.scheduler_weights.v1,"65");assert.equal(sat.lambda.work_balances.v1,"80");
emit("five_fresh_records",{credit:80,weight:65});
function *choose(a,q){
  if(q===0){yield [];return;}
  for(let i=0;i<=a.length-q;i++)for(const tail of choose(a.slice(i+1),q-1))yield [a[i],...tail];
}
for(const n of [4,7]){
  const pre=apply(initial(n),[original]);
  const q=Number(pre.gamma.q);
  const rows=[];
  for(const signers of choose(members.slice(0,n),q)){
    const keys=Object.fromEntries(signers.map(x=>[x.identity_id,x.private_key_pem]));
    const qc=makeTimeoutQC(pre,[],keys);
    const prefix=[qc];
    assert.equal(validateTimeoutPrefix(pre,prefix),true);
    const proposer=currentProposer(pre,prefix);
    const body={epoch:pre.gamma.epoch,height:"2",round:"1",proposer,predecessor_state_root:pre.state_root,
      scheduler_root:schedulerRoot(pre),timeout_qcs:prefix,work_admissions:[]};
    const post=apply(pre,[],prefix);
    rows.push({digest:networkDigest("PRE_PREPARE",body),certificate:qc.qc_digest,
       next_prefix:JSON.stringify(expectedTimeoutBody(pre,prefix)),proposer,root:post.state_root,auth:authorizationHash(post)});
  }
  const cardinality=Object.fromEntries(Object.keys(rows[0]).map(k=>[k,new Set(rows.map(r=>r[k])).size]));
  assert.equal(rows.length,n===4?4:21);
  assert.deepEqual(cardinality,{digest:rows.length,certificate:1,next_prefix:1,proposer:1,root:1,auth:1});
  emit("signer_sets",{n,q,quorums:rows.length,unique:cardinality});
}
