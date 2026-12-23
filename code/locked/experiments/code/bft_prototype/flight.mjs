// L is a separate, fixed-epoch protocol. Unlike the T host it forbids a
// correct member to issue BOTH a COMMIT and a TIMEOUT for one opportunity.
// Single-writer local storage, process kills, no rollback or key compromise.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {canonicalize,utf8Compare} from '../common/canonical_json.mjs';
import {authorizationHash,currentProposer,expectedTimeoutBody,finalizeCommittedBlock,
 schedulerRoot,timeoutQcDigest,timeoutVoteSigningBytes,validateTimeoutPrefix} from '../reference_model/reference_model.mjs';
import {signNetworkMessage,verifyNetworkMessage} from './network_crypto.mjs';
import {matchesVote} from './checkpoint.mjs';
const tag='DOCKET-LOCAL-L1';
const next=s=>(BigInt(s.height)+1n).toString();
function need(b,s){if(!b)throw new Error('flight: '+s)}
const same=(x,y)=>canonicalize(x)===canonicalize(y);
const digests=p=>p.map(q=>q.qc_digest);
export function prepareMatches(p,v){
 const b=v?.body;
 return v?.type==='PREPARE' && b && b.epoch===p.body.epoch && b.height===p.body.height &&
 b.round===p.body.round && b.proposal_digest===p.digest && b.predecessor_state_root===p.body.predecessor_state_root;
}
function writeFile(f,bytes,mode){
 const fd=fs.openSync(f,mode,0o600);
 try{fs.writeFileSync(fd,bytes);fs.fsyncSync(fd)}finally{fs.closeSync(fd)}
}
function atomic(file,raw){
 const temp=file+'.next';
 writeFile(temp,raw,'w');
 for(let i=0;;i++){
  try{fs.renameSync(temp,file);break}
  catch(e){
   if(i>=6||!['EACCES','EPERM','EBUSY'].includes(e.code))throw e;
   Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,2<<i);
  }
 }
 need(fs.readFileSync(file,'utf8')===raw,'readback');
}
function empty(s,id,prefix=[]){
 return {owner:id,authority:authorizationHash(s),height:next(s),previous:s.state_root,prefix,proposal:null,prepare:null,lock:null,timeout:null};
}
export function provision(config){
 const d=path.resolve(config.data_dir);fs.mkdirSync(d,{recursive:true});
 need(!fs.readdirSync(d).length,'provision only an empty new directory');
 const s=config.genesis_state,id=config.identity_id;
 need(s.height==='0','genesis only');
 const entry=s.gamma.validators.find(m=>m.identity_id===id);
 const m=signNetworkMessage(tag,empty(s,id),id,config.private_key_pem);
 need(entry&&verifyNetworkMessage(m,entry.public_key_pem),'wrong local identity');
 writeFile(path.join(d,'inflight.json'),canonicalize(m)+'\n','wx');
}
export function checkFlight(s,record,id){
 const keys=new Map(s.gamma.validators.map(v=>[v.identity_id,v.public_key_pem]));
 function valid(m,t){return m?.type===t&&keys.has(m.signer_id)&&verifyNetworkMessage(m,keys.get(m.signer_id))}
 const b=record.body;
 need(valid(record,tag)&&record.signer_id===id&&b.owner===id&&b.height===next(s)&&b.previous===s.state_root&&b.authority===authorizationHash(s),'binding');
 need(Array.isArray(b.prefix),'prefix');
 validateTimeoutPrefix(s,b.prefix);
 const p=b.proposal;
 if(p){
  const h=p.body;
  need(valid(p,'PRE_PREPARE')&&p.signer_id===h.proposer&&h.epoch===s.gamma.epoch&&h.height===b.height&&h.predecessor_state_root===b.previous&&
    h.scheduler_root===schedulerRoot(s)&&h.round===String(b.prefix.length)&&same(digests(h.timeout_qcs),digests(b.prefix))&&h.proposer===currentProposer(s,h.timeout_qcs),'proposal');
  finalizeCommittedBlock(s,h);
  need(p.signer_id===id||b.prepare,'remote proposal without prepare');
 }
 if(b.prepare)need(p&&prepareMatches(p,b.prepare)&&b.prepare.signer_id===id&&valid(b.prepare,'PREPARE'),'prepare');
 if(b.lock){
  const {votes,commit}=b.lock;
  need(!b.timeout&&b.prepare&&p&&matchesVote(p,commit)&&commit.signer_id===id&&valid(commit,'COMMIT'),'commit');
  const ids=new Set();
  for(const v of votes){
   need(prepareMatches(p,v)&&valid(v,'PREPARE')&&!ids.has(v.signer_id),'prepare evidence');ids.add(v.signer_id);
  }
  need(ids.size>=Number(s.gamma.q)&&ids.has(id),'prepared quorum including self');
 }
 if(b.timeout){
  const v=b.timeout;const body=expectedTimeoutBody(s,b.prefix);
  need(!b.lock&&v.type==='TIMEOUT_VOTE'&&v.signer_id===id&&same(v.body,body)&&v.digest===timeoutQcDigest(body)&&
   crypto.verify(null,timeoutVoteSigningBytes(v.digest),keys.get(id),Buffer.from(v.signature,'base64')),'timeout');
 }
 return b;
}
export class Flight {
 constructor(config,state){
  this.id=config.identity_id;this.key=config.private_key_pem;
  this.file=path.resolve(config.data_dir,'inflight.json');
  const raw=fs.readFileSync(this.file,'utf8'),rec=JSON.parse(raw);
  need(raw===canonicalize(rec)+'\n','noncanonical file');
  const b=rec.body;
  if(b.height===state.height){
   // The checkpoint was committed first. Verify that this is the local,
   // now-superseded predecessor, never an arbitrary future view.
   const row=JSON.parse(fs.readFileSync(path.resolve(config.data_dir,'decisions.ndjson'),'utf8').trimEnd().split('\n').at(-1));
   const pub=state.gamma.validators.find(v=>v.identity_id===this.id)?.public_key_pem;
   need(rec.type===tag&&rec.signer_id===this.id&&b.owner===this.id&&verifyNetworkMessage(rec,pub)&&
     b.authority===authorizationHash(state)&&row.state_root===state.state_root&&row.proposal.body.height===b.height&&
     b.previous===row.proposal.body.predecessor_state_root,'stale flight without decision');
   this.save(state,empty(state,this.id));
  }else this.body=checkFlight(state,rec,this.id);
 }
 save(s,b){
  const rec=signNetworkMessage(tag,b,this.id,this.key);
  checkFlight(s,rec,this.id);
  atomic(this.file,canonicalize(rec)+'\n');this.body=b;
 }
 reset(s){
  need(this.body.height===s.height,'height handoff');
  this.save(s,empty(s,this.id));
 }
 advance(s,prefix){
  const b=this.body;
  need(b.height===next(s)&&prefix.length>b.prefix.length&&same(digests(prefix.slice(0,b.prefix.length)),digests(b.prefix)),'stale or divergent advance');
  validateTimeoutPrefix(s,prefix);
  // A timeout quorum disjoint in action from a commit at ANY lower
  // opportunity prevents a commit quorum there by honest intersection.
  this.save(s,empty(s,this.id,prefix));
 }
 proposed(s,p){
  const b=this.body;
  need(!b.timeout&&!b.prepare&&!b.lock&&(!b.proposal||b.proposal.digest===p.digest)&&p.signer_id===this.id,'proposal slot used');
  this.save(s,{...b,proposal:p});
 }
 prepared(s,p,v){
  const b=this.body;
  need(!b.timeout&&!b.lock&&!b.prepare&&(!b.proposal||b.proposal.digest===p.digest),'prepare slot used');
  this.save(s,{...b,proposal:p,prepare:v});
 }
 committed(s,p,commit,votes){
  const b=this.body;
  need(!b.lock&&!b.timeout&&b.prepare&&b.proposal.digest===p.digest,'commit slot used');
  const evidence=votes.filter(v=>prepareMatches(p,v)).sort((x,y)=>utf8Compare(x.signer_id,y.signer_id));
  this.save(s,{...b,lock:{commit,votes:evidence}});
 }
 expired(s,v){
  const b=this.body;
  need(!b.timeout&&!b.lock,'commit excludes timeout');
  this.save(s,{...b,timeout:v});
 }
}
