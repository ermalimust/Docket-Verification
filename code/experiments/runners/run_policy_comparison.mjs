// Scheduler-level proposer-policy simulation.
//
// The comparison holds the deterministic opportunity/exclusion interface fixed
// and changes only the selection rule.  It measures allocation, exclusion steps,
// and local selection cost; it is not a network or native-engine benchmark.
//
//   RR        - native round-robin: rotate by committed height in canonical
//               validator order; on timeout advance to the next distinct index.
//   CAROUSEL_INSPIRED_HISTORY
//             - committed-history heuristic inspired by Carousel's use of
//               committed production history; prefer the least recently
//               productive eligible validator.
//   ACCUCHAIN - Docket work-weighted SWRR (the real schedulerOpportunity).
//
// The committed-history heuristic is an intentionally scoped scheduler model,
// not an implementation of Carousel's full protocol.

import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  createGenesis,
  currentProposer,
  finalizeCommittedBlock,
  schedulerOpportunity,
  signWorkAdmission,
  snapshot,
  stateRoot
} from "../code/reference_model/reference_model.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..", "..");
const outDir = path.join(root, "experiments", "runs", "rc7", "policy-comparison-01");
fs.mkdirSync(outDir, { recursive: true });

function argValue(flag, fallback) {
  const i = process.argv.indexOf(flag);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}

const n = Number.parseInt(argValue("--n", "7"), 10);
const heights = Number.parseInt(argValue("--heights", "10000"), 10);
const costWarmupIterations = Number.parseInt(argValue("--cost-warmup", "20000"), 10);
const costTimedIterations = Number.parseInt(argValue("--cost-iters", "100000"), 10);
const costSamples = Number.parseInt(argValue("--cost-samples", "15"), 10);
if (![n, heights, costWarmupIterations, costTimedIterations, costSamples]
    .every((value) => Number.isInteger(value) && value > 0)) {
  throw new Error("n, heights, and cost benchmark parameters must be positive integers");
}

function deterministicSigningIdentity(identityId) {
  const seed = crypto.createHash("sha256")
    .update(`ACCUCHAIN|POLICY-SIMULATION|${identityId}`)
    .digest();
  const pkcs8 = Buffer.concat([
    Buffer.from("302e020100300506032b657004220420", "hex"),
    seed
  ]);
  const privateKey = crypto.createPrivateKey({ key: pkcs8, format: "der", type: "pkcs8" });
  const publicKey = crypto.createPublicKey(privateKey);
  return {
    identity_id: identityId,
    public_key_pem: publicKey.export({ type: "spki", format: "pem" }),
    private_key_pem: privateKey.export({ type: "pkcs8", format: "pem" })
  };
}

// Build a genesis whose committed work is skewed (validator v1 does the most),
// matching the paper's B4 profile, so allocation differences are visible.
function buildState() {
  const validators = Array.from({ length: n }, (_, i) => deterministicSigningIdentity(`v${i + 1}`));
  const policy = deterministicSigningIdentity("policy-main");
  const f = Math.floor((n - 1) / 3);
  const q = 2 * f + 1;
  const genesis = createGenesis({
    validators: validators.map(({ identity_id, public_key_pem }) => ({ identity_id, public_key_pem })),
    policyAuthorities: [{ policy_id: "policy-main", public_key_pem: policy.public_key_pem }],
    f, q,
    parameters: { baseline_weight: 1, weight_cap: 64, g_max: 16, semantic_replay_protection: true, work_weighted_scheduling: true }
  });
  const accountingGenesis = snapshot(genesis);
  // Skewed committed work: v1 at the cap, the rest at baseline (weights 9/1/.. as in B4 for n=4,
  // generalized: v1 gets weight_cap-scaled, others baseline). Use the documented 9/1/1/1 style.
  genesis.omega.scheduler_weights = Object.fromEntries(
    validators.map((v, i) => [v.identity_id, i === 0 ? "9" : "1"])
  );
  genesis.state_root = stateRoot(genesis);
  return { genesis, accountingGenesis, policy, ids: validators.map((v) => v.identity_id) };
}

const { genesis, accountingGenesis, policy, ids } = buildState();

// Canonical tie order shared by RR (same order the engine uses for ties).
function canonicalOrder(state) {
  return state.gamma.validators.map((e) => e.identity_id);
}

// ---- Policies. Each returns a proposer given (state, height, excludedSet). ----

