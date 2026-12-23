import crypto from "node:crypto";
import {
  SIGNED_MAX,
  SIGNED_MIN,
  canonicalize,
  parseSint,
  parseUint,
  sha256Hex,
  utf8Compare
} from "../common/canonical_json.mjs";

const HASH = /^[0-9a-f]{64}$/;
const ID = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$/;

function fail(message) {
  throw new Error(message);
}

function need(condition, message) {
  if (!condition) fail(message);
}

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

function exactKeys(value, expected, label) {
  need(value !== null && typeof value === "object" && !Array.isArray(value), `${label} must be object`);
  const actual = Object.keys(value).sort(utf8Compare);
  const wanted = [...expected].sort(utf8Compare);
  need(actual.length === wanted.length && actual.every((key, index) => key === wanted[index]),
    `${label} keys mismatch`);
}

function assertId(value, label) {
  need(typeof value === "string" && ID.test(value), `${label} invalid identity`);
}

function assertHash(value, label) {
  need(typeof value === "string" && HASH.test(value), `${label} invalid hash`);
}

function assertSigned(value, label) {
  const parsed = parseSint(value, label);
  need(parsed >= SIGNED_MIN && parsed <= SIGNED_MAX, `${label} outside signed-128`);
  return parsed;
}

function checked(value, label) {
  need(value >= SIGNED_MIN && value <= SIGNED_MAX, `${label} signed-128 overflow`);
  return value;
}

function without(object, excludedKeys) {
  const out = Object.create(null);
  for (const [key, value] of Object.entries(object)) {
    if (!excludedKeys.includes(key)) out[key] = value;
  }
  return out;
}

function hashObject(domain, object) {
  return sha256Hex(Buffer.from(domain, "ascii"), Buffer.from(canonicalize(object), "utf8"));
}

export function stateRoot(state) {
  return hashObject("ACCUCHAIN+|RC7|STATE|", without(state, ["state_root"]));
}

export function authorizationHash(state) {
  const {
    epoch,
    validators,
    f,
    q,
    vote_weights,
    lock_policy,
    commit_policy
  } = state.gamma;
  return hashObject("ACCUCHAIN+|RC7|AUTHORIZATION|", {
    epoch,
    validators,
    f,
    q,
    vote_weights,
    lock_policy,
    commit_policy
  });
}

export function schedulerRoot(state) {
  return hashObject("ACCUCHAIN+|RC7|SCHEDULER|", state.omega);
}

function configRoot(gamma, parameters) {
  return hashObject("ACCUCHAIN+|RC7|CONFIG|", { gamma, parameters });
}

export function generateSigningIdentity(identityId) {
  assertId(identityId, "identityId");
  const pair = crypto.generateKeyPairSync("ed25519");
  return {
    identity_id: identityId,
    public_key_pem: pair.publicKey.export({ type: "spki", format: "pem" }),
    private_key_pem: pair.privateKey.export({ type: "pkcs8", format: "pem" })
  };
}

