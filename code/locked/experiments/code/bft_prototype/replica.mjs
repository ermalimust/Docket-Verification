import fs from "node:fs";
import {Flight,prepareMatches} from "./flight.mjs";
import { CheckpointStore, matchesVote } from "./checkpoint.mjs";
import http from "node:http";
import path from "node:path";
import process from "node:process";
import { canonicalize, utf8Compare } from "../common/canonical_json.mjs";
import {
  authorizationHash,
  currentProposer,
  expectedTimeoutBody,
  finalizeCommittedBlock,
  schedulerRoot,
  stateRoot,
  timeoutCycleContext,
  timeoutQcDigest,
  timeoutVoteSigningBytes,
  validateTimeoutPrefix,
  validateWorkAdmission
} from "../reference_model/reference_model.mjs";
import { signNetworkMessage, verifyNetworkMessage } from "./network_crypto.mjs";
import crypto from "node:crypto";

const argv = process.argv.slice(2);
const configIndex = argv.indexOf("--config");
if (configIndex < 0 || !argv[configIndex + 1]) throw new Error("usage: node replica.mjs --config CONFIG.json");
const configPath = path.resolve(argv[configIndex + 1]);
const config = JSON.parse(fs.readFileSync(configPath, "utf8"));
const dataDir = path.resolve(config.data_dir);
fs.mkdirSync(dataDir, { recursive: true });

const eventPath = path.join(dataDir, "events.ndjson");
const metricPath = path.join(dataDir, "metrics.json");
const id = config.identity_id;
const controlToken = process.env.ACCUCHAIN_CONTROL_TOKEN;
if (typeof controlToken !== "string" || Buffer.byteLength(controlToken, "utf8") < 32) {
  throw new Error("ACCUCHAIN_CONTROL_TOKEN must contain at least 32 bytes");
}
const store = new CheckpointStore(dataDir, id, config.genesis_state, event);
let storageError = null;
let state = store.recover();
const privateKey = config.private_key_pem;
const peers = config.peers;
const publicKeys = Object.fromEntries(state.gamma.validators.map((entry) => [entry.identity_id, entry.public_key_pem]));
const q = Number.parseInt(state.gamma.q, 10);
const f = Number.parseInt(state.gamma.f, 10);
const n = state.gamma.validators.length;
if (!Number.isSafeInteger(f) || f < 0 || !Number.isSafeInteger(q) || q <= f || q > n ||
    !(2 * q > n + f) || q > n - f) {
  throw new Error(`unsafe quorum profile n=${n},f=${f},q=${q}`);
}
const flight=new Flight(config,state);
const timeoutMs = Number.parseInt(config.timeout_ms, 10);
const timeoutRecoveryEnabled = config.enable_timeout_recovery ?? true;
const autoDriveUntilHeight = config.auto_drive_until_height === undefined || config.auto_drive_until_height === null
  ? null
  : BigInt(config.auto_drive_until_height);
const networkDelayMs = Number.parseInt(config.network_delay_ms ?? 0, 10);
const networkJitterMs = Number.parseInt(config.network_jitter_ms ?? 0, 10);
// Optional cap on WorkAdmissions packed per block. Absent/0 preserves the prior
// unbounded behavior, so existing runs and evidence are unchanged.
const maxBlockWork = Number.parseInt(config.max_block_work ?? 0, 10);

let mempool = [];
let timeoutPrefix = [];
let proposedKey = null;
let timeoutTimer = null;
let silentHeights = new Set((config.silent_heights ?? []).map(String));
const proposals = new Map();
const prepareVotes = new Map();
const commitVotes = new Map();
const timeoutVotes = new Map();
const timeoutVoteDigestBySignerRound = new Map();
const sentPrepare = new Set();
const sentCommit = new Set();
const committedDigests = new Set();

