import childProcess from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  createGenesis,
  currentProposer,
  generateSigningIdentity,
  schedulerRoot,
  signWorkAdmission
} from "../code/reference_model/reference_model.mjs";
import { signNetworkMessage } from "../code/bft_prototype/network_crypto.mjs";
import { controlRequestHeaders, createControlToken, replicaEnvironment } from "./control_auth.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..", "..");
const controlToken = createControlToken();
const evidenceDir = path.join(root, "experiments", "runs", "rc7", "network-smoke-01");
const runDir = path.join(evidenceDir, "run");
fs.mkdirSync(runDir, { recursive: true });

const validators = ["v1", "v2", "v3", "v4"].map(generateSigningIdentity);
const policy = generateSigningIdentity("policy-main");
const publicValidators = validators.map(({ identity_id, public_key_pem }) => ({ identity_id, public_key_pem }));
const genesis = createGenesis({
  validators: publicValidators,
  policyAuthorities: [{ policy_id: "policy-main", public_key_pem: policy.public_key_pem }],
  f: 1,
  q: 3,
  parameters: { baseline_weight: 1, weight_cap: 64, g_max: 16 }
});
const peers = validators.map((entry, index) => ({ identity_id: entry.identity_id, port: 19101 + index }));

function cleanRunData() {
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
  const peer = peers[index];
  const config = {
    identity_id: validator.identity_id,
    port: peer.port,
    peers,
    private_key_pem: validator.private_key_pem,
    genesis_state: genesis,
    timeout_ms: "300",
    silent_heights: [],
    data_dir: path.join(runDir, validator.identity_id)
  };
  fs.writeFileSync(path.join(runDir, `${validator.identity_id}.config.json`), JSON.stringify(config, null, 2) + "\n", "utf8");
}

const children = [];
function spawnReplicas() {
  for (const peer of peers) {
    const dir = path.join(runDir, peer.identity_id);
    const out = fs.openSync(path.join(dir, "stdout.log"), "a");
    const err = fs.openSync(path.join(dir, "stderr.log"), "a");
    const child = childProcess.spawn(process.execPath, [
      path.join(root, "experiments", "code", "bft_prototype", "replica.mjs"),
      "--config",
      path.join(runDir, `${peer.identity_id}.config.json`)
    ], { env: replicaEnvironment(controlToken), stdio: ["ignore", out, err], windowsHide: true });
    children.push(child);
  }
}