// RR: rotate by height; on exclusion advance to next distinct index.
function rrSelect(state, height, excluded) {
  const order = canonicalOrder(state);
  for (let k = 0; k < order.length; k += 1) {
    const cand = order[(Number(height) + k) % order.length];
    if (!excluded.has(cand)) return cand;
  }
  return null;
}

// Carousel-inspired committed-history heuristic. Track the last opportunity at
// which each validator produced, prefer the least recently productive eligible
// validator, and break ties canonically. This models one scheduler-level use of
// committed history; it does not reproduce Carousel's full protocol.
function committedHistoryFactory(state) {
  const order = canonicalOrder(state);
  const lastProduced = Object.fromEntries(order.map((id) => [id, -1]));
  return {
    select(height, excluded) {
      const eligible = order.filter((id) => !excluded.has(id));
      if (eligible.length === 0) return null;
      // Largest idle gap first (least-recently-produced), tie by canonical order.
      eligible.sort((a, b) => {
        if (lastProduced[a] !== lastProduced[b]) return lastProduced[a] - lastProduced[b];
        return order.indexOf(a) - order.indexOf(b);
      });
      return eligible[0];
    },
    commit(height, proposer) { lastProduced[proposer] = Number(height); }
  };
}

// Docket: the REAL scheduler opportunity over committed weights + priorities.
function accuchainFactory(baseState) {
  let priorities = clone(baseState.omega.scheduler_priorities);
  return {
    select(state, excluded) {
      const opp = schedulerOpportunity(state, priorities, [...excluded]);
      return opp.proposer;
    },
    // advance priorities exactly as the engine does when an opportunity resolves
    resolve(state, excluded) {
      const opp = schedulerOpportunity(state, priorities, [...excluded]);
      priorities = opp.priorities;
      return opp.proposer;
    }
  };
}

function clone(v) { return JSON.parse(JSON.stringify(v)); }

// ---- Scenario A: healthy allocation over `heights` opportunities. ----
// Measures long-run share vs configured weight, HHI, and max gap between turns.
function runAllocation(policy) {
  const state = snapshot(genesis);
  const order = canonicalOrder(state);
  const counts = Object.fromEntries(order.map((id) => [id, 0]));
  const positions = Object.fromEntries(order.map((id) => [id, []]));
  const empty = new Set();

  let history = policy === "CAROUSEL_INSPIRED_HISTORY" ? committedHistoryFactory(state) : null;
  let acc = policy === "ACCUCHAIN" ? accuchainFactory(state) : null;

  for (let h = 0; h < heights; h += 1) {
    let proposer;
    if (policy === "RR") proposer = rrSelect(state, h, empty);
    else if (policy === "CAROUSEL_INSPIRED_HISTORY") {
      proposer = history.select(h, empty);
      history.commit(h, proposer);
    }
    else proposer = acc.resolve(state, empty);
    counts[proposer] += 1;
    positions[proposer].push(h + 1);
  }
  const shares = order.map((id) => counts[id] / heights);
  const hhi = shares.reduce((s, x) => s + x * x, 0);
  const maxGap = Math.max(...order.map((id) => {
    const p = [0, ...positions[id], heights + 1];
    let g = 0; for (let i = 1; i < p.length; i += 1) g = Math.max(g, p[i] - p[i - 1] - 1);
    return g;
  }));
  return { policy, counts, shares, hhi, jain: 1 / (order.length * hhi), max_gap: maxGap };
}