const metrics = {
  identity_id: id,
  started_at_ms: Date.now(),
  messages_sent: 0,
  messages_received: 0,
  bytes_sent: 0,
  bytes_received: 0,
  signatures_created: 0,
  signatures_verified: 0,
  commits: 0,
  timeout_votes: 0,
  timeout_qcs: 0,
  commit_latencies_ms: [],
  proposal_validation_ns: "0",
  finalize_ns: "0",
  persist_ns: "0",
  last_commit_at_ms: null
};
const heightStartedAt = new Map();
// No network output may precede the checked, signed local file.
function writeFlight(name,fn) {
  assertReady();
  try {fn();}
  catch(error){quarantine(state,'inflight-'+name,error);throw error;}
}
function advanceCertified(prefix) {
  const old=flight.body;
  writeFlight("advance",()=>flight.advance(state,prefix));
  timeoutPrefix=flight.body.prefix;
  if(old.lock)event("LOCK_RELEASED_BY_EXCLUSION",{height:old.height,round:String(old.prefix.length),digest:old.proposal.digest});
  timeoutVotes.clear();
  proposedKey=null;
}
function restoreFlight() {
  const b=flight.body;
  timeoutPrefix=b.prefix;
  const p=b.proposal;
  if(p){
    proposals.set(p.digest,p);
    if(p.signer_id===id)proposedKey=b.height+':'+p.body.round;
  }
  if(b.prepare){
    sentPrepare.add(p.digest);
    voteMap(prepareVotes,p.digest).set(id,b.prepare);
  }
  if(b.lock){
    for(const v of b.lock.votes)voteMap(prepareVotes,p.digest).set(v.signer_id,v);
    sentCommit.add(p.digest);voteMap(commitVotes,p.digest).set(id,b.lock.commit);
  }
  if(b.timeout){
    timeoutVoteDigestBySignerRound.set(timeoutSignerRoundKey(b.timeout.body,id),b.timeout.digest);
    voteMap(timeoutVotes,b.timeout.digest).set(id,b.timeout.signature);
  }
  if(b.timeout||p||b.prefix.length)event('FLIGHT_RESTORED',{height:b.height,round:b.prefix.length,locked:!!b.lock,timeout:!!b.timeout,proposal:p?.digest??null});
}
// Redeliver only verified stored bytes. A node can still learn a late
// decision from peers. This experiment makes no bounded-progress claim.
async function repeatFlight() {
  const b=flight.body;
  if(b.timeout){await broadcast(b.timeout);return;}
  if(!b.proposal)return;
  if(!b.prepare&&b.proposal.signer_id===id)await handleMessage(b.proposal,true);
  const outgoing=[b.proposal,...(b.lock?b.lock.votes:b.prepare?[b.prepare]:[]),...(b.lock?[b.lock.commit]:[])];
  for(const msg of outgoing){
    if(currentHeight()!==b.height||roundNumber()!==b.prefix.length)return;
    await broadcast(msg);
  }
}
restoreFlight();


function event(type, details = {}) {
  fs.appendFileSync(eventPath, JSON.stringify({ ts_ms: Date.now(), identity_id: id, type, ...details }) + "\n", "utf8");
}

function saveMetrics() {
  try {
    fs.writeFileSync(metricPath, JSON.stringify(metrics, null, 2) + "\n", "utf8");
  } catch (error) {
    // Telemetry is not a decision or snapshot. Keep its status separate.
    try { event("METRICS_WRITE_FAILED", { height: state.height, code: error.code }); }
    catch { process.stderr.write("Unable to log metric write failure\n"); }
  }
}

function assertReady() {
  if (shuttingDown) throw new Error("replica stopping");
  if (storageError) throw new Error("replica requires checkpoint recovery");
}

function quarantine(next, stage, err) {
  storageError = { height: next.height, state_root: next.state_root, stage, code: err.code ?? "CHECKPOINT_ERROR" };
  clearTimer();
  try { event("PERSIST_FAILED", storageError); }
  catch { process.stderr.write("Storage failure, recovery required\n"); }
}

