// Loaded only by run.mjs in a disposable child, after the actual rename.
import fs from 'node:fs';
import path from 'node:path';
const rename=fs.renameSync;
const phase=process.env.DOCKET_TEST_CUT, root=process.env.DOCKET_TEST_DIR;
if(!['prepare','commit','timeout','handoff','prefix'].includes(phase)||!root||!/DocketLock_/.test(root))throw Error("local test only");
fs.renameSync=function(a,b){
  const result=rename(a,b);
  if(path.dirname(path.resolve(b))!==root)return result;
  let cut=phase==='handoff'&&path.basename(b)==='state.json'&&JSON.parse(fs.readFileSync(b,'utf8')).height==='1';
  if(path.basename(b)==='inflight.json'){
    const s=JSON.parse(fs.readFileSync(b,'utf8')).body;
    cut=s.height==='1'&&({prepare:!!s.prepare,commit:!!s.lock,timeout:!!s.timeout,prefix:s.prefix.length===1})[phase];
  }
  if(cut){
    fs.writeFileSync(path.join(root,'paused'),phase,{flag:'wx',flush:true});
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,45000);
    throw Error("test deadline");
  }
  return result;
};