// ---- Admission-semantics baseline: policy-signed cumulative watermark. ----
//
// A cumulative watermark is a legitimate simpler alternative when one stateful
// policy issuer serializes all credit for a subject.  It is not a proposer
// policy, so it is kept out of the scheduler-policy array below.  This model
// compares only accounting composability: K equal unit-credit updates issued
// independently from the same prior watermark versus K per-work Docket admissions.
function runAccountingComparison() {
  const ks = [1, 2, 4, 8, 16];

  function workCore(k) {
    const commitment = crypto.createHash("sha256").update(`independent-work-${k}`).digest("hex");
    return {
      version: "accuchain-rc7-work-v1",
      epoch: "1",
      subject_validator: ids[0],
      policy_id: "policy-main",
      replay_domain: "accounting-comparison-v1",
      semantic_commitment: commitment,
      amount: "1",
      source_height: "0",
      expiry_height: "20",
      payload_digest: crypto.createHash("sha256").update(`payload-${k}`).digest("hex"),
      binding_digest: crypto.createHash("sha256").update(`binding-${ids[0]}`).digest("hex"),
      submitter_nonce: `nonce-${k}`
    };
  }

  function applyCumulativeWatermarks(updates) {
    let sequence = 0;
    let total = 0;
    let accepted = 0;
    for (const update of updates) {
      if (update.sequence > sequence && update.total >= total) {
        sequence = update.sequence;
        total = update.total;
        accepted += 1;
      }
    }
    return { sequence, total, accepted, rejected_stale: updates.length - accepted };
  }

  const rows = ks.map((k) => {
    const works = Array.from({ length: k }, (_, index) =>
      signWorkAdmission(workCore(index + 1), policy.private_key_pem));
    const forwardBase = snapshot(accountingGenesis);
    const reverseBase = snapshot(accountingGenesis);
    const forward = finalizeCommittedBlock(forwardBase, {
      proposer: currentProposer(forwardBase),
      work_admissions: works
    });
    const reverse = finalizeCommittedBlock(reverseBase, {
      proposer: currentProposer(reverseBase),
      work_admissions: [...works].reverse()
    });
    const docketCredit = Number(forward.lambda.epoch_work[ids[0]]);
    if (docketCredit !== k || reverse.state_root !== forward.state_root) {
      throw new Error(`Docket admission commutativity failed for K=${k}`);
    }

    // Concurrent issuances all read watermark (seq=0,total=0), so each proposes
    // the same next pair (1,1).  Without reissuance, only the first can advance.
    const concurrent = applyCumulativeWatermarks(
      Array.from({ length: k }, () => ({ sequence: 1, total: 1 }))
    );
    // A serialized issuer can instead produce dependent cumulative statements.
    const serialized = applyCumulativeWatermarks(
      Array.from({ length: k }, (_, index) => ({ sequence: index + 1, total: index + 1 }))
    );
    if (serialized.total !== k || concurrent.total !== 1) {
      throw new Error(`cumulative-watermark model failed for K=${k}`);
    }
    return {
      independent_attestations: k,
      credit_per_attestation: 1,
      shared_prior_sequence: 0,
      shared_prior_total: 0,
      concurrent_proposed_sequence: 1,
      concurrent_proposed_total: 1,
      docket_retained_credit: docketCredit,
      docket_retention_percent: 100,
      cumulative_retained_credit_without_reissue: concurrent.total,
      cumulative_retention_percent_without_reissue: 100 / k,
      cumulative_reissues_for_full_credit: k - concurrent.total,
      cumulative_serialized_credit: serialized.total,
      docket_freshness_hash_records: 2 * k,
      cumulative_watermark_records: 1,
      docket_order_independent: true
    };
  });

  return {
    baseline: "POLICY_SIGNED_CUMULATIVE_WATERMARK",
    rows,
    serialized_best_case: {
      same_final_credit: true,
      same_bounded_weight: true,
      same_swrr_schedule_given_equal_weight_and_priority_state: true
    },
    scope: "Accounting-semantics comparison. Each concurrent case contains K equal unit-credit attestations that read the same prior watermark (sequence=0,total=0) and propose the same next pair (sequence=1,total=1). The cumulative watermark is safe under a single serialized policy issuer and uses O(1) freshness state per policy/domain/subject. Docket uses per-admission exact IDs and semantic nullifiers to make distinct admissions order-independent; this is not a consensus-safety or scheduler-performance advantage."
  };
}