// An append that throws can leave zero bytes, a full record, or a fragment.
// Never infer which outcome occurred from the return code. Stop here and
// let recovery verify the on-disk log before deciding whether to re-emit.
function recordCommit(details) {
  try {
    event("COMMITTED", details);
  } catch (err) {
    quarantine(details, "commit_event", err);
    throw err;
  }
}

function persistCandidate(next, proposal, votes) {
  const tick = process.hrtime.bigint();
  const details = { height: next.height, state_root: next.state_root };
  try {
    store.phase = "decision_event";
    try {
      event("DECIDED", { ...details, proposal_digest: proposal.digest });
    } catch (intentError) {
      // A quorum already exists. An unavailable observation stream must not
      // prevent the independent signed journal from recording the decision.
      // Even a successful save on this path requires a checked restart.
      store.save(state, next, proposal, votes);
      store.phase = "decision_event";
      throw intentError;
    }
    store.save(state, next, proposal, votes);
  } catch (err) {
    quarantine(next, store.phase, err);
    throw err;
  } finally {
    metrics.persist_ns = (BigInt(metrics.persist_ns) + process.hrtime.bigint() - tick).toString();
  }
}

function peerUrl(peer, endpoint) {
  // peer.host allows cross-machine deployment; absent, it defaults to loopback so
  // existing single-host configs behave exactly as before.
  return `http://${peer.host ?? "127.0.0.1"}:${peer.port}${endpoint}`;
}

async function postJson(url, body) {
  const encoded = JSON.stringify(body);
  metrics.messages_sent += 1;
  metrics.bytes_sent += Buffer.byteLength(encoded);
  try {
    if (networkDelayMs > 0 || networkJitterMs > 0) {
      const material = `${id}|${url}|${body.digest ?? body.type ?? "BODY"}|${metrics.messages_sent}`;
      const sample = crypto.createHash("sha256").update(material).digest().readUInt32BE(0);
      const jitter = networkJitterMs > 0 ? sample % (networkJitterMs + 1) : 0;
      await new Promise((resolve) => setTimeout(resolve, networkDelayMs + jitter));
    }
    if (storageError || shuttingDown) return;
    const response = await fetch(url, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: encoded
    });
    if (!storageError && !shuttingDown && !response.ok) event("SEND_REJECTED", { url, status: response.status });
  } catch (error) {
    if (!storageError && !shuttingDown) event("SEND_FAILED", { url, error: String(error.message ?? error) });
  }
}

async function broadcast(message) {
  // A completed send can resume a coroutine after graceful stop.
  if (shuttingDown) return;
  assertReady();
  await Promise.all(peers.filter((peer) => peer.identity_id !== id).map((peer) => postJson(peerUrl(peer, "/message"), message)));
}

function signed(type, body) {
  metrics.signatures_created += 1;
  return signNetworkMessage(type, body, id, privateKey);
}

function verify(message) {
  const key = publicKeys[message?.signer_id];
  if (!Object.hasOwn(publicKeys,message?.signer_id)||!key) return false;
  metrics.signatures_verified += 1;
  return verifyNetworkMessage(message, key);
}

function currentHeight() {
  return (BigInt(state.height) + 1n).toString();
}

function roundNumber() {
  return timeoutPrefix.length;
}

function timeoutSignerRoundKey(body, signerId) {
  return `${body.epoch}|${body.height}|${body.round}|${signerId}`;
}

function clearTimer() {
  if (timeoutTimer !== null) clearTimeout(timeoutTimer);
  timeoutTimer = null;
}

function scheduleTimeout() {
  clearTimer();
  if (!timeoutRecoveryEnabled) {
    event("TIMEOUT_RECOVERY_DISABLED", { height: currentHeight(), round: roundNumber() });
    return;
  }
  const height = currentHeight();
  const round = roundNumber();
  timeoutTimer = setTimeout(() => initiateTimeout(height, round).catch(error=>{
    if(!storageError)event("TIMEOUT_ERROR",{message:error.message});
  }), timeoutMs);
}

