// Verify the recorded split under f silent replicas and f+1 distinct locks.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {gunzipSync} from 'node:zlib';
import {stateRoot,authorizationHash,currentProposer} from './experiments/code/reference_model/reference_model.mjs';
import {checkFlight} from './experiments/code/bft_prototype/flight.mjs';
const trials=JSON.parse(gunzipSync(fs.readFileSync(process.argv[2])));
const cases=new Set(),initial=new Set();let locks=0,timeouts=0;
for(const a of trials){
 const {n,rep,genesis:g,missing,responsive,before,after,sent,heights,elapsed_ms}=a;
 const f=(n-1)/3,q=2*f+1;
 assert([4,7].includes(n)&&[1,2,3].includes(rep));
 assert.equal(g.state_root,stateRoot(g));assert.equal(Number(g.gamma.q),q);
 const members=g.gamma.validators.map(v=>v.identity_id);
 assert.deepEqual(new Set([...missing,...responsive]),new Set(members));
 assert.equal(responsive.length,q);assert.equal(missing.length,f);
 assert.equal(responsive[0],currentProposer(g,[]));
 assert(!initial.has(authorizationHash(g)));initial.add(authorizationHash(g));
 assert.equal(before.length,q);assert.deepEqual(before,after);
 assert.equal(heights.length,q);assert(heights.every(h=>h==='0'));assert(elapsed_ms>=3300);
 let c=0,t=0;
 for(let i=0;i<q;i++){
  const b=checkFlight(g,before[i],responsive[i]);
  assert.deepEqual(b.proposal,before[0].body.proposal);
  assert(b.prepare&&b.height==='1'&&b.prefix.length===0);
  assert.deepEqual(sent[i],[b.lock?'LOCK_DURABLE':'TIMEOUT_VOTE_SENT']);
  if(b.lock){
   assert(!b.timeout);c++;
   assert.deepEqual(new Set(b.lock.votes.map(v=>v.signer_id)),new Set(responsive));
  }else{assert(b.timeout);t++}
 }
 assert.equal(c,f+1);assert.equal(t,f);assert(c<q&&t<q);
 locks+=c;timeouts+=t;cases.add(n+'-'+rep);
}
assert.equal(cases.size,6);assert.equal(trials.length,6);
console.log(JSON.stringify({trials:6,locks,timeouts,restarted:locks+timeouts,unchanged:trials.length,minimum_ms:Math.min(...trials.map(t=>t.elapsed_ms)),maximum_ms:Math.max(...trials.map(t=>t.elapsed_ms))}));
