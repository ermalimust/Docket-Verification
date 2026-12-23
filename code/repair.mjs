// Runs only on a new staged directory prepared by repair.py.
// Never loads a validator private key or connects to a peer.
import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";
import { CheckpointStore } from "./experiments/code/bft_prototype/checkpoint.mjs";
import { authorizationHash } from "./experiments/code/reference_model/reference_model.mjs";
const [directory,identity,genesisPath,height,expected]=process.argv.slice(2);
const genesis=JSON.parse(fs.readFileSync(genesisPath,"utf8"));
const events=path.join(directory,"events.ndjson");
const store=new CheckpointStore(directory,identity,genesis,(type,fields)=>{
  fs.appendFileSync(events,JSON.stringify({ts_ms:Date.now(),identity_id:identity,type,...fields})+"\n",{flush:true});
});
const s=store.recover(); // Full signature, context, transition and local image checks.
assert.equal(s.height,height);
assert.equal(s.state_root,expected);
assert.equal(authorizationHash(s),authorizationHash(genesis));
assert.equal(store.lastStored,store.lastJournaled);
const again=new CheckpointStore(directory,identity,genesis,()=>{throw new Error("unstable second reconstruction");});
const stable=again.recover();
assert.equal(stable.state_root,s.state_root);
console.log(JSON.stringify({height:s.height,state_root:s.state_root,authorization_hash:authorizationHash(s)}));