async function drive() {
  assertReady();
  const height = currentHeight();
  const round = roundNumber();
  const key = `${height}:${round}`;
  if (!heightStartedAt.has(height)) heightStartedAt.set(height, Date.now());
  scheduleTimeout();
  if(flight.body.lock||flight.body.timeout||flight.body.proposal){
    await repeatFlight();return;
  }
  const proposer = currentProposer(state, timeoutPrefix);
  if (proposer !== id || proposedKey === key) return;
  if (silentHeights.has(height)) {
    event("SILENT_PROPOSER", { height, round });
    return;
  }
  proposedKey = key;
  const blockWork = maxBlockWork > 0 ? mempool.slice(0, maxBlockWork) : mempool;
  const body = {
    epoch: state.gamma.epoch,
    height,
    round: String(round),
    proposer: id,
    predecessor_state_root: state.state_root,
    scheduler_root: schedulerRoot(state),
    timeout_qcs: timeoutPrefix,
    work_admissions: blockWork
  };
  const message = signed("PRE_PREPARE", body);
  writeFlight('proposal',()=>flight.proposed(state,message));
  event("PRE_PREPARE_SENT", { height, round, digest: message.digest, work_count: mempool.length });
  await handleMessage(message, true);
  await broadcast(message);
}

function proposalKey(body) {
  return `${body.height}:${body.round}:${body.proposer}`;
}

function validatePrePrepare(message) {
  const validationStarted = process.hrtime.bigint();
  const body = message.body;
  if (body.epoch !== state.gamma.epoch || body.height !== currentHeight()) throw new Error("proposal context mismatch");
  if (body.round !== String(body.timeout_qcs.length)) throw new Error("proposal round/prefix mismatch");
  if (body.predecessor_state_root !== state.state_root) throw new Error("proposal predecessor mismatch");
  if (body.scheduler_root !== schedulerRoot(state)) throw new Error("proposal scheduler root mismatch");
  const localDigests = timeoutPrefix.map((qc) => qc.qc_digest);
  const proposedDigests = body.timeout_qcs.map((qc) => qc.qc_digest);
  if (localDigests.length > proposedDigests.length ||
      localDigests.some((digest, index) => digest !== proposedDigests[index])) {
    throw new Error("proposal timeout prefix does not extend local prefix");
  }
  validateTimeoutPrefix(state, body.timeout_qcs);
  if (currentProposer(state, body.timeout_qcs) !== body.proposer) throw new Error("proposal signer is not scheduled proposer");
  for (const work of body.work_admissions) validateWorkAdmission(state, work, BigInt(body.height));
  finalizeCommittedBlock(state, {
    proposer: body.proposer,
    timeout_qcs: body.timeout_qcs,
    work_admissions: body.work_admissions
  });
  metrics.proposal_validation_ns = (BigInt(metrics.proposal_validation_ns) +
    (process.hrtime.bigint() - validationStarted)).toString();
  return true;
}

async function sendPrepare(proposalMessage) {
  if (sentPrepare.has(proposalMessage.digest)) return;
  const slot=flight.body;
  if(slot.timeout||slot.lock||slot.prepare||slot.proposal&&slot.proposal.digest!==proposalMessage.digest)
    throw Error("occupied prepare slot");
  const body = {
    epoch: state.gamma.epoch,
    height: proposalMessage.body.height,
    round: proposalMessage.body.round,
    proposal_digest: proposalMessage.digest,
    predecessor_state_root: state.state_root
  };
  const message = signed("PREPARE", body);
  writeFlight("prepare",()=>flight.prepared(state,proposalMessage,message));
  sentPrepare.add(proposalMessage.digest);
  await handleMessage(message, true);
  await broadcast(message);
}