export function createGenesis({ validators, policyAuthorities, f, q, parameters = {} }) {
  need(Array.isArray(validators) && validators.length > 0, "validators required");
  const ordered = [...validators].sort((left, right) => utf8Compare(left.identity_id, right.identity_id));
  need(new Set(ordered.map((entry) => entry.identity_id)).size === ordered.length, "duplicate validator");
  for (const validator of ordered) {
    exactKeys(validator, ["identity_id", "public_key_pem"], "validator");
    assertId(validator.identity_id, "validator.identity_id");
    crypto.createPublicKey(validator.public_key_pem);
  }
  need(Number.isSafeInteger(f) && f >= 0, "f invalid");
  need(Number.isSafeInteger(q) && q > f && q <= ordered.length, "q invalid");
  need(2 * q > ordered.length + f, "quorum intersection lacks an honest validator");
  need(q <= ordered.length - f, "quorum exceeds the honest timeout quorum");
  need(Array.isArray(policyAuthorities) && policyAuthorities.length > 0, "policy authorities required");
  const policies = [...policyAuthorities].sort((left, right) => utf8Compare(left.policy_id, right.policy_id));
  need(new Set(policies.map((entry) => entry.policy_id)).size === policies.length, "duplicate policy id");
  for (const policy of policies) {
    exactKeys(policy, ["policy_id", "public_key_pem"], "policy authority");
    assertId(policy.policy_id, "policy_id");
    crypto.createPublicKey(policy.public_key_pem);
  }

  const normalized = {
    baseline_weight: String(parameters.baseline_weight ?? 1),
    weight_cap: String(parameters.weight_cap ?? 64),
    g_max: String(parameters.g_max ?? 16),
    semantic_replay_protection: parameters.semantic_replay_protection ?? true,
    work_weighted_scheduling: parameters.work_weighted_scheduling ?? true
  };
  const baseline = parseUint(normalized.baseline_weight, "baseline_weight");
  const cap = parseUint(normalized.weight_cap, "weight_cap");
  const gMax = parseUint(normalized.g_max, "g_max");
  need(baseline > 0n && cap > 0n && gMax > 0n, "scheduler parameters must be positive");
  need(typeof normalized.semantic_replay_protection === "boolean", "semantic replay mode must be boolean");
  need(typeof normalized.work_weighted_scheduling === "boolean", "work scheduling mode must be boolean");

  const gammaWithoutRoot = {
    epoch: "1",
    validators: ordered,
    f: String(f),
    q: String(q),
    vote_weights: ordered.map((entry) => ({ identity_id: entry.identity_id, vote_weight: "1" })),
    lock_policy: "NATIVE_BFT_LOCK_POLICY",
    commit_policy: "NATIVE_BFT_COMMIT_POLICY"
  };
  const root = configRoot(gammaWithoutRoot, normalized);
  const balances = Object.fromEntries(ordered.map((entry) => [entry.identity_id, "0"]));
  const weights = Object.fromEntries(ordered.map((entry) => [entry.identity_id, normalized.baseline_weight]));
  const priorities = Object.fromEntries(ordered.map((entry) => [entry.identity_id, "0"]));
  const epochWork = Object.fromEntries(ordered.map((entry) => [entry.identity_id, "0"]));
  const state = {
    height: "0",
    gamma: { ...gammaWithoutRoot, configuration_root: root },
    lambda: {
      work_balances: balances,
      epoch_work: epochWork,
      accepted_ids: [],
      rejected_ids: [],
      consumed_nullifiers: [],
      policy_authorities: policies
    },
    omega: {
      scheduler_version: "accuchain-rc7-swrr-v1",
      parameters: normalized,
      scheduler_weights: weights,
      scheduler_priorities: priorities
    },
    state_root: ""
  };
  state.state_root = stateRoot(state);
  return state;
}

function workSigningCore(work) {
  return without(work, ["policy_signature", "work_id", "semantic_nullifier"]);
}

export function workId(work) {
  return hashObject("ACCUCHAIN+|RC7|WORK-ID|", workSigningCore(work));
}

export function semanticNullifier(work) {
  return hashObject("ACCUCHAIN+|RC7|POLICY-COMMITMENT|", {
    policy_id: work.policy_id,
    replay_domain: work.replay_domain,
    semantic_commitment: work.semantic_commitment
  });
}

function workSigningBytes(work) {
  return Buffer.concat([
    Buffer.from("ACCUCHAIN+|RC7|POLICY-ATTESTATION|", "ascii"),
    Buffer.from(canonicalize(workSigningCore(work)), "utf8")
  ]);
}

export function signWorkAdmission(core, policyPrivateKeyPem) {
  const unsigned = { ...core, policy_signature: "", work_id: "", semantic_nullifier: "" };
  const signature = crypto.sign(null, workSigningBytes(unsigned), policyPrivateKeyPem).toString("base64");
  const work = { ...core, policy_signature: signature, work_id: "", semantic_nullifier: "" };
  work.work_id = workId(work);
  work.semantic_nullifier = semanticNullifier(work);
  return work;
}

function publicKeyForPolicy(state, policyId) {
  return state.lambda.policy_authorities.find((entry) => entry.policy_id === policyId)?.public_key_pem;
}

