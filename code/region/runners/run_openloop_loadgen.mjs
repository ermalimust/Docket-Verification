// One independent cell in a fresh directory. Preserve actual injection outcomes.
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {

  signWorkAdmission
} from "../code/reference_model/reference_model.mjs";
import { controlRequestHeaders, resolveControlToken } from "./control_auth.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..", "..");

function argValue(flag, fallback) {
  const index = process.argv.indexOf(flag);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

const targets = argValue("--targets", "127.0.0.1:19400").split(",").map((s) => s.trim());
const lambdas = argValue("--lambdas", "50,100,200,400").split(",").map((s) => Number.parseInt(s, 10));
const secondsPerStep = Number.parseInt(argValue("--seconds", "60"), 10);
const warmupSeconds = Number.parseInt(argValue("--warmup", "10"), 10);
const tracerEvery = Number.parseInt(argValue("--tracer-every", "20"), 10);
const outDir = argValue("--out", path.join(root, "experiments", "runs", "rc7", "openloop-01"));
const policyKeyPath = argValue("--policy-key", "");
const controlToken = resolveControlToken(argValue("--control-token-file", ""));
const campaignId = argValue("--campaign-id", "manual-openloop");
const replicate = Number.parseInt(argValue("--replicate", "1"), 10);

if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(campaignId)) {
  throw new Error("--campaign-id must use 1-64 safe identifier characters");
}
if (!Number.isSafeInteger(replicate) || replicate < 1) throw new Error("--replicate must be a positive integer");
if (!targets.length || targets.some((target) => !target)) throw new Error("--targets must not be empty");
if (!lambdas.length || lambdas.some((lambda) => !Number.isSafeInteger(lambda) || lambda <= 0)) {
  throw new Error("--lambdas must contain positive integers");
}
if (!Number.isSafeInteger(secondsPerStep) || secondsPerStep <= 0) throw new Error("--seconds must be positive");
if (!Number.isSafeInteger(warmupSeconds) || warmupSeconds < 0) throw new Error("--warmup must be non-negative");
if (!Number.isSafeInteger(tracerEvery) || tracerEvery <= 0) throw new Error("--tracer-every must be positive");

fs.mkdirSync(outDir, { recursive: true });
const resultPath = path.join(outDir, "OPENLOOP_RESULTS.ndjson");
if (fs.existsSync(resultPath) && fs.statSync(resultPath).size > 0) {
  throw new Error(`refusing to append to existing result file: ${resultPath}`);
}

if(!policyKeyPath||!fs.existsSync(policyKeyPath))throw Error('missing provisioned policy');
const policy=JSON.parse(fs.readFileSync(policyKeyPath,'utf8'));
if(!process.argv.includes('--out')||targets.length!==7||lambdas.length!==1)throw Error('one isolated seven-validator cell required');
const validatorIds = targets.map((_, i) => `v${i + 1}`);

let workCounter = 0;
function makeWork(expiryHeight) {
  workCounter += 1;
  const tag = `openloop-${workCounter}`;
  const subject = validatorIds[workCounter % validatorIds.length];
  return signWorkAdmission({
    version: "accuchain-rc7-work-v1",
    epoch: "1",
    subject_validator: subject,
    policy_id: "policy-main",
    replay_domain: "openloop",
    semantic_commitment: crypto.createHash("sha256").update(`${tag}|sem`).digest("hex"),
    amount: "1",
    source_height: "0",
    expiry_height: String(expiryHeight),
    payload_digest: crypto.createHash("sha256").update(`${tag}|pay`).digest("hex"),
    binding_digest: crypto.createHash("sha256").update(`${tag}|bind`).digest("hex"),
    submitter_nonce: `w.${workCounter}`
  }, policy.private_key_pem);
}

async function post(target, endpoint, body) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 5000);
  try {
    const response = await fetch(`http://${target}${endpoint}`, {
      method: "POST",
      headers: endpoint.startsWith("/control/")
        ? controlRequestHeaders(controlToken, true)
        : { "content-type": "application/json" },
      body: JSON.stringify(body),
      signal: controller.signal
    });
    await response.arrayBuffer();
    return response.ok;
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
  }
}