async function sendCommit(proposalDigest, height, round) {
  if (sentCommit.has(proposalDigest)) return;
  const p=proposals.get(proposalDigest);
  const slot=flight.body;
  if(!p||height!==currentHeight()||round!==String(roundNumber())||slot.timeout||slot.lock||!slot.prepare||
     slot.proposal.digest!==proposalDigest)return;
  const evidence=[...voteMap(prepareVotes,proposalDigest).values()].filter(v=>prepareMatches(p,v));
  if(evidence.length<q||!evidence.some(v=>v.signer_id===id))return;
  const body = {
    epoch: state.gamma.epoch,
    height,
    round,
    proposal_digest: proposalDigest,
    predecessor_state_root: state.state_root
  };
  const message = signed("COMMIT", body);
  writeFlight("commit",()=>flight.committed(state,p,message,evidence));
  sentCommit.add(proposalDigest);
  event("LOCK_DURABLE",{height,round,digest:proposalDigest,quorum:evidence.length});
  await handleMessage(message, true);
  await broadcast(message);
}

function voteMap(map, digest) {
  if (!map.has(digest)) map.set(digest, new Map());
  return map.get(digest);
}

async function maybeFinalize(proposalDigest) {
  if (committedDigests.has(proposalDigest)) return;
  const proposal = proposals.get(proposalDigest);
  const commits = commitVotes.get(proposalDigest);
  if (!proposal || !commits || commits.size < q) return;
  if (proposal.body.height !== currentHeight()) return;
  const acceptedVotes = [...commits.values()].filter((v) => matchesVote(proposal, v));
  if (acceptedVotes.length < q) return;
  if(proposal.body.timeout_qcs.length!==roundNumber()||
    flight.body.lock&&flight.body.proposal.digest!==proposalDigest){
    quarantine(state,"contradictory-decision",new Error("decision conflicts with local evidence"));
    throw Error("decision conflicts with local evidence");
  }
  const finalizeStarted = process.hrtime.bigint();
  const next = finalizeCommittedBlock(state, {
    proposer: proposal.body.proposer,
    timeout_qcs: proposal.body.timeout_qcs,
    work_admissions: proposal.body.work_admissions
  });
  metrics.finalize_ns = (BigInt(metrics.finalize_ns) +
    (process.hrtime.bigint() - finalizeStarted)).toString();
  persistCandidate(next, proposal, acceptedVotes);
  state = next;
  writeFlight("clear",()=>flight.reset(state));
  committedDigests.add(proposalDigest);
  mempool = mempool.filter((work) => !proposal.body.work_admissions.some((included) => included.work_id === work.work_id));
  metrics.commits += 1;
  metrics.last_commit_at_ms = Date.now();
  const started = heightStartedAt.get(proposal.body.height);
  if (started !== undefined) metrics.commit_latencies_ms.push(Date.now() - started);
  recordCommit({
    height: state.height,
    proposer: proposal.body.proposer,
    round: proposal.body.round,
    proposal_digest: proposalDigest,
    state_root: state.state_root,
    commit_signers: acceptedVotes.map((v) => v.signer_id).sort(utf8Compare)
  });
  clearTimer();
  timeoutPrefix = [];
  proposedKey = null;
  proposals.clear();
  prepareVotes.clear();
  commitVotes.clear();
  timeoutVotes.clear();
  timeoutVoteDigestBySignerRound.clear();
  sentPrepare.clear();
  sentCommit.clear();
  saveMetrics();
  if (autoDriveUntilHeight !== null && BigInt(state.height) < autoDriveUntilHeight) {
    setImmediate(() => {
      if (shuttingDown || storageError) return;
      drive().catch((error) => event("AUTO_DRIVE_ERROR", { message: error.message }));
    });
  }
}