export function validateWorkAdmission(state, work, commitHeight) {
  exactKeys(work, [
    "version", "epoch", "subject_validator", "policy_id", "replay_domain",
    "semantic_commitment", "amount", "source_height", "expiry_height",
    "payload_digest", "binding_digest", "submitter_nonce", "policy_signature",
    "work_id", "semantic_nullifier"
  ], "WorkAdmission");
  need(work.version === "accuchain-rc7-work-v1", "work version mismatch");
  need(work.epoch === state.gamma.epoch, "work epoch mismatch");
  assertId(work.subject_validator, "work.subject_validator");
  need(state.gamma.validators.some((entry) => entry.identity_id === work.subject_validator),
    "work subject is not active validator");
  assertId(work.policy_id, "work.policy_id");
  assertId(work.replay_domain, "work.replay_domain");
  assertHash(work.semantic_commitment, "work.semantic_commitment");
  assertHash(work.payload_digest, "work.payload_digest");
  assertHash(work.binding_digest, "work.binding_digest");
  assertId(work.submitter_nonce, "work.submitter_nonce");
  const amount = parseUint(work.amount, "work.amount");
  need(amount >= 1n && amount <= parseUint(state.omega.parameters.g_max, "g_max"), "work amount outside bound");
  const source = parseUint(work.source_height, "work.source_height");
  const expiry = parseUint(work.expiry_height, "work.expiry_height");
  const height = typeof commitHeight === "bigint" ? commitHeight : BigInt(commitHeight);
  need(source <= height && height <= expiry, "work outside source/expiry interval");
  need(work.work_id === workId(work), "work_id mismatch");
  need(work.semantic_nullifier === semanticNullifier(work), "semantic_nullifier mismatch");
  assertHash(work.work_id, "work.work_id");
  assertHash(work.semantic_nullifier, "work.semantic_nullifier");
  need(!state.lambda.accepted_ids.includes(work.work_id), "work_id already accepted");
  need(!state.lambda.rejected_ids.includes(work.work_id), "work_id already rejected");
  if (state.omega.parameters.semantic_replay_protection) {
    need(!state.lambda.consumed_nullifiers.includes(work.semantic_nullifier), "semantic commitment already consumed");
  }
  const key = publicKeyForPolicy(state, work.policy_id);
  need(typeof key === "string", "unknown policy authority");
  need(/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(work.policy_signature),
    "policy signature is not canonical base64");
  const signature = Buffer.from(work.policy_signature, "base64");
  need(signature.toString("base64") === work.policy_signature, "policy signature base64 mismatch");
  need(crypto.verify(null, workSigningBytes(work), key, signature), "policy signature invalid");
  return true;
}

function applyWorkAdmissionsMutable(state, works, commitHeight) {
  need(Array.isArray(works), "work admissions must be array");
  for (const work of works) {
    validateWorkAdmission(state, work, commitHeight);
    const id = work.subject_validator;
    const amount = parseUint(work.amount, "work.amount");
    const balance = parseUint(state.lambda.work_balances[id], `work balance ${id}`);
    const epochWork = parseUint(state.lambda.epoch_work[id], `epoch work ${id}`);
    state.lambda.work_balances[id] = checked(balance + amount, `work balance ${id}`).toString();
    state.lambda.epoch_work[id] = checked(epochWork + amount, `epoch work ${id}`).toString();
    state.lambda.accepted_ids.push(work.work_id);
    state.lambda.accepted_ids.sort();
    if (state.omega.parameters.semantic_replay_protection) {
      state.lambda.consumed_nullifiers.push(work.semantic_nullifier);
      state.lambda.consumed_nullifiers.sort();
    }
  }
  const baseline = parseUint(state.omega.parameters.baseline_weight, "baseline_weight");
  const cap = parseUint(state.omega.parameters.weight_cap, "weight_cap");
  for (const validator of state.gamma.validators) {
    const id = validator.identity_id;
    const epochWork = parseUint(state.lambda.epoch_work[id], `epoch work ${id}`);
    state.omega.scheduler_weights[id] = state.omega.parameters.work_weighted_scheduling
      ? (baseline + (epochWork < cap ? epochWork : cap)).toString()
      : baseline.toString();
  }
}

function tieHash(state, identity) {
  return sha256Hex(
    Buffer.from("ACCUCHAIN+|RC7|TIE|", "ascii"),
    Buffer.from(state.gamma.configuration_root, "hex"),
    Buffer.from(identity, "utf8")
  );
}