async function get(target, endpoint) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 5000);
  try {
    const response = await fetch(`http://${target}${endpoint}`, { signal: controller.signal });
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

function percentile(values, p) {
  if (!values.length) return null;
  const s = [...values].sort((a, b) => a - b);
  return s[Math.min(s.length - 1, Math.max(0, Math.ceil(p * s.length) - 1))];
}

// Round-robin target selection spreads injection across all validators' mempools.
let rr = 0;
function nextTarget() {
  const t = targets[rr % targets.length];
  rr += 1;
  return t;
}

async function committedCount() {
  // Committed-work high-water mark across validators. Retry a few times because
  // under heavy local injection load a single poll round can all time out, which
  // would otherwise read as 0 and zero out goodput. Take the max across nodes and
  // across retries so a transient timeout never lowers the reading.
  let best = null;
  for (let attempt = 0; attempt < 3; attempt += 1) {
    const counts = await Promise.all(targets.map((t) => get(t, "/client/committed")));
    const valid = counts.filter(Boolean).map((c) => Number(c.accepted_ids_count)).filter(Number.isFinite);
    if (valid.length) {
      const m = Math.max(...valid);
      if (best === null || m > best) best = m;
    }
    if (valid.length >= Math.ceil(targets.length / 2)) break; // enough nodes answered
    await new Promise((r) => setTimeout(r, 200));
  }
  return best; // null only if every node was unreachable across all retries
}

async function committedHeightSnapshot() {
  // Capture all replicas' committed heights at one measurement boundary. The
  // replicas can differ by a few in-flight blocks, so the minimum height is the
  // latest height that every collected log must contain for same-height checks.
  for (let attempt = 0; attempt < 3; attempt += 1) {
    const statuses = await Promise.all(targets.map((target) => get(target, "/status")));
    const observations = statuses.map((status, index) => {
      const height = Number(status?.height);
      if (!status || !status.ready || status.recovery_required || status.identity_id!==validatorIds[index] ||
          status.height!==status.persisted_height||status.height!==status.journal_height||!Number.isSafeInteger(height) || height < 0 || typeof status.state_root !== "string") {
        return null;
      }
      return {
        target: validatorIds[index],
        identity_id: status.identity_id,
        height,
        state_root: status.state_root
      };
    }).filter(Boolean);
    if (observations.length === targets.length) {
      const heights = observations.map((entry) => entry.height);
      return {
        minimum: Math.min(...heights),
        maximum: Math.max(...heights),
        observations
      };
    }
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  return null;
}

async function traceLatency(work, deadlineMs, obs) {
  // Send a tracer tx to all validators, then poll for its commit on OUR clock.
  // Probe every target (not just one) because under cross-region lag some nodes
  // trail the quorum; the tx is committed as soon as ANY node reports it.
  const t0 = Date.now();
  const replies=await Promise.all(targets.map(t=>post(t,"/client/work",work)));
  obs.http_ok=replies.filter(Boolean).length;obs.reply_ms=Date.now()-t0;
  while (Date.now() < deadlineMs) {
    const probes = await Promise.all(targets.map((t) => get(t, `/client/committed?wid=${work.work_id}`)));
    if (probes.some((p) => p && p.committed)){
      const observed=Date.now();obs.late=observed>deadlineMs;
      return obs.late?null:observed-t0;
    }
    await new Promise((r) => setTimeout(r, 50));
  }
  return null; // never committed within deadline (overload)
}

async function runStep(lambda, stepOrdinal) {
  const intervalMs = 1000 / lambda;
  const expiry = 10_000_000; // effectively unbounded for the run
  const latencies = [];
  const ledger=[],pending=new Set();
  const tracerPromises = new Set();
  let injectedTotal = 0;
  let injectCounterForTracer = 0;
  let activeTracers = 0;
  let tracersStarted = 0;
  let running = true;

  const stepStartMs = Date.now();
  const measure = {
    startCount: null,
    startHeightSnapshot: null,
    startMs: null,
    startInjected: null,
    deadlineMs: null,
    endCount: null,
    endHeightSnapshot: null,
    endMs: null,
    endInjected: null
  };

  // Injector: fire-and-forget at the target rate.
  const tickMs = Math.max(2, intervalMs);
  const perTick = Math.max(1, Math.round(tickMs / intervalMs));
  const injector = setInterval(() => {
    for (let k = 0; k < perTick; k += 1) {
      injectCounterForTracer += 1;
      const work = makeWork(expiry);
      injectedTotal += 1;
      const obs={index:injectedTotal,id:work.work_id,nominal_ms:injectedTotal*intervalMs,
         issued_ms:Date.now()-stepStartMs,measured:measure.startMs!==null,
         candidate:injectCounterForTracer%tracerEvery===0,traced:false,completed_ms:null};
      ledger.push(obs);
      if (injectCounterForTracer % tracerEvery === 0 && measure.startMs !== null && activeTracers < 32) {
        tracersStarted += 1;
        activeTracers += 1;
        obs.traced=true;obs.target='all';
        const tracer = traceLatency(work, measure.deadlineMs,obs)
          .then((lat) => { obs.completed_ms=lat;
            if (lat !== null) latencies.push(lat);
          })
          .finally(() => {
            activeTracers -= 1;
            tracerPromises.delete(tracer);
          });
        tracerPromises.add(tracer);
      } else {
        const address=nextTarget(),started=Date.now();obs.target=validatorIds[targets.indexOf(address)];
        const p=post(address,"/client/work",work).then(ok=>{obs.http_ok=Number(ok);obs.reply_ms=Date.now()-started;}).finally(()=>pending.delete(p));
        pending.add(p);
      }
    }
  }, tickMs);

  // Drive pump: a self-scheduling AWAITED loop (not setInterval). Awaiting each
  // round guarantees the drive requests actually complete before the next round,
  // so they never pile up behind injection traffic in the connection pool. Only
  // the scheduled proposer acts on /control/drive, so poking all nodes is safe.
  const pumpPromise = (async () => {
    while (running) {
      const results = await Promise.all(targets.map((t) => post(t, "/control/drive", {})));
      const ok = results.filter(Boolean).length;
      if (process.env.OPENLOOP_DEBUG) {
        const cnt = await committedCount();
        const st = await get(targets[1], "/status");
        const mp = st ? st.mempool_size : "?";
        const h = st ? st.height : "?";
        process.stderr.write(`[pump] drives_ok=${ok}/${targets.length} count=${cnt} injected=${injectedTotal} mempool=${mp} height=${h}\n`);
      }
      await new Promise((r) => setTimeout(r, 150));
    }
  })();

  // Snapshot committed-count and injection boundaries around a full measurement
  // interval. Each published repeat runs one lambda in a freshly reset cluster.
  await new Promise((resolve, reject) => {
    let boundaryBusy = false;
    const monitor = setInterval(async () => {
      if (boundaryBusy) return;
      boundaryBusy = true;
      try {
        if (measure.startMs === null && Date.now() - stepStartMs >= warmupSeconds * 1000) {
          measure.startCount = await committedCount();
          if (measure.startCount === null) throw new Error("no validator returned the start committed count");
          measure.startHeightSnapshot = await committedHeightSnapshot();
          if (measure.startHeightSnapshot === null) throw new Error("not all validators returned the start height snapshot");
          measure.startMs = Date.now();
          measure.startInjected = injectedTotal;
          measure.deadlineMs = measure.startMs + secondsPerStep * 1000;
        }
        if (measure.startMs !== null && Date.now() >= measure.deadlineMs) {
          running = false;
          clearInterval(injector);
          clearInterval(monitor);
          measure.endInjected = injectedTotal;
          measure.endCount = await committedCount();
          if (measure.endCount === null) throw new Error("no validator returned the end committed count");
          measure.endHeightSnapshot = await committedHeightSnapshot();
          if (measure.endHeightSnapshot === null) throw new Error("not all validators returned the end height snapshot");
          measure.endMs = Date.now();
          resolve();
        }
      } catch (error) {
        running = false;
        clearInterval(injector);
        clearInterval(monitor);
        reject(error);
      } finally {
        boundaryBusy = false;
      }
    }, 100);
  });
  await pumpPromise;
  await Promise.allSettled([...tracerPromises,...pending]);
  if(ledger.some(r=>r.http_ok===undefined))throw Error('missing injection outcome');
  fs.writeFileSync(path.join(outDir,'attempts.ndjson'),ledger.map(r=>JSON.stringify(r)+'\n').join(''),{flag:'wx'});

  const measuredSpanS = (measure.endMs - measure.startMs) / 1000;
  const injectedMeasured = measure.endInjected - measure.startInjected;
  const goodput = measuredSpanS > 0 && measure.endCount !== null && measure.startCount !== null
    ? (measure.endCount - measure.startCount) / measuredSpanS : null;
  const cellId = `${campaignId}-r${String(replicate).padStart(2, "0")}-lambda${lambda}`;

  return {
    schema_version: "docket-openloop-audited-3",
    campaign_id: campaignId,
    cell_id: cellId,
    replicate,
    step_ordinal: stepOrdinal,
    lambda_target: lambda,
    parameters: {
      warmup_seconds: warmupSeconds,
      measurement_seconds: secondsPerStep,
      tracer_every_admissions: tracerEvery,
      target_count: targets.length,
      maximum_active_tracers: 32
    },
    timing: {
      step_started_at_utc: new Date(stepStartMs).toISOString(),
      measurement_started_at_utc: new Date(measure.startMs).toISOString(),
      measurement_ended_at_utc: new Date(measure.endMs).toISOString(),
      measured_span_seconds: measuredSpanS
    },
    committed_count_boundary: {
      start: measure.startCount,
      end: measure.endCount,
      delta: measure.endCount - measure.startCount
    },
    committed_height_boundary: {
      start: measure.startHeightSnapshot,
      end: measure.endHeightSnapshot
    },
    injected: injectedMeasured,
    injected_total_including_warmup: injectedTotal,
    injected_rate: injectedMeasured / measuredSpanS,
    goodput_committed_per_s: goodput,
    latency_ms: {
      samples: latencies.length,
      tracers_started: tracersStarted,
      incomplete_tracers: tracersStarted - latencies.length,
      p50: percentile(latencies, 0.5),
      p95: percentile(latencies, 0.95),
      p99: percentile(latencies, 0.99)
    }
  };
}

// Kick the cluster once so it starts producing blocks.
await Promise.all(targets.map((t) => post(t, "/control/drive", {})));

for (const [index, lambda] of lambdas.entries()) {
  const result = await runStep(lambda, index + 1);
  fs.appendFileSync(resultPath, JSON.stringify(result) + "\n", "utf8");
  process.stdout.write(JSON.stringify({
    lambda, goodput: result.goodput_committed_per_s,
    p50: result.latency_ms.p50, p99: result.latency_ms.p99, samples: result.latency_ms.samples
  }) + "\n");
}

process.stdout.write(JSON.stringify({ status: "OPENLOOP_DONE", steps: lambdas.length, out: resultPath }) + "\n");
