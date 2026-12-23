// Research-only fixture. Run from scheduler.py in an isolated empty directory.
import childProcess from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  authorizationHash,
  createGenesis,
  signWorkAdmission
} from "../code/reference_model/reference_model.mjs";
import { controlRequestHeaders, createControlToken, replicaEnvironment } from "./control_auth.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..", "..");
const arm=process.env.DOCKET_BENCH;
const scenario=process.env.DOCKET_SCENARIO;
const delayed=scenario==="asymmetric";
const TARGET_HEIGHT=BigInt(process.env.DOCKET_HEIGHT);
const BASELINE=arm==="lowcap"?2:1;
const CAP=arm==="lowcap"?3:64;
const silent=Array.from({length:Number(TARGET_HEIGHT)},(_,i)=>i+1).filter(h=>delayed && h%5===0).map(String);
function identity(id) {
  const seed = crypto.createHash("sha256").update(`censorship-study|${id}`).digest();
  const privateKey = crypto.createPrivateKey({
    key: Buffer.concat([Buffer.from("302e020100300506032b657004220420", "hex"), seed]),
    format: "der",
    type: "pkcs8"
  });
  return {
    identity_id: id,
    public_key_pem: crypto.createPublicKey(privateKey).export({ type: "spki", format: "pem" }).toString(),
    private_key_pem: privateKey.export({ type: "pkcs8", format: "pem" }).toString()
  };
}
const controlToken = createControlToken();
const evidenceDir = path.join(root, "experiments", "runs", "rc7", "censorship-network-01");
const runDir = path.join(evidenceDir, "run");
const basePort = 19341;
const validators = ["v1", "v2", "v3", "v4"].map(identity);
const policy = identity("policy-main");
const genesis = createGenesis({
  validators: validators.map(({ identity_id, public_key_pem }) => ({ identity_id, public_key_pem })),
  policyAuthorities: [{ policy_id: policy.identity_id, public_key_pem: policy.public_key_pem }],
  f: 1,
  q: 3,
  parameters: {
    baseline_weight: BASELINE,
    weight_cap: CAP,
    g_max: 16,
    semantic_replay_protection: true,
    work_weighted_scheduling: true
  }
});
const genesisAuthorization = authorizationHash(genesis);
const peers = validators.map((entry, index) => ({ identity_id: entry.identity_id, port: basePort + index }));

fs.mkdirSync(runDir, { recursive: true });
for (const [index, validator] of validators.entries()) {
  const config = {
    identity_id: validator.identity_id,
    port: peers[index].port,
    peers,
    private_key_pem: validator.private_key_pem,
    genesis_state: genesis,
    timeout_ms: "250",
    network_delay_ms: delayed ? (index===0 ? "9" : "1") : "0",
    enable_timeout_recovery: true,
    silent_heights: index===0 ? silent : [],
    auto_drive_until_height: null,
    data_dir: path.join(runDir, validator.identity_id)
  };
  fs.writeFileSync(path.join(runDir, `${validator.identity_id}.config.json`), `${JSON.stringify(config, null, 2)}\n`, "utf8");
}

const children = peers.map((peer) => {
  const dir = path.join(runDir, peer.identity_id);
  fs.mkdirSync(dir,{recursive:true});
  return childProcess.spawn(process.execPath, [
    path.join(root, "experiments", "code", "bft_prototype", "replica.mjs"),
    "--config",
    path.join(runDir, `${peer.identity_id}.config.json`)
  ], {
    env: {...replicaEnvironment(controlToken), DOCKET_BENCH:arm},
    stdio: ["ignore", fs.openSync(path.join(dir, "stdout.log"), "a"), fs.openSync(path.join(dir, "stderr.log"), "a")],
    windowsHide: true
  });
});

async function request(peer, endpoint, method = "GET", body = undefined) {
  const includeJson = body !== undefined;
  const response = await fetch(`http://127.0.0.1:${peer.port}${endpoint}`, {
    method,
    headers: endpoint.startsWith("/control/")
      ? controlRequestHeaders(controlToken, includeJson)
      : (includeJson ? { "content-type": "application/json" } : {}),
    body: body === undefined ? undefined : JSON.stringify(body)
  });
  const json = await response.json();
  if (!response.ok) throw new Error(`${peer.identity_id} ${endpoint}: ${JSON.stringify(json)}`);
  return json;
}

const statuses = () => Promise.all(peers.map((peer) => request(peer, "/status")));

