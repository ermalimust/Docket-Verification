// Storage for the single-writer, fixed-configuration RC7 prototype (Node >= 22).
// One synced decision per committed height. The JSON image is a materialization.
// Assumes trustworthy local files, no rollback of all files and one writer per
// data directory. This does not replace a host's lock or signing journal.
import fs from "node:fs";
import path from "node:path";
import { canonicalize, utf8Compare } from "../common/canonical_json.mjs";
import {
  finalizeCommittedBlock, schedulerRoot, stateRoot
} from "../reference_model/reference_model.mjs";
import { verifyNetworkMessage } from "./network_crypto.mjs";

function check(ok, text) {
  if (!ok) throw new Error("checkpoint: " + text);
}

function readOptional(file) {
  try { return fs.readFileSync(file, "utf8"); }
  catch (e) { if (e.code !== "ENOENT") throw e; return null; }
}

function parseLines(text, name) {
  check(text.length > 0 && text.endsWith("\n"), name + " missing or incomplete");
  return text.slice(0, -1).split("\n").map((row) => JSON.parse(row));
}

function validateImage(state) {
  check(state && typeof state.height === "string" && /^(0|[1-9][0-9]*)$/.test(state.height),
        "invalid snapshot height");
  check(state.state_root === stateRoot(state), "snapshot root mismatch");
}

// A resolution carries the proposal and the individual signed COMMIT messages.
// They must all refer to this exact proposal and predecessor, from distinct members.
export function matchesVote(proposal, vote) {
  const p = proposal.body;
  const b = vote?.body;
  return vote?.type === "COMMIT" && b && b.epoch === p.epoch && b.height === p.height &&
    b.round === p.round && b.proposal_digest === proposal.digest &&
    b.predecessor_state_root === p.predecessor_state_root;
}

export function replayOne(state, row, publicKeys, quorum) {
  const { proposal, votes } = row;
  const p = proposal.body;
  check(row.kind === "decision" && proposal.type === "PRE_PREPARE" &&
    proposal.signer_id === p.proposer && publicKeys.has(p.proposer) &&
    verifyNetworkMessage(proposal, publicKeys.get(p.proposer)), "proposal evidence");
  check(p.epoch === state.gamma.epoch && p.height === (BigInt(state.height) + 1n).toString() &&
    p.predecessor_state_root === state.state_root && p.scheduler_root === schedulerRoot(state) &&
    Array.isArray(p.timeout_qcs) && p.round === String(p.timeout_qcs.length),
    "decision chain mismatch");
  check(Array.isArray(votes) && votes.length >= quorum, "incomplete certificate");
  const seen = new Set();
  for (const v of votes) {
    check(matchesVote(proposal, v) && publicKeys.has(v.signer_id) && !seen.has(v.signer_id) &&
      verifyNetworkMessage(v, publicKeys.get(v.signer_id)), "commit evidence");
    seen.add(v.signer_id);
  }
  const next = finalizeCommittedBlock(state, p);
  check(next.height === p.height && next.state_root === row.state_root, "replay mismatch");
  return next;
}

export class CheckpointStore {
  constructor(dir, node, genesis, emit) {
    this.statePath = path.join(dir, "state.json");
    this.tmp = this.statePath + ".tmp";
    this.log = path.join(dir, "decisions.ndjson");
    this.events = path.join(dir, "events.ndjson");
    this.emit = emit;
    this.genesis = genesis;
    this.node = node;
    this.phase = "open";
    this.lastStored = null;
    this.lastJournaled = null;
    this.retries = 0;
    validateImage(genesis);
    this.keys = new Map(genesis.gamma.validators.map((v) => [v.identity_id, v.public_key_pem]));
    this.q = Number(genesis.gamma.q);
    check(this.keys.has(node) && this.keys.size === genesis.gamma.validators.length &&
      Number.isSafeInteger(this.q) && this.q > 0 && this.q <= this.keys.size, "genesis configuration");
  }