export function schedulerOpportunity(state, prioritiesInput, excludedInput = []) {
  const priorities = clone(prioritiesInput);
  const excluded = new Set(excludedInput);
  const active = state.gamma.validators.map((entry) => entry.identity_id);
  for (const id of active) {
    const current = assertSigned(priorities[id], `priority ${id}`);
    const weight = parseUint(state.omega.scheduler_weights[id], `scheduler weight ${id}`);
    priorities[id] = checked(current + weight, `priority increment ${id}`).toString();
  }
  const candidates = active.filter((id) => !excluded.has(id));
  if (candidates.length === 0) return { proposer: null, priorities };
  candidates.sort((left, right) => {
    const lp = assertSigned(priorities[left], `priority ${left}`);
    const rp = assertSigned(priorities[right], `priority ${right}`);
    if (lp !== rp) return lp > rp ? -1 : 1;
    return Buffer.compare(Buffer.from(tieHash(state, left), "hex"), Buffer.from(tieHash(state, right), "hex"));
  });
  const proposer = candidates[0];
  const totalWeight = active.reduce(
    (sum, id) => sum + parseUint(state.omega.scheduler_weights[id], `scheduler weight ${id}`),
    0n
  );
  priorities[proposer] = checked(
    assertSigned(priorities[proposer], `priority ${proposer}`) - totalWeight,
    `priority charge ${proposer}`
  ).toString();
  return { proposer, priorities };
}

export function timeoutCycleContext(state, roundInput) {
  const round = Number(roundInput);
  need(Number.isSafeInteger(round) && round >= 0, "timeout round invalid");
  const activeCount = state.gamma.validators.length;
  need(activeCount > 0, "timeout cycle requires an active validator");
  return {
    cycle: Math.floor(round / activeCount),
    cycle_position: round % activeCount,
    active_count: activeCount
  };
}

function timeoutBody(state, prefix, round, proposer, version = "accuchain-rc7-timeout-v2") {
  const context = timeoutCycleContext(state, round);
  const body = {
    version,
    epoch: state.gamma.epoch,
    height: (parseUint(state.height, "state.height") + 1n).toString(),
    round: String(round),
    selected_proposer: proposer,
    predecessor_state_root: state.state_root,
    scheduler_root: schedulerRoot(state),
    reason: "PROPOSER_TIMEOUT",
    prefix_root: hashObject("ACCUCHAIN+|RC7|TIMEOUT-PREFIX|", prefix.map((qc) => qc.qc_digest))
  };
  if (version === "accuchain-rc7-timeout-v2") {
    body.cycle = String(context.cycle);
    body.cycle_position = String(context.cycle_position);
  } else {
    need(version === "accuchain-rc7-timeout-v1", "TimeoutQC body mismatch: unsupported version");
  }
  return body;
}

export function expectedTimeoutBody(state, prefix) {
  const replay = replayValidTimeoutPrefix(state, prefix);
  const opportunity = schedulerOpportunity(state, replay.priorities, replay.excluded);
  return timeoutBody(state, prefix, prefix.length, opportunity.proposer);
}

function timeoutDigest(body) {
  return hashObject("ACCUCHAIN+|RC7|TIMEOUT-QC|", body);
}

export function timeoutQcDigest(body) {
  return timeoutDigest(body);
}

function timeoutSigningBytes(digest) {
  return Buffer.concat([
    Buffer.from("ACCUCHAIN+|RC7|TIMEOUT-VOTE|", "ascii"),
    Buffer.from(digest, "hex")
  ]);
}

export function timeoutVoteSigningBytes(digest) {
  assertHash(digest, "timeout vote digest");
  return timeoutSigningBytes(digest);
}

export function recordHonestTimeoutVote(recordInput, signerId, body) {
  assertId(signerId, "timeout signer");
  need(recordInput && typeof recordInput === "object" && !Array.isArray(recordInput),
    "timeout vote record must be an object");
  need(typeof body?.epoch === "string" && typeof body?.height === "string" &&
    typeof body?.round === "string", "timeout vote context incomplete");
  const record = clone(recordInput);
  const context = `${body.epoch}|${body.height}|${body.round}|${signerId}`;
  const digest = timeoutDigest(body);
  need(record[context] === undefined || record[context] === digest,
    "honest timeout signer already voted for a different body in this round");
  record[context] = digest;
  return record;
}

function validatorPublicKey(state, identity) {
  return state.gamma.validators.find((entry) => entry.identity_id === identity)?.public_key_pem;
}

export function replayTimeoutState(state, prefix) {
  need(Array.isArray(prefix), "TimeoutQC prefix must be array");
  let priorities = clone(state.omega.scheduler_priorities);
  let excluded = [];
  const activeCount = state.gamma.validators.length;
  for (const [round, qc] of prefix.entries()) {
    const opportunity = schedulerOpportunity(state, priorities, excluded);
    validateTimeoutQCAt(state, prefix.slice(0, round), qc, round, opportunity.proposer);
    priorities = opportunity.priorities;
    excluded.push(opportunity.proposer);
    if (excluded.length === activeCount) excluded = [];
  }
  const context = timeoutCycleContext(state, prefix.length);
  return {
    priorities,
    excluded,
    round: prefix.length,
    cycle: context.cycle,
    cycle_position: context.cycle_position
  };
}

