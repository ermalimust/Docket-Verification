// Local-only, deterministic assertions. Invoked by tools/verify_saved.py --node.
// In-memory test identities. One temporary store receives a signed fixture,
// including a real timeout certificate. This is not a live network experiment.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import {CheckpointStore} from './experiments/code/bft_prototype/checkpoint.mjs';
import {signNetworkMessage} from './experiments/code/bft_prototype/network_crypto.mjs';
import {createGenesis, generateSigningIdentity, makeTimeoutQC, schedulerRoot,
  currentProposer, finalizeCommittedBlock, signWorkAdmission, authorizationHash}
  from './experiments/code/reference_model/reference_model.mjs';
const home=path.resolve(process.cwd());
assert(path.basename(home).startsWith("docket_replay_") && !/onedrive/i.test(home));
assert.equal(fs.readdirSync(home).length,0);
const dir=path.join(home,'fixture');
fs.mkdirSync(dir);
const members=Array.from({length:4},(_,j)=>generateSigningIdentity('v'+(j+1)));
const keys=Object.fromEntries(members.map(m=>[m.identity_id,m.private_key_pem]));
const issuer=generateSigningIdentity("policy-main");
const genesis=createGenesis({validators:members.map(({identity_id,public_key_pem})=>({identity_id,public_key_pem})),
  policyAuthorities:[{policy_id:issuer.identity_id,public_key_pem:issuer.public_key_pem}],f:1,q:3});
const hash=s=>crypto.createHash('sha256').update(s).digest('hex');
const work=signWorkAdmission({version:'accuchain-rc7-work-v1',epoch:'1',subject_validator:'v1',
    policy_id:issuer.identity_id,replay_domain:'test',semantic_commitment:hash('job'),amount:'8',
    source_height:'0',expiry_height:'3',payload_digest:hash('artifact'),
    binding_digest:hash('manifest'),submitter_nonce:'demo001'},issuer.private_key_pem);
const image=path.join(dir,'state.json');
const ev=path.join(dir,'events.ndjson');
const emit=(type,x)=>fs.appendFileSync(ev,JSON.stringify({type,identity_id:'v1',...x})+'\n');
const events=()=>fs.readFileSync(ev,'utf8').trim().split('\n').map(JSON.parse);
const open=()=>new CheckpointStore(dir,'v1',genesis,emit);
let store=open(),state=store.recover();
function nextDecision(){
  const h=String(Number(state.height)+1);
  const proofs=h==='1190'?[makeTimeoutQC(state,[],keys)]:[];
  const p=currentProposer(state,proofs);
  const body={epoch:state.gamma.epoch,height:h,round:String(proofs.length),proposer:p,
    predecessor_state_root:state.state_root,scheduler_root:schedulerRoot(state),
    timeout_qcs:proofs,work_admissions:h==='1'?[work]:[]};
  const proposal=signNetworkMessage('PRE_PREPARE',body,p,keys[p]);
  const vote={epoch:body.epoch,height:h,round:body.round,proposal_digest:proposal.digest,
              predecessor_state_root:body.predecessor_state_root};
  const votes=members.slice(0,3).map(m=>signNetworkMessage('COMMIT',vote,m.identity_id,m.private_key_pem));
  const next=finalizeCommittedBlock(state,body);
  const record={height:h,state_root:next.state_root,proposal_digest:proposal.digest};
  emit('DECIDED',record);
  return {proposal,votes,next,record};
}
function publish({proposal,votes,next,record}){
  store.save(state,next,proposal,votes);
  state=next;
  emit('COMMITTED',{...record,round:proposal.body.round,proposer:proposal.body.proposer,
      commit_signers:votes.map(m=>m.signer_id)});
}
for(let n=1;n<=1189;n++)publish(nextDecision());
const transition=nextDecision();
const normalRename=fs.renameSync;
let attempts=0;
try{
  // Inject a local sharing error only for this process and this target image.
  // Both write and verified restart use the unchanged checkpoint implementation.
  fs.renameSync=(src,dst)=>{
    assert.equal(src,image+'.tmp');assert.equal(dst,image);attempts++;
    throw Object.assign(new Error('fixture destination busy'),{code:'EPERM'});
  };
  assert.throws(()=>publish(transition),e=>e.code==='EPERM');
  emit('PERSIST_FAILED',{...transition.record,stage:store.phase,code:'EPERM'});
}finally{fs.renameSync=normalRename}
assert.equal(state.height,'1189');
assert.equal(store.lastStored,'1189');
assert.equal(store.lastJournaled,'1190');
assert.equal(JSON.parse(fs.readFileSync(image,'utf8')).height,'1189');
assert.equal(attempts,5);
assert.deepEqual(events().filter(x=>x.type==='RENAME_RETRY').map(x=>x.delay_ms),[10,20,40,80]);
for(let i=0;i<2;i++){
  store=open();state=store.recover();
  assert.deepEqual(state,transition.next);
  assert.deepEqual(JSON.parse(fs.readFileSync(image,'utf8')),state);
  assert.equal(currentProposer(state,[]),currentProposer(transition.next,[]));
  assert.equal(authorizationHash(state),authorizationHash(genesis));
  assert.equal(state.lambda.accepted_ids.length,1);
  const commits=events().filter(x=>x.type==='COMMITTED'&&x.height==='1190');
  assert.equal(commits.length,1);assert.equal(commits[0].recovered,true);
  assert.equal(commits[0].round,'1');
}
publish(nextDecision());
const end=open().recover();
assert.equal(end.height,'1191');assert.deepEqual(end,state);
console.log(JSON.stringify({status:'PASS',fixture:'local signed decisions with timeout',
  sharing_fault:'injected',failed_attempts:attempts,previous_image:1189,replayed_height:1190,
  reopens_at_1190:2,commit_observations_at_1190:1,reopened_final_height:1191}));