  // Fail closed on incomplete, inconsistent or unanchored storage. A .tmp
  // file alone never constitutes a decision. Rebuild only by checked replay.
  recover() {
    const journal = readOptional(this.log);
    const image = readOptional(this.statePath);
    const temp = readOptional(this.tmp);
    const trace = readOptional(this.events);
    const header = { format: "docket-decisions-v1", node: this.node,
                     genesis: this.genesis.state_root, height: this.genesis.height };
    let current = this.genesis;
    const notifications = new Map();
    const roots = new Map([[current.height, current.state_root]]);
    if (journal === null) {
      check(image === null && temp === null && !trace, "missing journal in existing run");
      fs.writeFileSync(this.log, JSON.stringify(header) + "\n", { flag: "wx", flush: true });
    } else {
      const rows = parseLines(journal, "decision journal");
      check(canonicalize(rows[0]) === canonicalize(header), "wrong journal origin");
      for (let i = 1; i < rows.length; ++i) {
        current = replayOne(current, rows[i], this.keys, this.q);
        roots.set(current.height, current.state_root);
        const { proposal, votes } = rows[i];
        notifications.set(current.height, {
          height: current.height, state_root: current.state_root, round: proposal.body.round,
          proposer: proposal.body.proposer, proposal_digest: proposal.digest,
          commit_signers: votes.map(v => v.signer_id).sort(utf8Compare)
        });
      }
    }
    this.logSize = fs.statSync(this.log).size;
    this.lastJournaled = current.height;
    if (trace) {
      for (const ev of parseLines(trace, "event history")) {
        if (ev.type === "COMMITTED") {
          const record = notifications.get(ev.height);
          check(record && record.proposal_digest === ev.proposal_digest &&
            record.proposer === ev.proposer && record.round === ev.round, "duplicate or inconsistent commit event");
          notifications.delete(ev.height);
        }
        if (["DECIDED", "COMMITTED", "PERSIST_OK", "READY", "PERSIST_FAILED"].includes(ev.type)) {
          check(ev.identity_id === this.node && roots.get(ev.height) === ev.state_root &&
                roots.has(ev.height), "event absent from verified journal");
        }
      }
    }
    let old = null;
    if (image !== null) {
      old = JSON.parse(image);
      validateImage(old);
      check(roots.get(old.height) === old.state_root, "snapshot not on verified chain");
      this.lastStored = old.height;
    }
    if (temp !== null) {
      // Incomplete writes must be examined rather than silently discarded.
      const staged = JSON.parse(temp);
      validateImage(staged);
      check(roots.get(staged.height) === staged.state_root, "unexplained temporary image");
    }
    if (old?.state_root !== current.state_root || temp !== null) {
      this.install(current);
      if (journal !== null) this.emit("REPLAY_INSTALLED", {
        from_height: old?.height ?? null, height: current.height, state_root: current.state_root
      });
    }
    // An exit may occur between installation and the separate observation
    // event. Reconstruct the missing observation once, and flag its time as
    // replay time so latency calculations can exclude it.
    for (const record of notifications.values()) {
      this.emit("COMMITTED", { ...record, recovered: true });
    }
    this.phase = "ready";
    return current;
  }

  save(previous, next, proposal, votes) {
    this.phase = "journal";
    check(previous.height === this.lastStored && this.lastJournaled === previous.height &&
          (BigInt(previous.height) + 1n).toString() === next.height &&
          proposal.body.height === next.height && proposal.body.predecessor_state_root === previous.state_root &&
          votes.length >= this.q && votes.every((v) => matchesVote(proposal, v)) &&
          new Set(votes.map((v) => v.signer_id)).size === votes.length, "nonconsecutive decision");
    // Signatures were verified by handleMessage before insertion into commitVotes.
    const row = { kind: "decision", proposal, votes, state_root: next.state_root };
    // r+ does not silently create a replacement journal if the file disappears.
    const fd = fs.openSync(this.log, "r+");
    try {
      const bytes = Buffer.from(JSON.stringify(row) + "\n", "utf8");
      const start = fs.fstatSync(fd).size;
      check(start === this.logSize, "journal size changed");
      let total = 0;
      while (total < bytes.length) {
        const n = fs.writeSync(fd, bytes, total, bytes.length - total, start + total);
        check(n > 0, "short write");
        total += n;
      }
      fs.fsyncSync(fd);
      this.logSize += total;
    } finally { fs.closeSync(fd); }
    this.lastJournaled = next.height;
    this.install(next);
    this.phase = "ready";
  }

  install(next) {
    this.phase = "snapshot";
    const bytes = JSON.stringify(next, null, 2) + "\n";
    fs.writeFileSync(this.tmp, bytes, { flush: true });
    this.phase = "rename";
    const delays = [10, 20, 40, 80];
    for (let attempt = 0; ; ++attempt) {
      try { fs.renameSync(this.tmp, this.statePath); break; }
      catch (err) {
        if (!["EPERM", "EBUSY", "EACCES"].includes(err.code) || attempt >= delays.length) throw err;
        this.retries++;
        this.emit("RENAME_RETRY", { height: next.height, code: err.code, delay_ms: delays[attempt] });
        // Keep the state transition synchronous. No other callback may observe
        // or modify the candidate while replacement is in progress.
        Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, delays[attempt]);
      }
    }
    this.phase = "readback";
    check(fs.readFileSync(this.statePath, "utf8") === bytes, "readback mismatch");
    this.lastStored = next.height;
    this.emit("PERSIST_OK", { height: next.height, state_root: next.state_root });
  }
}
