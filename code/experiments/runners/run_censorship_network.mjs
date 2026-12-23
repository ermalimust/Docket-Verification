// End-to-end confirmation of the weight-inflation / censorship study on the
// signed multi-process prototype.
//
// The scheduler-level study predicts proposal share and censorship window from
// committed weights. This runner reproduces one configuration on four
// independent operating-system processes exchanging signed PBFT messages, so
// the predicted concentration is confirmed against a real committed proposer
// sequence rather than a simulated one.
//
// Attack instantiated: a compromised policy authority mints several distinct
// semantic commitments for work that was never performed, all naming v1 as
// subject. The semantic nullifier cannot stop this -- it enforces consume-once
// use of whatever commitment is signed, and each forged commitment is fresh --
// so committed weight inflates up to the configured cap. The run then checks
// that the resulting damage stays inside proposal service: the authorization
// projection must be byte-identical to genesis throughout.
//
// Usage:
//   node experiments/runners/run_censorship_network.mjs [--admissions 4] [--amount 16]
//                                         [--target-height 2000]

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
const args = process.argv.slice(2);
const argValue = (flag, fallback) => {
  const i = args.indexOf(flag);
  return i >= 0 && args[i + 1] ? args[i + 1] : fallback;
};

const ADMISSIONS = Number.parseInt(argValue("--admissions", "4"), 10);
const AMOUNT = Number.parseInt(argValue("--amount", "16"), 10);
const TARGET_HEIGHT = BigInt(argValue("--target-height", "2000"));
const BASELINE = 1;
const CAP = 64;

// Match the deterministic identities used by run_censorship_study.mjs so the
// configuration root, tie-break order, and Fig. 4(c) comparison are identical
// across reruns. generateKeyPairSync() would create fresh keys on every run.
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

if (!Number.isInteger(ADMISSIONS) || ADMISSIONS < 1) throw new Error("--admissions must be a positive integer");
if (!Number.isInteger(AMOUNT) || AMOUNT < 1 || AMOUNT > 16) throw new Error("--amount must be within [1,16] (g_max)");
if (TARGET_HEIGHT < 100n) throw new Error("--target-height must be at least 100");

const controlToken = createControlToken();
const evidenceDir = path.join(root, "experiments", "runs", "rc7", "censorship-network-01");
const runDir = path.join(evidenceDir, "run");
const basePort = 19241;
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
for (const peer of peers) {
  const dir = path.join(runDir, peer.identity_id);
  fs.mkdirSync(dir, { recursive: true });
  for (const name of ["state.json", "state.json.tmp", "decisions.ndjson", "events.ndjson", "metrics.json", "stdout.log", "stderr.log"]) {
    const file = path.join(dir, name);
    if (fs.existsSync(file)) fs.rmSync(file);
  }
}

for (const [index, validator] of validators.entries()) {
  const config = {
    identity_id: validator.identity_id,
    port: peers[index].port,
    peers,
    private_key_pem: validator.private_key_pem,
    genesis_state: genesis,
    timeout_ms: "1000",
    enable_timeout_recovery: true,
    silent_heights: [],
    auto_drive_until_height: TARGET_HEIGHT.toString(),
    data_dir: path.join(runDir, validator.identity_id)
  };
  fs.writeFileSync(path.join(runDir, `${validator.identity_id}.config.json`), `${JSON.stringify(config, null, 2)}\n`, "utf8");
}