function verifyTokenlessStartupFailsClosed() {
  const tokenless = childProcess.spawnSync(process.execPath, [
    path.join(root, "experiments", "code", "bft_prototype", "replica.mjs"),
    "--config",
    path.join(runDir, "v1.config.json")
  ], {
    env: { ...process.env, ACCUCHAIN_CONTROL_TOKEN: "" },
    encoding: "utf8",
    windowsHide: true
  });
  if (tokenless.status === 0 || !tokenless.stderr.includes("ACCUCHAIN_CONTROL_TOKEN must contain at least 32 bytes")) {
    throw new Error("replica did not fail closed when the control token was absent");
  }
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

async function expectControlUnauthorized(peer, endpoint, authorization = undefined) {
  const headers = { "content-type": "application/json" };
  if (authorization !== undefined) headers.authorization = authorization;
  const response = await fetch(`http://127.0.0.1:${peer.port}${endpoint}`, {
    method: "POST",
    headers,
    body: "{}"
  });
  const json = await response.json();
  if (response.status !== 401 || json.error !== "unauthorized") {
    throw new Error(`${peer.identity_id} ${endpoint} did not reject unauthorized control access`);
  }
}

async function expectRejected(peer, endpoint, body) {
  const response = await fetch(`http://127.0.0.1:${peer.port}${endpoint}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body)
  });
  const json = await response.json();
  if (response.ok) throw new Error(`${peer.identity_id} unexpectedly accepted invalid message`);
  return json;
}

async function waitFor(predicate, timeoutMs, label) {
  const start = Date.now();
  let last;
  while (Date.now() - start < timeoutMs) {
    try {
      last = await predicate();
      if (last) return last;
    } catch {
      // Replica startup and transient round changes are expected while polling.
    }
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  throw new Error(`timeout waiting for ${label}; last=${JSON.stringify(last)}`);
}

async function statuses() {
  return Promise.all(peers.map((peer) => request(peer, "/status")));
}

async function waitHeight(height) {
  return waitFor(async () => {
    const all = await statuses();
    return all.every((status) => status.height === String(height)) ? all : false;
  }, 15000, `all replicas at height ${height}`);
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

function signedWork() {
  const commitment = crypto.createHash("sha256").update("network-smoke-semantic-A").digest("hex");
  return signWorkAdmission({
    version: "accuchain-rc7-work-v1",
    epoch: "1",
    subject_validator: "v1",
    policy_id: "policy-main",
    replay_domain: "network-smoke",
    semantic_commitment: commitment,
    amount: "8",
    source_height: "0",
    expiry_height: "10",
    payload_digest: crypto.createHash("sha256").update("network-smoke-payload").digest("hex"),
    binding_digest: crypto.createHash("sha256").update("network-smoke-binding").digest("hex"),
    submitter_nonce: "network-smoke-nonce-A"
  }, policy.private_key_pem);
}

function signedSemanticReplay(original) {
  return signWorkAdmission({
    version: "accuchain-rc7-work-v1",
    epoch: "1",
    subject_validator: "v1",
    policy_id: "policy-main",
    replay_domain: original.replay_domain,
    semantic_commitment: original.semantic_commitment,
    amount: "8",
    source_height: "0",
    expiry_height: "10",
    payload_digest: crypto.createHash("sha256").update("network-smoke-payload-reencoded").digest("hex"),
    binding_digest: original.binding_digest,
    submitter_nonce: "network-smoke-nonce-A-reencoded"
  }, policy.private_key_pem);
}

let result;
try {
  verifyTokenlessStartupFailsClosed();
  spawnReplicas();
  await waitFor(async () => {
    const all = await statuses();
    return all.length === 4 && all.every((status) => status.ready) ? all : false;
  }, 10000, "replicas ready");

  for (const endpoint of ["/control/drive", "/control/silent", "/control/stop"]) {
    await expectControlUnauthorized(peers[0], endpoint);
  }
  await expectControlUnauthorized(peers[0], "/control/drive", "Bearer incorrect-control-token");

  const work = signedWork();
  const invalidWork = JSON.parse(JSON.stringify(work));
  invalidWork.amount = "9";
  const initialProposer = currentProposer(genesis);
  const initialIdentity = validators.find((entry) => entry.identity_id === initialProposer);
  const invalidProposalBody = {
    epoch: genesis.gamma.epoch,
    height: "1",
    round: "0",
    proposer: initialProposer,
    predecessor_state_root: genesis.state_root,
    scheduler_root: schedulerRoot(genesis),
    timeout_qcs: [],
    work_admissions: [invalidWork]
  };
  const invalidProposal = signNetworkMessage("PRE_PREPARE", invalidProposalBody,
    initialProposer, initialIdentity.private_key_pem);
  await Promise.all(peers.map((peer) => expectRejected(peer, "/message", invalidProposal)));
  const afterInvalid = await statuses();
  if (!afterInvalid.every((status) => status.height === "0" && status.state_root === genesis.state_root)) {
    throw new Error("invalid non-conflicting proposal changed replica state");
  }

  await Promise.all(peers.map((peer) => request(peer, "/client/work", "POST", work)));
  await Promise.all(peers.map((peer) => request(peer, "/control/drive", "POST", {})));
  const afterOne = await waitHeight(1);
  const rootsOne = new Set(afterOne.map((status) => status.state_root));
  const authOne = new Set(afterOne.map((status) => status.authorization_hash));
  if (rootsOne.size !== 1 || authOne.size !== 1) throw new Error("replicas diverged after height 1");

  await Promise.all(peers.map((peer) => expectRejected(peer, "/client/work", work)));
  const afterExactReplay = await statuses();
  if (!afterExactReplay.every((status) => status.height === "1" && status.state_root === [...rootsOne][0] &&
    status.work_balances.v1 === "8" && status.consumed_nullifiers === 1)) {
    throw new Error("exact replay changed committed or pending protocol state");
  }

  const semanticReplay = signedSemanticReplay(work);
  if (semanticReplay.work_id === work.work_id || semanticReplay.semantic_nullifier !== work.semantic_nullifier) {
    throw new Error("semantic replay fixture does not isolate different-ID same-commitment replay");
  }
  await Promise.all(peers.map((peer) => expectRejected(peer, "/client/work", semanticReplay)));
  const afterSemanticReplay = await statuses();
  if (!afterSemanticReplay.every((status) => status.height === "1" && status.state_root === [...rootsOne][0] &&
    status.work_balances.v1 === "8" && status.consumed_nullifiers === 1)) {
    throw new Error("semantic replay changed committed or pending protocol state");
  }

  const nextLeader = afterOne[0].current_proposer;
  const leaderPeer = peers.find((peer) => peer.identity_id === nextLeader);
  await request(leaderPeer, "/control/silent", "POST", { heights: ["2"] });
  await Promise.all(peers.map((peer) => request(peer, "/control/drive", "POST", {})));
  const afterTwo = await waitHeight(2);
  const rootsTwo = new Set(afterTwo.map((status) => status.state_root));
  const authTwo = new Set(afterTwo.map((status) => status.authorization_hash));
  if (rootsTwo.size !== 1 || authTwo.size !== 1 || [...authTwo][0] !== [...authOne][0]) {
    throw new Error("replicas/authorization diverged after timeout recovery");
  }
  if (!afterTwo.every((status) => status.metrics.timeout_qcs >= 1)) throw new Error("timeout QC path was not exercised");

  result = {
    schema_version: "rc7-network-smoke-result-1",
    status: "PASS",
    replicas: peers.length,
    quorum: 3,
    committed_heights: 2,
    height_1_state_root: [...rootsOne][0],
    height_2_state_root: [...rootsTwo][0],
    authorization_hash: [...authTwo][0],
    silent_initial_proposer_height_2: nextLeader,
    invalid_nonconflicting_proposal_rejected_all_replicas: true,
    exact_work_id_replay_rejected_all_replicas: true,
    different_id_same_commitment_rejected_all_replicas: true,
    tokenless_startup_rejected: true,
    unauthorized_control_requests_rejected: true,
    timeout_qc_observed_all_replicas: true,
    per_replica_metrics: Object.fromEntries(afterTwo.map((status) => [status.identity_id, status.metrics])),
    scope_warning: "Localhost multi-process PBFT smoke evidence; not yet a LAN/WAN performance campaign."
  };
  fs.writeFileSync(path.join(evidenceDir, "RESULT.json"), JSON.stringify(result, null, 2) + "\n", "utf8");
  process.stdout.write(JSON.stringify(result) + "\n");
} finally {
  await stopAll();
}