async function initiateTimeout(height, round) {
  if (storageError || shuttingDown) return;
  if (height !== currentHeight() || round !== roundNumber()) return;
  if(flight.body.lock||flight.body.timeout){await repeatFlight();return;}
  const body = expectedTimeoutBody(state, timeoutPrefix);
  const digest = timeoutQcDigest(body);
  const signerRoundKey = timeoutSignerRoundKey(body, id);
  const previousDigest = timeoutVoteDigestBySignerRound.get(signerRoundKey);
  if (previousDigest !== undefined) {
    if (previousDigest !== digest) throw new Error("honest timeout signer attempted conflicting vote");
    return;
  }
  timeoutVoteDigestBySignerRound.set(signerRoundKey, digest);
  const signature = crypto.sign(null, timeoutVoteSigningBytes(digest), privateKey).toString("base64");
  metrics.signatures_created += 1;
  metrics.timeout_votes += 1;
  const vote = { type: "TIMEOUT_VOTE", body, digest, signer_id: id, signature };
  writeFlight("timeout",()=>flight.expired(state,vote));
  event("TIMEOUT_VOTE_SENT", { height, round, proposer: body.selected_proposer, digest });
  await handleTimeoutVote(vote, true);
  await broadcast(vote);
}

function verifyTimeoutVote(vote) {
  if (vote.type !== "TIMEOUT_VOTE" || vote.digest !== timeoutQcDigest(vote.body)) return false;
  const key = publicKeys[vote.signer_id];
  if (!key) return false;
  metrics.signatures_verified += 1;
  return crypto.verify(null, timeoutVoteSigningBytes(vote.digest), key, Buffer.from(vote.signature, "base64"));
}

async function handleTimeoutVote(vote, self = false) {
  if (!self) {
    if (!verifyTimeoutVote(vote)) throw new Error("timeout vote signature invalid");
  }
  const expected = expectedTimeoutBody(state, timeoutPrefix);
  if (canonicalize(vote.body) !== canonicalize(expected)) throw new Error("timeout vote body not locally valid");
  const signerRoundKey = timeoutSignerRoundKey(vote.body, vote.signer_id);
  const previousDigest = timeoutVoteDigestBySignerRound.get(signerRoundKey);
  if (previousDigest !== undefined && previousDigest !== vote.digest) {
    throw new Error("timeout signer equivocated in one height and round");
  }
  timeoutVoteDigestBySignerRound.set(signerRoundKey, vote.digest);
  const votes = voteMap(timeoutVotes, vote.digest);
  votes.set(vote.signer_id, vote.signature);
  if (votes.size < q) return;
  const qc = {
    body: vote.body,
    qc_digest: vote.digest,
    proof: [...votes.entries()].sort((left, right) => utf8Compare(left[0], right[0])).map(([signer_id, signature]) => ({ signer_id, signature }))
  };
  validateTimeoutPrefix(state, [...timeoutPrefix, qc]);
  advanceCertified([...timeoutPrefix,qc]);
  metrics.timeout_qcs += 1;
  event("TIMEOUT_QC_ACCEPTED", {
    height: qc.body.height,
    round: qc.body.round,
    proposer: qc.body.selected_proposer,
    signers: qc.proof.map((entry) => entry.signer_id)
  });
  if (timeoutPrefix.length % state.gamma.validators.length === 0) {
    const nextContext = timeoutCycleContext(state, timeoutPrefix.length);
    event("TIMEOUT_CYCLE_RESET", {
      height: qc.body.height,
      completed_cycle: qc.body.cycle,
      next_cycle: String(nextContext.cycle),
      prefix_length: timeoutPrefix.length
    });
  }
  timeoutVotes.clear();
  proposedKey = null;
  await drive();
}

