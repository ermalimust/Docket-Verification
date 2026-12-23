import childProcess from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  authorizationHash,
  createGenesis,
  generateSigningIdentity,
  signWorkAdmission
} from "../code/reference_model/reference_model.mjs";
import { controlRequestHeaders, createControlToken, replicaEnvironment } from "./control_auth.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..", "..");
const controlToken = createControlToken();
const args = process.argv.slice(2);
const mode = args[args.indexOf("--mode") + 1] ?? "all-withholding";
if (!new Set(["all-withholding", "longrun"]).has(mode)) throw new Error(`unknown mode ${mode}`);
const targetHeight = mode === "longrun"
  ? BigInt(args.includes("--target-height") ? args[args.indexOf("--target-height") + 1] : "10000")
  : 1n;
if (targetHeight < 1n) throw new Error("target height must be positive");

const evidenceName = mode === "longrun" ? "network-longrun-01" : "network-all-withholding-01";
const evidenceDir = path.join(root, "experiments", "runs", "rc7", evidenceName);
const runDir = path.join(evidenceDir, "run");
const basePort = mode === "longrun" ? 19201 : 19211;
const timeoutMs = mode === "longrun" ? 1000 : 80;
const validators = ["v1", "v2", "v3", "v4"].map(generateSigningIdentity);
const policy = generateSigningIdentity("policy-main");
const genesis = createGenesis({
  validators: validators.map(({ identity_id, public_key_pem }) => ({ identity_id, public_key_pem })),
  policyAuthorities: [{ policy_id: policy.identity_id, public_key_pem: policy.public_key_pem }],
  f: 1,
  q: 3
});
const peers = validators.map((entry, index) => ({ identity_id: entry.identity_id, port: basePort + index }));

function cleanRunData() {
  fs.mkdirSync(runDir, { recursive: true });
  for (const peer of peers) {
    const dir = path.join(runDir, peer.identity_id);
    fs.mkdirSync(dir, { recursive: true });
    for (const name of ["state.json", "state.json.tmp", "decisions.ndjson", "events.ndjson", "metrics.json", "stdout.log", "stderr.log"]) {
      const file = path.join(dir, name);
      if (fs.existsSync(file)) fs.rmSync(file);
    }
  }
}
cleanRunData();

for (const [index, validator] of validators.entries()) {
  const config = {
    identity_id: validator.identity_id,
    port: peers[index].port,
    peers,
    private_key_pem: validator.private_key_pem,
    genesis_state: genesis,
    timeout_ms: String(timeoutMs),
    enable_timeout_recovery: true,
    silent_heights: mode === "all-withholding" ? ["2"] : [],
    auto_drive_until_height: mode === "longrun" ? targetHeight.toString() : null,
    data_dir: path.join(runDir, validator.identity_id)
  };
  fs.writeFileSync(path.join(runDir, `${validator.identity_id}.config.json`), `${JSON.stringify(config, null, 2)}\n`, "utf8");
}

const children = [];
for (const peer of peers) {
  const dir = path.join(runDir, peer.identity_id);
  const stdout = fs.openSync(path.join(dir, "stdout.log"), "a");
  const stderr = fs.openSync(path.join(dir, "stderr.log"), "a");
  children.push(childProcess.spawn(process.execPath, [
    path.join(root, "experiments", "code", "bft_prototype", "replica.mjs"),
    "--config",
    path.join(runDir, `${peer.identity_id}.config.json`)
  ], { env: replicaEnvironment(controlToken), stdio: ["ignore", stdout, stderr], windowsHide: true }));
}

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

async function statuses() {
  return Promise.all(peers.map((peer) => request(peer, "/status")));
}

async function waitFor(predicate, timeout, label) {
  const started = Date.now();
  let last;
  while (Date.now() - started < timeout) {
    try {
      last = await predicate();
      if (last) return last;
    } catch {
      // Startup and in-flight commits can temporarily make peers unavailable.
    }
    await new Promise((resolve) => setTimeout(resolve, mode === "longrun" ? 100 : 20));
  }
  throw new Error(`timeout waiting for ${label}; last=${JSON.stringify(last)}`);
}

