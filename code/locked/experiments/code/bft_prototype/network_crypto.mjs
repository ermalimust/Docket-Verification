import crypto from "node:crypto";
import { canonicalize, sha256Hex } from "../common/canonical_json.mjs";

export function networkDigest(type, body) {
  return sha256Hex(
    Buffer.from(`ACCUCHAIN+|RC7|NETWORK|${type}|`, "ascii"),
    Buffer.from(canonicalize(body), "utf8")
  );
}

export function networkSigningBytes(type, digest) {
  return Buffer.concat([
    Buffer.from(`ACCUCHAIN+|RC7|NETWORK-SIGN|${type}|`, "ascii"),
    Buffer.from(digest, "hex")
  ]);
}

export function signNetworkMessage(type, body, signerId, privateKeyPem) {
  const digest = networkDigest(type, body);
  return {
    type,
    body,
    digest,
    signer_id: signerId,
    signature: crypto.sign(null, networkSigningBytes(type, digest), privateKeyPem).toString("base64")
  };
}

export function verifyNetworkMessage(message, publicKeyPem) {
  if (message?.digest !== networkDigest(message?.type, message?.body)) return false;
  const signature = Buffer.from(message.signature ?? "", "base64");
  if (signature.toString("base64") !== message.signature) return false;
  return crypto.verify(null, networkSigningBytes(message.type, message.digest), publicKeyPem, signature);
}
