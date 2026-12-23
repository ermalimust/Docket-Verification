// Called by kit.py only in a fresh, private experiment directory.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  createGenesis,
  generateSigningIdentity,
  stateRoot
} from "../code/reference_model/reference_model.mjs";
import { createControlToken } from "./control_auth.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..", "..");

function argValue(flag, fallback) {
  const i = process.argv.indexOf(flag);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}

let ips = [];
if (process.argv.includes("--inventory")) throw Error("use kit.py stage to validate the eight private roles");
if (process.argv.includes("--local")) {
  // Self-test on one host: synthesize N loopback validators (default 4).
  const count = Number.parseInt(argValue("--n", "4"), 10);
  ips = Array.from({ length: count }, () => "127.0.0.1");
} else {
  ips = argValue("--ips", "").split(",").map((s) => s.trim()).filter(Boolean);
}
if (!process.argv.includes("--local")) {
  const internal = x => {
    if (!/^\d{1,3}(\.\d{1,3}){3}$/.test(x)) return false;
    const o=x.split(".").map(Number);
    return o.every(i=>i<256) && o.join(".")===x &&
      (o[0]===10 || o[0]===172 && o[1]>=16 && o[1]<=31 || o[0]===192 && o[1]===168);
  };
  if (new Set(ips).size!==7 || !ips.every(internal)) throw Error("need seven different private IPv4 endpoints");
}

const port = Number.parseInt(argValue("--port", "19400"), 10);
const timeoutMs = Number.parseInt(argValue("--timeout-ms", "1500"), 10);
const outDir = argValue("--out", path.join(root, "deploy", "out"));
if(!process.argv.includes('--out')||ips.length!==7)throw Error('a new output and seven validators are required');
fs.mkdirSync(outDir, { recursive: false, mode: 0o700 });
const controlTokenPath = path.join(outDir, "control-token.txt");

const n = ips.length;
const f = Math.floor((n - 1) / 3);
const q = 2 * f + 1;
if (!(2 * q > n + f)) throw new Error(`profile n=${n},f=${f},q=${q} lacks honest intersection`);
if (q > n - f) throw new Error(`profile n=${n},f=${f},q=${q} cannot form a timeout QC without Byzantine votes`);

const validators = Array.from({ length: n }, (_, i) => generateSigningIdentity(`v${i + 1}`));
const policy = generateSigningIdentity("policy-main");

const genesis = createGenesis({
  validators: validators.map(({ identity_id, public_key_pem }) => ({ identity_id, public_key_pem })),
  policyAuthorities: [{ policy_id: "policy-main", public_key_pem: policy.public_key_pem }],
  f,
  q,
  parameters: { baseline_weight: 1, weight_cap: 64, g_max: 16, semantic_replay_protection: true, work_weighted_scheduling: true }
});
genesis.state_root = stateRoot(genesis);

// Peers carry real host:port so replicas dial each other across regions. On real
// VMs each validator owns a machine, so all share the same port. With --local
// (self-test on one host) we keep 127.0.0.1 and increment the port per validator.
const local = process.argv.includes("--local");
const peers = validators.map((v, i) => ({
  identity_id: v.identity_id,
  host: local ? "127.0.0.1" : ips[i],
  port: local ? port + i : port
}));

for (const [i, v] of validators.entries()) {
  const config = {
    identity_id: v.identity_id,
    port: peers[i].port,
    bind_host: peers[i].host,
    peers,
    private_key_pem: v.private_key_pem,
    genesis_state: genesis,
    timeout_ms: String(timeoutMs),
    enable_timeout_recovery: true,
    network_delay_ms: "0",
    network_jitter_ms: "0",
    // Continuous block production for the whole open-loop run; the load generator
    // controls offered rate, the cluster keeps proposing until this height.
    auto_drive_until_height: String(argValue("--drive-until", "1000000")),
    // Bound block size so increasing offered load does not inflate a proposal
    // until cross-region propagation stalls the round. This keeps the load axis
    // comparable across the ordered trace.
    max_block_work: String(argValue("--max-block-work", "20")),
    silent_heights: [],
    data_dir: "./data"
  };
  fs.writeFileSync(path.join(outDir, `${v.identity_id}.config.json`), JSON.stringify(config, null, 2) + "\n",{flag:"wx",mode:0o600});
}

fs.writeFileSync(path.join(outDir, "genesis.json"), JSON.stringify(genesis, null, 2) + "\n");
fs.writeFileSync(path.join(outDir, "policy-key.json"), JSON.stringify(policy, null, 2) + "\n",{flag:"wx",mode:0o600});
fs.writeFileSync(controlTokenPath, `${createControlToken()}\n`, { encoding: "utf8", mode: 0o600 });
fs.chmodSync(controlTokenPath, 0o600);
const targets = peers.map((p) => `${p.host}:${p.port}`);
fs.writeFileSync(path.join(outDir, "targets.txt"), targets.join(",") + "\n");

process.stdout.write(JSON.stringify({
  status: "CONFIGS_WRITTEN",
  n,
  f,
  q,
  local, roles: n+1
}, null, 2) + "\n");
