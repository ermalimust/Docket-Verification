// Replay signed decisions from the local scheduler trials in fresh local stores.
// No network, configuration secrets or original read/write directories needed.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import os from 'node:os';
import {gunzipSync} from 'node:zlib';
import {createHash} from 'node:crypto';
import {CheckpointStore} from './guarded/experiments/code/bft_prototype/checkpoint.mjs';
import {authorizationHash, stateRoot} from './guarded/experiments/code/reference_model/reference_model.mjs';
let journals=0,decisions=0,qcs=0,proofs=0;
for(const group of ['carry','slots','visibility','success']){
const source=fileURLToPath(new URL('../evidence/'+group+'/',import.meta.url));
const rows=fs.readFileSync(path.join(source,'runs.ndjson'),'utf8').trim().split(/\r?\n/).map(JSON.parse);
assert.equal(rows.length,({carry:30,slots:8,visibility:18,success:18})[group]);
const done=new Set();
for(const {file,sha256,rep,cycles,extra,silent,cap,scope} of rows){
  if(group==='carry'){
  assert.equal(file,'r'+rep+'_'+cycles+'_'+extra+'.ndjson.gz');
  assert(/^r[123]_[01248]_[01]\.ndjson\.gz$/.test(file) && !done.has(file));
  }else if(group==='slots'){
    assert.equal(file,'r'+rep+'_'+silent+'.ndjson.gz');
    assert(/^r[1234]_[01]\.ndjson\.gz$/.test(file) && !done.has(file));
  }else if(group==='success'){
    assert.equal(file,'r'+rep+'_'+silent+'.ndjson.gz');
    assert(/^r[1-6]_[012]\.ndjson\.gz$/.test(file) && !done.has(file));
  }else{
    assert.equal(file,'r'+rep+'_'+cap+'_'+scope+'.ndjson.gz');
    assert(/^r[123]_(1|64)_(one|others|all)\.ndjson\.gz$/.test(file) && !done.has(file));
  }
  const H=group==='carry'?15:group==='slots'?24:group==='success'?7+4*(11-silent):4+2*(4+cap);
  done.add(file);
  const bytes=fs.readFileSync(path.join(source,file));
  assert.equal(createHash('sha256').update(bytes).digest('hex'),sha256);
  const v=JSON.parse(gunzipSync(bytes));
  assert.deepEqual(v.job,group==='carry'?{rep,cycles,extra}:(group==='slots'||group==='success')?{rep,silent}:{rep,cap,scope});
  assert.equal(v.H,H);
  assert.deepEqual(v.records.map(r=>r.name),group==='success'?['v1','v2','v3','v4','v5','v6','v7']:['v1','v2','v3','v4']);
  assert.equal(authorizationHash(v.genesis),v.auth);
  for(const {name,journal,commits} of v.records){
    const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'checkCarry_'));
    try{
      fs.writeFileSync(path.join(tmp,'decisions.ndjson'),journal.map(x=>JSON.stringify(x)+'\n').join(''),{flag:'wx'});
      const events=[];
      const cp=new CheckpointStore(tmp,name,v.genesis,(kind,e)=>{
        if(kind==='COMMITTED'){
          assert(e.recovered);
          events.push({h:+e.height,round:+e.round,author:e.proposer,root:e.state_root,digest:e.proposal_digest});
        }
      });
      const end=cp.recover();
      assert.equal(end.height,String(H));
      assert.equal(stateRoot(end),v.observations.at(-1).root);
      assert.equal(authorizationHash(end),v.auth);
      assert.deepEqual(events,commits);
      assert.deepEqual(commits,v.records[0].commits);
      assert.equal(events.length,H);
      ++journals;decisions+=events.length;
      for(const row of journal.slice(1)){
        qcs+=row.proposal.body.timeout_qcs.length;
        proofs+=row.votes.length;
      }
    }finally{
      assert(path.dirname(path.resolve(tmp))===path.resolve(os.tmpdir()) && path.basename(tmp).startsWith('checkCarry_'));
      fs.rmSync(tmp,{recursive:true,force:true});
    }
  }
}
  if(group==='carry')assert(journals===120 && decisions===1800 && qcs===1440 && proofs===5400);
  if(group==='slots')assert(journals===152 && decisions===2568 && qcs===1520 && proofs===7704);
  if(group==='visibility')assert(journals===224 && decisions===8112 && qcs===1520 && proofs===24336);
}
assert(journals===350 && decisions===14034 && qcs===2024 && proofs===53946);
console.log(JSON.stringify({journals,decisions,timeoutCertificates:qcs,commitVotes:proofs,status:'PASS'}));
