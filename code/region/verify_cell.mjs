// Verify all seven ordered journals after collection. Also check the
// height observations and all attempted requests, including censoring.
import fs from 'node:fs';
import assert from 'node:assert/strict';
import {gunzipSync} from 'node:zlib';
import {replayOne} from '../locked/experiments/code/bft_prototype/checkpoint.mjs';
import {authorizationHash,stateRoot} from '../guarded/experiments/code/reference_model/reference_model.mjs';
import {verifyNetworkMessage} from '../guarded/experiments/code/bft_prototype/network_crypto.mjs';
import {matchesVote} from '../guarded/experiments/code/bft_prototype/checkpoint.mjs';
const a=JSON.parse(gunzipSync(fs.readFileSync(process.argv[2])));
if(a.dictionary){
 const {proposals,votes}=a.dictionary;
 for(const v of a.roles)for(const row of v.log.slice(1)){
  assert(Number.isInteger(row.proposal)&&proposals[row.proposal]);
  row.proposal=proposals[row.proposal];
  row.votes=row.votes.map(i=>{assert(Number.isInteger(i)&&votes[i]);return votes[i]});
 }
}
const {genesis:g,roles,results:x,attempts:t}=a;
const keys=new Map(g.gamma.validators.map(v=>[v.identity_id,v.public_key_pem]));
const auth=authorizationHash(g);
assert.equal(g.state_root,stateRoot(g));assert.equal(roles.length,7);
assert.equal(keys.size,7);assert.equal(Number(g.gamma.f),2);assert.equal(Number(g.gamma.q),5);
const q=5;
assert.equal(t.length,x.injected_total_including_warmup);
assert.equal(new Set(t.map(w=>w.id)).size,t.length);
const chosen=t.filter(s=>s.measured),tracked=chosen.filter(s=>s.traced),done=tracked.filter(s=>s.completed_ms!==null);
assert.equal(chosen.length,x.injected);
assert.equal(x.latency_ms.samples,done.length);
assert.equal(x.latency_ms.tracers_started,tracked.length);
assert.equal(x.latency_ms.incomplete_tracers,tracked.length-done.length);
for(const [j,item] of t.entries()){
 assert.equal(item.index,j+1);
 assert.equal(item.candidate,(j+1)%25===0);
 assert(Number.isInteger(item.http_ok)&&item.http_ok>=0&&item.http_ok<=(item.traced?7:1));
 if(item.traced)assert(item.target==='all'&&item.measured&&item.candidate);
 else assert(keys.has(item.target));
}
const latency=done.map(x=>x.completed_ms).sort((a,b)=>a-b);
for(const q of [50,95,99])assert.equal(x.latency_ms['p'+q],latency.length?latency[Math.ceil(latency.length*q/100)-1]:null);
const dt=(Date.parse(x.timing.measurement_ended_at_utc)-Date.parse(x.timing.measurement_started_at_utc))/1000;
assert.equal(dt,x.timing.measured_span_seconds);
assert.equal(x.goodput_committed_per_s,(x.committed_count_boundary.end-x.committed_count_boundary.start)/dt);
assert.equal(x.injected_rate,x.injected/dt);
const roots=[g.state_root],proposals=new Map(),H=roles.map(v=>v.log.length-1),seen=new Set();
const common=Math.min(...H);
let sigs=0,unique=0,allStarted=0;
const used=new Set(t.map(s=>s.id));
for(const [i,item] of roles.entries()){
 const name='v'+(i+1);
 assert.equal(item.id,name);
 assert.equal(a.first[i].identity,name);assert.equal(a.first[i].height,'0');assert.equal(a.first[i].authority,auth);assert.equal(a.first[i].root,g.state_root);
 assert.deepEqual(item.log[0],{format:'docket-decisions-v1',node:name,genesis:g.state_root,height:'0'});
 assert.equal(item.log.length,item.commits.length+1);
 for(let h=1;h<item.log.length;h++){
  const row=item.log[h],p=row.proposal;
  assert.equal(row.kind,'decision');
  assert.deepEqual(item.commits[h-1],[String(h),row.state_root,p.digest]);
  assert.equal(p.body.height,String(h));
  const prev=proposals.get(h);
  if(prev){assert.deepEqual(prev.proposal,p);assert.equal(prev.state_root,row.state_root)}
  else proposals.set(h,row);
  const voters=new Set();
  for(const v of row.votes){
   assert(matchesVote(p,v)&&keys.has(v.signer_id)&&!voters.has(v.signer_id)&&verifyNetworkMessage(v,keys.get(v.signer_id)));
   voters.add(v.signer_id);sigs++;
  }
  assert(voters.size>=q);
 }
}
let s=g;const sizes=[0];
for(let h=1;h<=Math.max(...H);h++){
 const row=proposals.get(h);
 s=replayOne(s,row,keys,q);assert.equal(authorizationHash(s),auth);
 roots.push(s.state_root);sizes.push(s.lambda.accepted_ids.length);
 for(const w of row.proposal.body.work_admissions){
  assert(used.has(w.work_id)&&!seen.has(w.work_id));seen.add(w.work_id);
  if(h<=common)unique++;
 }
}
for(const [i,v] of roles.entries()){
 assert.equal(v.state.height,String(H[i]));
 assert.equal(stateRoot(v.state),roots[H[i]]);assert.equal(v.state.state_root,roots[H[i]]);
 assert.equal(a.last[i].identity,v.id);assert.equal(a.last[i].root,roots[Number(a.last[i].height)]);
 assert.equal(a.last[i].authority,auth);
}
for(const boundary of ['start','end']){
 const z=x.committed_height_boundary[boundary];
 assert.equal(z.observations.length,7);
 assert.deepEqual(new Set(z.observations.map(o=>o.identity_id)),new Set(keys.keys()));
 for(const v of z.observations)assert.equal(v.state_root,roots[v.height]);
 assert(z.minimum<=common);
 // Count polls and height polls are sequential, not synchronized.
 assert(sizes.includes(x.committed_count_boundary[boundary]));
}
console.log(JSON.stringify({profile:a.version.profile,local:a.version.local,node:a.version.node,
 planned_rate:x.lambda_target,span_s:dt,all_attempts:t.length,measured_attempts:chosen.length,
 http_any:chosen.filter(z=>z.http_ok>0).length,observed_delta:x.committed_count_boundary.delta,
 traced:tracked.length,complete:done.length,not_observed:tracked.length-done.length,
 common_heights:common,final_heights:H,entries:H.reduce((a,b)=>a+b,0),
 checked_commit_signatures:sigs,common_claims:unique,profiles:roles.length}));