async function handleMessage(message, self = false) {
  assertReady();
  if (message.type === "TIMEOUT_VOTE") return handleTimeoutVote(message, self);
  if (!self && !verify(message)) throw new Error("network message signature invalid");
  if (message.type === "PRE_PREPARE") {
    if (message.signer_id !== message.body.proposer) throw new Error("proposal signer mismatch");
    validatePrePrepare(message);
    if (message.body.timeout_qcs.length > timeoutPrefix.length) {
      advanceCertified(message.body.timeout_qcs);scheduleTimeout();
    }
    if(flight.body.proposal&&flight.body.proposal.digest!==message.digest)
      throw Error("different proposal in an occupied slot");
    if(flight.body.timeout&&!flight.body.proposal)throw Error("timeout slot already spent");
    proposals.set(message.digest, message);
    event("PRE_PREPARE_ACCEPTED", { digest: message.digest, height: message.body.height, round: message.body.round });
    const oldHeight=currentHeight();
    if(!flight.body.timeout)await sendPrepare(message);
    if(currentHeight()===oldHeight)await maybeFinalize(message.digest);
    return;
  }
  if (message.type === "PREPARE") {
    if (message.body.epoch!==state.gamma.epoch||message.body.height !== currentHeight() ||
        message.body.predecessor_state_root!==state.state_root||message.body.round!==String(roundNumber()))
      throw new Error("prepare context mismatch");
    const p=proposals.get(message.body.proposal_digest);
    if(p&&!prepareMatches(p,message))throw Error("prepare does not match proposal");
    const votes = voteMap(prepareVotes, message.body.proposal_digest);
    votes.set(message.signer_id,message);
    if (votes.size >= q && proposals.has(message.body.proposal_digest)) {
      await sendCommit(message.body.proposal_digest, message.body.height, message.body.round);
    }
    return;
  }
  if (message.type === "COMMIT") {
    if (message.body.epoch!==state.gamma.epoch||message.body.height!==currentHeight()||
        message.body.round!==String(roundNumber())||message.body.predecessor_state_root!==state.state_root) {
      throw new Error("commit context mismatch");
    }
    const votes = voteMap(commitVotes, message.body.proposal_digest);
    votes.set(message.signer_id, message);
    await maybeFinalize(message.body.proposal_digest);
    return;
  }
  throw new Error(`unsupported message type ${message.type}`);
}

function jsonResponse(response, status, object) {
  const body = JSON.stringify(object);
  response.writeHead(status, { "content-type": "application/json", "content-length": Buffer.byteLength(body) });
  response.end(body);
}

function isAuthorizedControlRequest(request) {
  const authorization = request.headers.authorization;
  if (typeof authorization !== "string" || !authorization.startsWith("Bearer ")) return false;
  const supplied = Buffer.from(authorization.slice("Bearer ".length), "utf8");
  const expected = Buffer.from(controlToken, "utf8");
  return supplied.length === expected.length && crypto.timingSafeEqual(supplied, expected);
}

function rejectUnauthorizedControlRequest(request, response) {
  event("CONTROL_REJECTED", { url: request.url });
  const body = JSON.stringify({ error: "unauthorized" });
  response.writeHead(401, {
    "content-type": "application/json",
    "content-length": Buffer.byteLength(body),
    "www-authenticate": "Bearer"
  });
  response.end(body);
}