// ---- Scenario B: silent-proposer recovery. ----
// Two regimes: (i) single silent proposer, (ii) the f validators the policy would
// pick FIRST are all silent (worst case for that policy). Counts distinct
// exclusions (timeouts) until a live proposer is selected.
function runRecovery(policy) {
  const state = snapshot(genesis);
  const f = Math.floor((n - 1) / 3);

  function stepsUntilLive(h, silentCount, history, acc) {
    const excluded = new Set();
    const silent = new Set();
    // Determine which validators are silent: the first `silentCount` the policy
    // would select in sequence (its own worst case).
    let probe = new Set();
    for (let s = 0; s < silentCount; s += 1) {
      const p = nextProposer(policy, state, h, probe, history, acc);
      if (p === null) break;
      silent.add(p);
      probe.add(p);
    }
    let steps = 0;
    let proposer = nextProposer(policy, state, h, excluded, history, acc);
    while (proposer !== null && silent.has(proposer)) {
      excluded.add(proposer);
      steps += 1;
      proposer = nextProposer(policy, state, h, excluded, history, acc);
    }
    return { steps, recovered: proposer !== null && !silent.has(proposer) };
  }

  const single = [];
  const worst = [];
  for (let h = 0; h < Math.min(50, heights); h += 1) {
    const history = policy === "CAROUSEL_INSPIRED_HISTORY" ? committedHistoryFactory(state) : null;
    const acc = policy === "ACCUCHAIN" ? accuchainFactory(state) : null;
    single.push(stepsUntilLive(h, 1, history, acc));
    const history2 = policy === "CAROUSEL_INSPIRED_HISTORY" ? committedHistoryFactory(state) : null;
    const a2 = policy === "ACCUCHAIN" ? accuchainFactory(state) : null;
    worst.push(stepsUntilLive(h, f, history2, a2));
  }
  return {
    policy,
    single_silent_steps_median: median(single.map((r) => r.steps)),
    single_silent_steps_max: Math.max(...single.map((r) => r.steps)),
    f_silent_steps_median: median(worst.map((r) => r.steps)),
    f_silent_steps_max: Math.max(...worst.map((r) => r.steps)),
    recovered_all: single.every((r) => r.recovered) && worst.every((r) => r.recovered)
  };
}
function nextProposer(policy, state, h, excluded, history, acc) {
  if (policy === "RR") return rrSelect(state, h, excluded);
  if (policy === "CAROUSEL_INSPIRED_HISTORY") return history.select(h, excluded);
  return acc.select(state, excluded);
}

function median(a) {
  if (!a.length) return null;
  const s = [...a].sort((x, y) => x - y);
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}

function quantile(values, probability) {
  if (!values.length) return null;
  const ordered = [...values].sort((a, b) => a - b);
  const position = (ordered.length - 1) * probability;
  const lower = Math.floor(position);
  const upper = Math.ceil(position);
  if (lower === upper) return ordered[lower];
  return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower);
}

function makeCostRunner(policy) {
  const state = snapshot(genesis);
  const empty = new Set();
  const history = policy === "CAROUSEL_INSPIRED_HISTORY" ? committedHistoryFactory(state) : null;
  let acc = policy === "ACCUCHAIN" ? accuchainFactory(state) : null;
  let opportunity = 0;
  return (iterations) => {
    for (let i = 0; i < iterations; i += 1) {
      if (policy === "RR") rrSelect(state, opportunity, empty);
      else if (policy === "CAROUSEL_INSPIRED_HISTORY") {
        const proposer = history.select(opportunity, empty);
        history.commit(opportunity, proposer);
      } else acc.resolve(state, empty);
      opportunity += 1;
    }
  };
}

// ---- Scenario C: per-selection microbenchmark. ----
// Warm each policy path before measurement, then interleave multiple timed
// samples so one fixed policy order does not absorb all temporal drift.
function runCosts(policies) {
  const samplesByPolicy = Object.fromEntries(policies.map((policy) => [policy, []]));
  for (const policy of policies) makeCostRunner(policy)(costWarmupIterations);
  for (let sample = 0; sample < costSamples; sample += 1) {
    const rotated = policies.map((_, index) => policies[(index + sample) % policies.length]);
    for (const policy of rotated) {
      const runner = makeCostRunner(policy);
      runner(Math.min(1000, costWarmupIterations));
      const started = process.hrtime.bigint();
      runner(costTimedIterations);
      const elapsed = Number(process.hrtime.bigint() - started);
      samplesByPolicy[policy].push(elapsed / costTimedIterations);
    }
  }
  return policies.map((policy) => {
    const samples = samplesByPolicy[policy];
    const q1 = quantile(samples, 0.25);
    const q3 = quantile(samples, 0.75);
    return {
      policy,
      warmup_iterations: costWarmupIterations,
      timed_iterations_per_sample: costTimedIterations,
      sample_count: samples.length,
      ns_per_selection_median: median(samples),
      ns_per_selection_q1: q1,
      ns_per_selection_q3: q3,
      ns_per_selection_iqr: q3 - q1,
      ns_per_selection_samples: samples
    };
  });
}

const policies = ["RR", "CAROUSEL_INSPIRED_HISTORY", "ACCUCHAIN"];
const allocation = policies.map(runAllocation);
const recovery = policies.map(runRecovery);
const cost = runCosts(policies);
const accounting = runAccountingComparison();