function replayValidTimeoutPrefix(state, prefix) {
  return replayTimeoutState(state, prefix);
}

function validateTimeoutQCAt(state, previousPrefix, qc, round, proposer) {
  exactKeys(qc, ["body", "qc_digest", "proof"], "TimeoutQC");
  const expectedBody = timeoutBody(state, previousPrefix, round, proposer, qc?.body?.version);
  need(canonicalize(qc.body) === canonicalize(expectedBody), "TimeoutQC body mismatch");
  need(qc.qc_digest === timeoutDigest(qc.body), "TimeoutQC digest mismatch");
  assertHash(qc.qc_digest, "TimeoutQC.qc_digest");
  need(Array.isArray(qc.proof), "TimeoutQC proof must be array");
  const ordered = [...qc.proof].sort((left, right) => utf8Compare(left.signer_id, right.signer_id));
  need(canonicalize(ordered) === canonicalize(qc.proof), "TimeoutQC proof not signer-sorted");
  need(new Set(ordered.map((entry) => entry.signer_id)).size === ordered.length, "TimeoutQC duplicate signer");
  need(ordered.length >= Number.parseInt(state.gamma.q, 10), "TimeoutQC below quorum");
  for (const entry of ordered) {
    exactKeys(entry, ["signer_id", "signature"], "TimeoutQC proof entry");
    const key = validatorPublicKey(state, entry.signer_id);
    need(typeof key === "string", "TimeoutQC signer is not validator");
    const signature = Buffer.from(entry.signature, "base64");
    need(signature.toString("base64") === entry.signature, "TimeoutQC signature not canonical base64");
    need(crypto.verify(null, timeoutSigningBytes(qc.qc_digest), key, signature), "TimeoutQC signature invalid");
  }
  return true;
}

export function validateTimeoutQCAppend(state, previousPrefix, qc) {
  const replay = replayValidTimeoutPrefix(state, previousPrefix);
  const opportunity = schedulerOpportunity(state, replay.priorities, replay.excluded);
  return validateTimeoutQCAt(state, previousPrefix, qc, previousPrefix.length, opportunity.proposer);
}

export function makeTimeoutQC(state, prefix, validatorPrivateKeys) {
  const replay = replayValidTimeoutPrefix(state, prefix);
  const opportunity = schedulerOpportunity(state, replay.priorities, replay.excluded);
  const body = timeoutBody(state, prefix, prefix.length, opportunity.proposer);
  const digest = timeoutDigest(body);
  const signerIds = Object.keys(validatorPrivateKeys).sort(utf8Compare).slice(0, Number.parseInt(state.gamma.q, 10));
  need(signerIds.length >= Number.parseInt(state.gamma.q, 10), "not enough timeout signing keys");
  const proof = signerIds.map((signerId) => ({
    signer_id: signerId,
    signature: crypto.sign(null, timeoutSigningBytes(digest), validatorPrivateKeys[signerId]).toString("base64")
  }));
  return { body, qc_digest: digest, proof };
}

export function validateTimeoutPrefix(state, prefix) {
  replayValidTimeoutPrefix(state, prefix);
  return true;
}

export function currentProposer(state, prefix = []) {
  const replay = replayValidTimeoutPrefix(state, prefix);
  return schedulerOpportunity(state, replay.priorities, replay.excluded).proposer;
}

export function finalizeCommittedBlock(stateInput, { proposer, timeout_qcs = [], work_admissions = [] }) {
  const state = clone(stateInput);
  need(state.state_root === stateRoot(state), "predecessor state root mismatch");
  const replay = replayValidTimeoutPrefix(state, timeout_qcs);
  const successful = schedulerOpportunity(state, replay.priorities, replay.excluded);
  need(successful.proposer !== null, "no proposer remains to commit");
  need(proposer === successful.proposer, "committed proposer does not match scheduler");
  state.omega.scheduler_priorities = successful.priorities;
  const nextHeight = parseUint(state.height, "state.height") + 1n;
  applyWorkAdmissionsMutable(state, work_admissions, nextHeight);
  state.height = nextHeight.toString();
  state.state_root = stateRoot(state);
  return state;
}

export function snapshot(state) {
  return clone(state);
}
