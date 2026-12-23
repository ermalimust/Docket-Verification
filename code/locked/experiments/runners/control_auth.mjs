import crypto from "node:crypto";
import fs from "node:fs";
import process from "node:process";

export const CONTROL_TOKEN_ENV = "ACCUCHAIN_CONTROL_TOKEN";
const MIN_CONTROL_TOKEN_BYTES = 32;

export function validateControlToken(token) {
  if (typeof token !== "string" || Buffer.byteLength(token, "utf8") < MIN_CONTROL_TOKEN_BYTES) {
    throw new Error(`${CONTROL_TOKEN_ENV} must contain at least ${MIN_CONTROL_TOKEN_BYTES} bytes`);
  }
  return token;
}

export function createControlToken() {
  return crypto.randomBytes(MIN_CONTROL_TOKEN_BYTES).toString("base64url");
}

export function controlRequestHeaders(token, includeJson = false) {
  const headers = { authorization: `Bearer ${validateControlToken(token)}` };
  if (includeJson) headers["content-type"] = "application/json";
  return headers;
}

export function replicaEnvironment(token, base = process.env) {
  return { ...base, [CONTROL_TOKEN_ENV]: validateControlToken(token) };
}

export function resolveControlToken(tokenFile = "") {
  const fromEnvironment = process.env[CONTROL_TOKEN_ENV];
  if (fromEnvironment) return validateControlToken(fromEnvironment);
  if (!tokenFile) {
    throw new Error(`set ${CONTROL_TOKEN_ENV} or pass --control-token-file`);
  }
  return validateControlToken(fs.readFileSync(tokenFile, "utf8").trim());
}