async function waitFor(predicate, timeout, label) {
  const started = Date.now();
  let last;
  while (Date.now() - started < timeout) {
    try {
      last = await predicate();
      if (last) return last;
    } catch {
      // Peers are briefly unavailable during startup and in-flight commits.
    }
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
  throw new Error(`timeout waiting for ${label}; last=${JSON.stringify(last)}`);
}

async function stopAll() {
  await Promise.all(peers.map((peer) => request(peer, "/control/stop", "POST", {}).catch(() => null)));
  await Promise.all(children.map((child) => new Promise((resolve) => {
    if (child.exitCode !== null) resolve();
    else {
      child.once("exit", resolve);
      setTimeout(() => { if (child.exitCode === null) child.kill("SIGTERM"); }, 3000).unref();
    }
  })));
}

function item(h) {
  const digest=s=>crypto.createHash("sha256").update(s+"#"+h).digest("hex");
  return signWorkAdmission({
    version:"accuchain-rc7-work-v1",epoch:"1",subject_validator:h<=48?"v1":"v2",
    policy_id:"policy-main",replay_domain:"scheduler-comparison",
    semantic_commitment:digest("job"),amount:"1",source_height:"0",
    expiry_height:"120",payload_digest:digest("payload"),binding_digest:digest("binding"),
    submitter_nonce:"nonce-"+h
  },policy.private_key_pem);
}
const eventFiles=peers.map(p=>path.join(runDir,p.identity_id,"events.ndjson"));
const offsets=new Array(peers.length).fill(0);
function latest(i) {
  const file=eventFiles[i];
  const fd=fs.openSync(file,"r");
  let bytes;
  try {
    const len=fs.fstatSync(fd).size-offsets[i];
    if(!len)return;
    bytes=Buffer.alloc(len);
    if(fs.readSync(fd,bytes,0,len,offsets[i])!==len)return;
  } finally {fs.closeSync(fd);}
  const end=bytes.lastIndexOf(10);
  if(end<0)return;
  offsets[i]+=end+1;
  for(const row of bytes.toString("utf8",0,end).split("\n")){
    const e=JSON.parse(row);
    if(e.type==="PERSIST_FAILED")throw new Error("persistence failure");
    if(e.type==="COMMITTED")return e;
  }
}
try{
  fs.mkdirSync("views");
  let all=await waitFor(async()=>{
    const s=await statuses();
    return s.every(x=>x.ready && x.height==="0")?s:false;
  },20000,"initialization");
  let r=1;
  for(let h=1;h<=Number(TARGET_HEIGHT);h++){
    const proposal=all[0].current_proposer;
    if(!all.every(x=>x.current_proposer===proposal))throw new Error("before proposer");
    const claim=item(h);
    const t=performance.now();
    if(arm!=="oracle")await Promise.all(peers.map(p=>request(p,"/client/work","POST",claim)));
    await Promise.all(peers.map(p=>request(p,"/control/drive","POST",{})));
    const ev=[null,null,null,null];
    while(!ev.every(Boolean)){
      for(let i=0;i<4;i++)if(!ev[i])ev[i]=latest(i);
      if(performance.now()-t>5000)throw new Error("step timeout "+h);
      if(!ev.every(Boolean))await new Promise(resolve=>setTimeout(resolve,1));
    }
    const dt=performance.now()-t;
    const point=ev[0];
    if(!ev.every(x=>Number(x.height)===h && x.state_root===point.state_root &&
      x.round===point.round && x.proposal_digest===point.proposal_digest && x.proposer===point.proposer)){
        throw new Error("mismatched observation");
    }
    r+=1+Number(point.round);
    const view={height:h,r,signers:point.commit_signers,author:point.proposer};
    fs.writeFileSync("views/"+h+".json",JSON.stringify(view));
    all=await statuses();
    if(!all.every(x=>x.ready && x.height===String(h) && x.state_root===point.state_root &&
      x.authorization_hash===genesisAuthorization && x.consumed_nullifiers===(arm==="oracle"?0:h)))throw new Error("state control");
    console.log(JSON.stringify({h,first:proposal,author:point.proposer,round:Number(point.round),
      elapsed_ms:Number(dt.toFixed(4)),signers:point.commit_signers.join(" "),root:point.state_root,
      claims:arm==="oracle"?0:1,work_id:arm==="oracle"?"":claim.work_id,
      signature_checks:all.reduce((s,x)=>s+x.metrics.signatures_verified,0)}));
  }
} finally {await stopAll();}