const server = http.createServer((request, response) => {
  if (request.method === "POST" && request.url?.startsWith("/control/") &&
      !isAuthorizedControlRequest(request)) {
    rejectUnauthorizedControlRequest(request, response);
    request.resume();
    return;
  }
  const chunks = [];
  let size = 0;
  request.on("data", (chunk) => {
    size += chunk.length;
    if (size > 8 * 1024 * 1024) request.destroy(new Error("request too large"));
    else chunks.push(chunk);
  });
  request.on("end", async () => {
    try {
      if (storageError && !(request.method === "POST" && request.url === "/control/stop")) {
        jsonResponse(response, request.method === "GET" && request.url === "/status" ? 200 : 503, {
          identity_id: id, ready: false, recovery_required: true, storage_error: storageError,
          journal_height: store.lastJournaled, persisted_height: store.lastStored
        });
        return;
      }
      const raw = Buffer.concat(chunks);
      if (request.method === "GET" && request.url === "/status") {
        jsonResponse(response, 200, {
          identity_id: id,
          ready: true,
          profile: "L1",
          locked_digest: flight.body.lock ? flight.body.proposal.digest : null,
          prepared_digest: flight.body.prepare ? flight.body.proposal.digest : null,
          timeout_signed: !!flight.body.timeout,
          journal_height: store.lastJournaled,
          persisted_height: store.lastStored,
          rename_retries: store.retries,
          height: state.height,
          state_root: state.state_root,
          authorization_hash: authorizationHash(state),
          current_height: currentHeight(),
          current_round: String(roundNumber()),
          timeout_cycle: String(timeoutCycleContext(state, roundNumber()).cycle),
          timeout_cycle_position: String(timeoutCycleContext(state, roundNumber()).cycle_position),
          current_proposer: currentProposer(state, timeoutPrefix),
          timeout_prefix_length: timeoutPrefix.length,
          mempool_size: mempool.length,
          work_balances: state.lambda.work_balances,
          consumed_nullifiers: state.lambda.consumed_nullifiers.length,
          scheduler_weights: state.omega.scheduler_weights,
          metrics: {
            ...metrics,
            cpu_usage_us: process.cpuUsage(),
            rss_bytes: process.memoryUsage().rss
          }
        });
        return;
      }
      if (request.method === "GET" && request.url.startsWith("/client/committed")) {
        // Read-only commit probe for the open-loop load generator: reports whether
        // a given work_id has been committed, plus the current committed count, so
        // end-to-end latency can be measured against the querying client's own clock.
        const query = new URL(request.url, "http://127.0.0.1").searchParams;
        const wid = query.get("wid");
        jsonResponse(response, 200, {
          identity_id: id,
          height: state.height,
          accepted_ids_count: state.lambda.accepted_ids.length,
          committed: wid ? state.lambda.accepted_ids.includes(wid) : null
        });
        return;
      }
      const body = raw.length === 0 ? {} : JSON.parse(raw.toString("utf8"));
      if (request.method === "POST" && request.url === "/message") {
        metrics.messages_received += 1;
        metrics.bytes_received += raw.length;
        await handleMessage(body, false);
        jsonResponse(response, 200, { ok: true });
        return;
      }
      if (request.method === "POST" && request.url === "/client/work") {
        validateWorkAdmission(state, body, BigInt(currentHeight()));
        if (!mempool.some((work) => work.work_id === body.work_id)) mempool.push(body);
        jsonResponse(response, 200, { ok: true, mempool_size: mempool.length });
        return;
      }
      if (request.method === "POST" && request.url === "/control/drive") {
        await drive();
        jsonResponse(response, 200, { ok: true });
        return;
      }
      if (request.method === "POST" && request.url === "/control/silent") {
        silentHeights = new Set((body.heights ?? []).map(String));
        jsonResponse(response, 200, { ok: true, silent_heights: [...silentHeights] });
        return;
      }
      if (request.method === "POST" && request.url === "/control/stop") {
        jsonResponse(response, 200, { ok: true });
        beginShutdown();
        return;
      }
      jsonResponse(response, 404, { error: "not found" });
    } catch (error) {
      if (storageError) {
        jsonResponse(response, 503, { ready: false, recovery_required: true, storage_error: storageError });
        return;
      }
      event("REQUEST_REJECTED", { url: request.url, error: String(error.message ?? error) });
      jsonResponse(response, 400, { error: String(error.message ?? error) });
    }
  });
});

server.listen(config.port, config.bind_host ?? "127.0.0.1", () => {
  saveMetrics();
  event("READY", { port: config.port, height: state.height, state_root: state.state_root });
  process.stdout.write(JSON.stringify({ status: "READY", identity_id: id, port: config.port }) + "\n");
});

let shuttingDown = false;
function beginShutdown() {
  if (shuttingDown) return;
  shuttingDown = true;
  clearTimer();
  // Let libuv finish outstanding close callbacks, including those belonging
  // to outbound HTTP traffic. Do not force process.exit() from a close callback.
  server.close();
  server.closeIdleConnections?.();
  setTimeout(() => server.closeAllConnections?.(), 500).unref();
}
process.on("SIGTERM", beginShutdown);