const children = peers.map((peer) => {
  const dir = path.join(runDir, peer.identity_id);
  return childProcess.spawn(process.execPath, [
    path.join(root, "experiments", "code", "bft_prototype", "replica.mjs"),
    "--config",
    path.join(runDir, `${peer.identity_id}.config.json`)
  ], {
    env: replicaEnvironment(controlToken),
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
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error(`timeout waiting for ${label}; last=${JSON.stringify(last)}`);
}

async function stopAll() {
  await Promise.all(peers.map((peer) => request(peer, "/control/stop", "POST", {}).catch(() => null)));
  await Promise.all(children.map((child) => new Promise((resolve) => {
    if (child.exitCode !== null) resolve();
    else {
      child.once("exit", resolve);
      setTimeout(() => { if (child.exitCode === null) child.kill("SIGTERM"); }, 2000);
    }
  })));
}

// Each forged attestation carries a distinct semantic commitment, which is what
// a compromised authority can produce and what the nullifier cannot detect.
function forgedAdmission(index) {
  return signWorkAdmission({
    version: "accuchain-rc7-work-v1",
    epoch: "1",
    subject_validator: "v1",
    policy_id: "policy-main",
    replay_domain: "censorship-study",
    semantic_commitment: crypto.createHash("sha256").update(`forged-commitment-${index}`).digest("hex"),
    amount: String(AMOUNT),
    source_height: "0",
    expiry_height: TARGET_HEIGHT.toString(),
    payload_digest: crypto.createHash("sha256").update(`forged-payload-${index}`).digest("hex"),
    binding_digest: crypto.createHash("sha256").update("censorship-binding-v1").digest("hex"),
    submitter_nonce: `forged-nonce-${index}`
  }, policy.private_key_pem);
}

function committedProposers(peer) {
  const eventPath = path.join(runDir, peer.identity_id, "events.ndjson");
  const events = fs.readFileSync(eventPath, "utf8").split(/\r?\n/).filter(Boolean).map((line) => JSON.parse(line));
  return events
    .filter((entry) => entry.type === "COMMITTED")
    .map((entry) => ({ height: Number(entry.height), proposer: entry.proposer }));
}

function longestRun(sequence, attacker) {
  let current = 0;
  let maximum = 0;
  for (const p of sequence) {
    current = p === attacker ? current + 1 : 0;
    if (current > maximum) maximum = current;
  }
  return maximum;
}

function inclusionDelays(sequence, attacker) {
  const delays = new Array(sequence.length);
  let run = 0;
  for (let h = sequence.length - 1; h >= 0; h -= 1) {
    run = sequence[h] === attacker ? run + 1 : 0;
    delays[h] = run;
  }
  const longest = Math.max(...delays);
  return delays.slice(0, Math.max(1, delays.length - longest - 1));
}

const nearestRank = (sorted, p) => sorted[Math.max(1, Math.ceil(p * sorted.length)) - 1];

let result;
try {
  await waitFor(async () => {
    const all = await statuses();
    return all.every((s) => s.ready && s.height === "0") ? all : false;
  }, 20000, "replicas ready");

  for (let i = 0; i < ADMISSIONS; i += 1) {
    const admission = forgedAdmission(i);
    await Promise.all(peers.map((peer) => request(peer, "/client/work", "POST", admission)));
  }

  const startedAt = Date.now();
  await Promise.all(peers.map((peer) => request(peer, "/control/drive", "POST", {})));
  const finalStatuses = await waitFor(async () => {
    const all = await statuses();
    return all.every((s) => s.height === TARGET_HEIGHT.toString()) ? all : false;
  }, 20 * 60 * 1000, `height ${TARGET_HEIGHT}`);
  const elapsedMs = Date.now() - startedAt;

  const roots = new Set(finalStatuses.map((s) => s.state_root));
  const auth = new Set(finalStatuses.map((s) => s.authorization_hash));
  if (roots.size !== 1) throw new Error("replica state divergence");
  if (auth.size !== 1) throw new Error("authorization projection divergence");
  if ([...auth][0] !== genesisAuthorization) {
    throw new Error("authorization projection changed under inflated work: Theorem auth violated");
  }

  const expectedWork = String(ADMISSIONS * AMOUNT);
  const observedWork = finalStatuses[0].work_balances.v1;
  const expectedWeight = BASELINE + Math.min(ADMISSIONS * AMOUNT, CAP);
  const observedWeights = new Set(finalStatuses.map((s) => Number(s.scheduler_weights.v1)));
  if (observedWeights.size !== 1) throw new Error("replica scheduler-weight divergence");
  const observedWeight = [...observedWeights][0];

  // The weight becomes effective one height after the block that carried the
  // admissions, so the steady-state window starts at height 2.
  const perReplica = Object.fromEntries(peers.map((p) => [p.identity_id, committedProposers(p)]));
  const reference = perReplica.v1;
  const agree = peers.every((p) =>
    perReplica[p.identity_id].length === reference.length &&
    perReplica[p.identity_id].every((e, i) => e.height === reference[i].height && e.proposer === reference[i].proposer));
  if (!agree) throw new Error("replicas disagree on the committed proposer sequence");

  const steady = reference.filter((e) => e.height >= 2).map((e) => e.proposer);
  const counts = {};
  for (const p of steady) counts[p] = (counts[p] ?? 0) + 1;
  const observedShare = (counts.v1 ?? 0) / steady.length;
  const totalWeight = expectedWeight + 3 * BASELINE;
  const predictedShare = expectedWeight / totalWeight;

  const delays = inclusionDelays(steady, "v1");
  const sortedDelays = [...delays].sort((a, b) => a - b);

  result = {
    schema_version: "rc7-censorship-network-result-1",
    status: "PASS",
    attack: {
      capability: "COMPROMISED_POLICY_AUTHORITY",
      forged_attestations: ADMISSIONS,
      amount_each: AMOUNT,
      distinct_semantic_commitments: ADMISSIONS,
      note: "Each forged attestation carries a fresh commitment, so consume-once accounting admits every one of them."
    },
    replicas: peers.length,
    quorum: 3,
    committed_heights: reference.length,
    elapsed_ms: elapsedMs,
    work_balance_v1: observedWork,
    expected_work_balance_v1: expectedWork,
    scheduler_weight_v1: observedWeight,
    expected_scheduler_weight_v1: expectedWeight,
    steady_state_window: { first_height: 2, opportunities: steady.length },
    predicted_share: predictedShare,
    observed_share: observedShare,
    share_abs_error: Math.abs(observedShare - predictedShare),
    proposer_counts: counts,
    longest_attacker_run_heights: longestRun(steady, "v1"),
    inclusion_delay_heights: {
      p50: nearestRank(sortedDelays, 0.5),
      p95: nearestRank(sortedDelays, 0.95),
      p99: nearestRank(sortedDelays, 0.99),
      max: sortedDelays[sortedDelays.length - 1]
    },
    authorization_hash: [...auth][0],
    authorization_equals_genesis: [...auth][0] === genesisAuthorization,
    state_root: [...roots][0],
    all_replicas_agree_on_proposer_sequence: agree,
    all_replicas_agree_on_scheduler_weight: observedWeights.size === 1,
    scope_warning: "Localhost four-process signed prototype. Confirms the scheduler-level prediction on committed evidence; not a wide-area performance claim."
  };

  if (observedWork !== expectedWork) {
    result.status = "FAIL";
    result.failure = `work balance ${observedWork} != expected ${expectedWork}`;
  }
  if (observedWeight !== expectedWeight) {
    result.status = "FAIL";
    result.failure = `scheduler weight ${observedWeight} != expected ${expectedWeight}`;
  }
  if (result.share_abs_error > 0.01) {
    result.status = "FAIL";
    result.failure = `observed share ${observedShare} deviates from predicted ${predictedShare}`;
  }
} finally {
  await stopAll();
}

fs.mkdirSync(evidenceDir, { recursive: true });
fs.writeFileSync(path.join(evidenceDir, "result.json"), `${JSON.stringify(result, null, 2)}\n`, "utf8");
console.log(JSON.stringify(result, null, 2));
if (result.status !== "PASS") process.exitCode = 1;
