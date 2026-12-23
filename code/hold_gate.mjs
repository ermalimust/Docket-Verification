// Preload in one disposable local process, only for the file-sharing demo.
// This barrier never manufactures a write error. The original append reaches
// the filesystem while the driver holds the Windows handle.
import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";
const work=process.cwd();
assert(path.basename(work).startsWith("dkt_os_"));
const target=process.env.WAIT_FOR_EVENT;
assert(["DECIDED","COMMITTED"].includes(target));
const file=path.join(work,"experiments","runs","rc7","censorship-network-01","run","v1","events.ndjson");
const original=fs.appendFileSync;
let once=false;
fs.appendFileSync=function(destination, data,...opts) {
  if (!once && destination===file && typeof data==="string"){
    const record=JSON.parse(data);
    if(record.type===target && record.identity_id==="v1" && record.height==="1190"){
      once=true;
      fs.writeFileSync("at-append",target,{flag:"wx"});
      const limit=Date.now()+15000;
      const signal=new Int32Array(new SharedArrayBuffer(4));
      while(!fs.existsSync("handle-open")){
        if(Date.now()>limit)throw new Error("no sharing handle opened");
        Atomics.wait(signal,0,0,3);
      }
      fs.appendFileSync=original;
    }
  }
  return original.call(this,destination,data,...opts);
};