async function stopAll() {
  await Promise.all(peers.map((peer) => request(peer, "/control/stop", "POST", {}).catch(() => null)));
  await Promise.all(children.map((child) => new Promise((resolve) => {
    if (child.exitCode !== null) resolve();
    else {
      child.once("exit", resolve);
      setTimeout(() => {
        if (child.exitCode === null) child.kill("SIGTERM");
      }, 2000);
    }
  })));
}

function reconstructEvents(peer) {
  const eventPath = path.join(runDir, peer.identity_id, "events.ndjson");
  const events = fs.readFileSync(eventPath, "utf8").split(/\r?\n/).filter(Boolean).map((line) => JSON.parse(line));
  const commits = events.filter((entry) => entry.type === "COMMITTED");
  const timeoutQcs = events.filter((entry) => entry.type === "TIMEOUT_QC_ACCEPTED");
  const boundaries = events.filter((entry) => entry.type === "NO_PROPOSER_BOUNDARY");
  const cycleResets = events.filter((entry) => entry.type === "TIMEOUT_CYCLE_RESET");
  return {
    committed_events: commits.length,
    last_committed_height: commits.at(-1)?.height ?? null,
    last_committed_state_root: commits.at(-1)?.state_root ?? null,
    timeout_qc_events: timeoutQcs.length,
    no_proposer_boundary_events: boundaries.length,
    timeout_cycle_reset_events: cycleResets.length
  };
}

function longrunWork() {
  return signWorkAdmission({
    version: "accuchain-rc7-work-v1",
    epoch: "1",
    subject_validator: "v1",
    policy_id: "policy-main",
    replay_domain: "network-longrun",
    semantic_commitment: crypto.createHash("sha256").update("network-longrun-semantic-A").digest("hex"),
    amount: "8",
    source_height: "0",
    expiry_height: targetHeight.toString(),
    payload_digest: crypto.createHash("sha256").update("network-longrun-payload-A").digest("hex"),
    binding_digest: crypto.createHash("sha256").update("network-longrun-binding-v1").digest("hex"),
    submitter_nonce: "network-longrun-nonce-A"
  }, policy.private_key_pem);
}