const result = {
  schema_version: "rc7-policy-comparison-3",
  status: "PASS",
  n,
  heights,
  weights: genesis.omega.scheduler_weights,
  allocation,
  recovery,
  cost,
  accounting,
  scope: "Deterministic scheduler-level simulation over a shared opportunity/exclusion interface. The Carousel-inspired committed-history heuristic is not a full Carousel protocol implementation; network timing and native-engine behavior are outside this comparison."
};
fs.writeFileSync(path.join(outDir, "RESULT.json"), JSON.stringify(result, null, 2) + "\n");

// Flat CSVs for the figure.
const allocRows = allocation.map((a) => ({
  policy: a.policy, hhi: a.hhi.toFixed(4), jain: a.jain.toFixed(4), max_gap: a.max_gap,
  v1_share: a.shares[0].toFixed(4)
}));
writeCsv(path.join(outDir, "ALLOCATION.csv"), allocRows, ["policy", "hhi", "jain", "max_gap", "v1_share"]);
const recRows = recovery.map((r) => ({ policy: r.policy, single_silent_steps_max: r.single_silent_steps_max, f_silent_steps_median: r.f_silent_steps_median, f_silent_steps_max: r.f_silent_steps_max, recovered_all: r.recovered_all }));
writeCsv(path.join(outDir, "RECOVERY.csv"), recRows, ["policy", "single_silent_steps_max", "f_silent_steps_median", "f_silent_steps_max", "recovered_all"]);
const costRows = cost.map((c) => ({
  policy: c.policy,
  warmup_iterations: c.warmup_iterations,
  timed_iterations_per_sample: c.timed_iterations_per_sample,
  sample_count: c.sample_count,
  ns_per_selection_median: c.ns_per_selection_median.toFixed(1),
  ns_per_selection_q1: c.ns_per_selection_q1.toFixed(1),
  ns_per_selection_q3: c.ns_per_selection_q3.toFixed(1),
  ns_per_selection_iqr: c.ns_per_selection_iqr.toFixed(1)
}));
writeCsv(path.join(outDir, "COST.csv"), costRows, ["policy", "warmup_iterations",
  "timed_iterations_per_sample", "sample_count", "ns_per_selection_median",
  "ns_per_selection_q1", "ns_per_selection_q3", "ns_per_selection_iqr"]);
const costSampleRows = cost.flatMap((entry) => entry.ns_per_selection_samples.map((value, index) => ({
  policy: entry.policy,
  sample: index + 1,
  ns_per_selection: value.toFixed(3)
})));
writeCsv(path.join(outDir, "COST_SAMPLES.csv"), costSampleRows,
  ["policy", "sample", "ns_per_selection"]);
writeCsv(path.join(outDir, "ACCOUNTING.csv"), accounting.rows, [
  "independent_attestations", "credit_per_attestation", "shared_prior_sequence",
  "shared_prior_total", "concurrent_proposed_sequence", "concurrent_proposed_total",
  "docket_retained_credit", "docket_retention_percent",
  "cumulative_retained_credit_without_reissue", "cumulative_retention_percent_without_reissue",
  "cumulative_reissues_for_full_credit", "cumulative_serialized_credit",
  "docket_freshness_hash_records", "cumulative_watermark_records", "docket_order_independent"
]);

function writeCsv(fp, rows, cols) {
  const lines = [cols.join(",")];
  for (const r of rows) lines.push(cols.map((c) => r[c]).join(","));
  fs.writeFileSync(fp, lines.join("\n") + "\n");
}

process.stdout.write(JSON.stringify({
  status: "POLICY_COMPARISON_PASS", n, heights,
  allocation: allocation.map((a) => ({ policy: a.policy, hhi: Number(a.hhi.toFixed(3)), max_gap: a.max_gap })),
  recovery: recovery.map((r) => ({ policy: r.policy, single_max: r.single_silent_steps_max, f_silent_median: r.f_silent_steps_median, f_silent_max: r.f_silent_steps_max, recovered_all: r.recovered_all })),
  accounting: accounting.rows.map((row) => ({
    k: row.independent_attestations,
    credit_per_attestation: row.credit_per_attestation,
    shared_prior_watermark: [row.shared_prior_sequence, row.shared_prior_total],
    concurrent_proposed_watermark: [row.concurrent_proposed_sequence, row.concurrent_proposed_total],
    docket_retention_percent: row.docket_retention_percent,
    cumulative_retention_percent_without_reissue: row.cumulative_retention_percent_without_reissue,
    cumulative_reissues_for_full_credit: row.cumulative_reissues_for_full_credit
  }))
}, null, 2) + "\n");
