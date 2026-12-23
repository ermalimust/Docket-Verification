import childProcess from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { controlRequestHeaders, createControlToken, replicaEnvironment } from "./control_auth.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..", "..");
const controlToken = createControlToken();
const networkDir = path.join(root, "experiments", "runs", "rc7", "network-smoke-01");
const runDir = path.join(networkDir, "run");
const prior = JSON.parse(fs.readFileSync(path.join(networkDir, "RESULT.json"), "utf8"));
const peers = ["v1", "v2", "v3", "v4"].map((identity_id, index) => ({ identity_id, port: 19101 + index }));
const children = [];

for (const peer of peers) {
  const dir = path.join(runDir, peer.identity_id);
  const out = fs.openSync(path.join(dir, "stdout.log"), "a");
  const err = fs.openSync(path.join(dir, "stderr.log"), "a");
  children.push(childProcess.spawn(process.execPath, [
    path.join(root, "experiments", "code", "bft_prototype", "replica.mjs"),
    "--config",
    path.join(runDir, `${peer.identity_id}.config.json`)
  ], { env: replicaEnvironment(controlToken), stdio: ["ignore", out, err], windowsHide: true }));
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

async function waitFor(predicate, timeoutMs, label) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const value = await predicate();
      if (value) return value;
    } catch {
      // startup races are expected while polling
    }
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  throw new Error(`timeout waiting for ${label}`);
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

try {
  const recovered = await waitFor(async () => {
    const all = await statuses();
    return all.every((status) => status.height === "2") ? all : false;
  }, 10000, "replicas recovered at height 2");
  if (!recovered.every((status) => status.state_root === prior.height_2_state_root)) {
    throw new Error("restart did not recover the committed state root");
  }
  if (!recovered.every((status) => status.authorization_hash === prior.authorization_hash)) {
    throw new Error("restart changed authorization hash");
  }
  const nextProposers = new Set(recovered.map((status) => status.current_proposer));
  if (nextProposers.size !== 1) throw new Error("restart next proposer disagreement");

  await Promise.all(peers.map((peer) => request(peer, "/control/silent", "POST", { heights: [] })));
  await Promise.all(peers.map((peer) => request(peer, "/control/drive", "POST", {})));
  const afterThree = await waitFor(async () => {
    const all = await statuses();
    return all.every((status) => status.height === "3") ? all : false;
  }, 10000, "post-restart commit at height 3");
  const roots = new Set(afterThree.map((status) => status.state_root));
  if (roots.size !== 1) throw new Error("post-restart state root disagreement");
  if (!afterThree.every((status) => status.authorization_hash === prior.authorization_hash)) {
    throw new Error("post-restart commit changed authorization hash");
  }

  const result = {
    schema_version: "rc7-restart-smoke-result-1",
    status: "PASS",
    replicas: peers.length,
    recovered_height: 2,
    recovered_state_root: prior.height_2_state_root,
    agreed_next_proposer_after_restart: [...nextProposers][0],
    post_restart_committed_height: 3,
    post_restart_state_root: [...roots][0],
    authorization_hash: prior.authorization_hash,
    scope_warning: "Localhost persistence/restart evidence; not a crash-fault durability proof."
  };
  const outputDir = path.join(root, "experiments", "runs", "rc7", "restart-smoke-01");
  fs.mkdirSync(outputDir, { recursive: true });
  fs.writeFileSync(path.join(outputDir, "RESULT.json"), JSON.stringify(result, null, 2) + "\n", "utf8");
  process.stdout.write(JSON.stringify(result) + "\n");
} finally {
  await stopAll();
}