let result;
try {
  await waitFor(async () => {
    const all = await statuses();
    return all.every((status) => status.ready && status.height === "0") ? all : false;
  }, 10000, "replicas ready");

  if (mode === "longrun") {
    const work = longrunWork();
    await Promise.all(peers.map((peer) => request(peer, "/client/work", "POST", work)));
    const started = Date.now();
    await Promise.all(peers.map((peer) => request(peer, "/control/drive", "POST", {})));
    const finalStatuses = await waitFor(async () => {
      const all = await statuses();
      return all.every((status) => status.height === targetHeight.toString()) ? all : false;
    }, 15 * 60 * 1000, `height ${targetHeight}`);
    const elapsedMs = Date.now() - started;
    const roots = new Set(finalStatuses.map((status) => status.state_root));
    const auth = new Set(finalStatuses.map((status) => status.authorization_hash));
    const proposers = new Set(finalStatuses.map((status) => status.current_proposer));
    if (roots.size !== 1 || auth.size !== 1 || proposers.size !== 1) throw new Error("long-run replica disagreement");
    if ([...auth][0] !== authorizationHash(genesis)) throw new Error("long-run authorization projection changed");
    if (!finalStatuses.every((status) => status.work_balances.v1 === "8" && status.consumed_nullifiers === 1 &&
      status.metrics.commits === Number(targetHeight))) {
      throw new Error("long-run work/nullifier/commit counter mismatch");
    }
    const reconstruction = Object.fromEntries(peers.map((peer) => [peer.identity_id, reconstructEvents(peer)]));
    if (!Object.values(reconstruction).every((entry) => entry.committed_events === Number(targetHeight) &&
      entry.last_committed_height === targetHeight.toString() && entry.last_committed_state_root === [...roots][0])) {
      throw new Error("raw event reconstruction mismatch");
    }
    result = {
      schema_version: "rc7-network-longrun-result-1",
      status: "PASS",
      replicas: peers.length,
      quorum: 3,
      target_height: targetHeight.toString(),
      committed_heights_all_replicas: targetHeight.toString(),
      elapsed_ms: elapsedMs,
      aggregate_commit_rate_per_s: Number(targetHeight) * 1000 / elapsedMs,
      final_state_root: [...roots][0],
      authorization_hash: [...auth][0],
      work_balance_v1: "8",
      consumed_nullifiers: 1,
      agreed_next_proposer: [...proposers][0],
      raw_log_reconstruction: reconstruction,
      scope_warning: "Single-host four-process durability/load smoke; not a throughput benchmark."
    };
  } else {
    await Promise.all(peers.map((peer) => request(peer, "/control/silent", "POST", { heights: [] })));
    await Promise.all(peers.map((peer) => request(peer, "/control/drive", "POST", {})));
    const afterOne = await waitFor(async () => {
      const all = await statuses();
      return all.every((status) => status.height === "1") ? all : false;
    }, 10000, "healthy height 1");
    const committedRoot = afterOne[0].state_root;
    await Promise.all(peers.map((peer) => request(peer, "/control/silent", "POST", { heights: ["2"] })));
    await Promise.all(peers.map((peer) => request(peer, "/control/drive", "POST", {})));
    const cycleReset = await waitFor(async () => {
      const all = await statuses();
      return all.every((status) => status.height === "1" && status.timeout_prefix_length === 4 &&
        status.timeout_cycle === "1" && status.timeout_cycle_position === "0" &&
        status.current_proposer !== null) ? all : false;
    }, 10000, "certificate-bound cycle reset");
    if (!cycleReset.every((status) => status.state_root === committedRoot && status.metrics.commits === 1)) {
      throw new Error("cycle reset mutated committed state or fabricated a commit");
    }
    await Promise.all(peers.map((peer) => request(peer, "/control/silent", "POST", { heights: [] })));
    await Promise.all(peers.map((peer) => request(peer, "/control/drive", "POST", {})));
    const recovered = await waitFor(async () => {
      const all = await statuses();
      return all.every((status) => status.height === "2") ? all : false;
    }, 10000, "post-reset responsive proposer commit");
    const reconstruction = Object.fromEntries(peers.map((peer) => [peer.identity_id, reconstructEvents(peer)]));
    if (!Object.values(reconstruction).every((entry) => entry.committed_events === 2 &&
      entry.timeout_qc_events >= 4 && entry.timeout_cycle_reset_events >= 1 &&
      entry.no_proposer_boundary_events === 0)) {
      throw new Error("cycle-reset raw event reconstruction mismatch");
    }
    result = {
      schema_version: "rc7-network-cycle-reset-result-2",
      status: "PASS",
      replicas: peers.length,
      quorum: 3,
      committed_height_before_attack: "1",
      certified_timeouts_before_reset: 4,
      cycle_after_reset: "1",
      proposer_after_reset: cycleReset[0].current_proposer,
      committed_height_after_responsiveness_restored: "2",
      stable_state_root: committedRoot,
      authorization_hash_before_reset: cycleReset[0].authorization_hash,
      authorization_hash_after_recovery: recovered[0].authorization_hash,
      permanent_exhaustion: false,
      raw_log_reconstruction: reconstruction,
      scope_warning: "Single-host four-process pre-stabilization withholding and certificate-cycle recovery test."
    };
  }

  fs.mkdirSync(evidenceDir, { recursive: true });
  fs.writeFileSync(path.join(evidenceDir, "RESULT.json"), `${JSON.stringify(result, null, 2)}\n`, "utf8");
  process.stdout.write(`${JSON.stringify(result)}\n`);
} finally {
  await stopAll();
}
