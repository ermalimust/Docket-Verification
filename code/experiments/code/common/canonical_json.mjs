import crypto from "node:crypto";
import { TextDecoder } from "node:util";

export const PROTOCOL_VERSION = "accuchain-plus-v0.7";
export const SCHEMA_VERSION = "protocol-message-v0.7";
export const SIGNED_MIN = -(1n << 127n);
export const SIGNED_MAX = (1n << 127n) - 1n;
export const SIGNED_LIMIT = 1n << 127n;
export const MAX_RAW_BYTES = 4 * 1024 * 1024;
export const MAX_DEPTH = 128;
export const MAX_DECIMAL_DIGITS = 39;
export const HEX64_RE = /^[0-9a-f]{64}$/;
export const ID_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$/;
export const STRICT_BASE64_RE =
  /^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/;

const utf8Decoder = new TextDecoder("utf-8", { fatal: true });

function fail(message, offset = undefined) {
  const suffix = offset === undefined ? "" : ` at byte/character ${offset}`;
  throw new Error(`${message}${suffix}`);
}

function assertNfc(value, label = "string") {
  if (value.normalize("NFC") !== value) {
    fail(`${label} is not Unicode NFC`);
  }
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff) {
      const next = value.charCodeAt(i + 1);
      if (!(next >= 0xdc00 && next <= 0xdfff)) {
        fail(`${label} contains an unpaired high surrogate`);
      }
      i += 1;
    } else if (code >= 0xdc00 && code <= 0xdfff) {
      fail(`${label} contains an unpaired low surrogate`);
    }
  }
}

class StrictJsonParser {
  constructor(text) {
    this.text = text;
    this.pos = 0;
  }

  parse() {
    this.ws();
    const value = this.value(0);
    this.ws();
    if (this.pos !== this.text.length) {
      fail("trailing bytes after the JSON value", this.pos);
    }
    return value;
  }

  ws() {
    while (
      this.pos < this.text.length &&
      (this.text[this.pos] === " " ||
        this.text[this.pos] === "\t" ||
        this.text[this.pos] === "\r" ||
        this.text[this.pos] === "\n")
    ) {
      this.pos += 1;
    }
  }

  value(depth) {
    if (depth > MAX_DEPTH) fail(`JSON nesting exceeds ${MAX_DEPTH}`, this.pos);
    const ch = this.text[this.pos];
    if (ch === "{") return this.object(depth + 1);
    if (ch === "[") return this.array(depth + 1);
    if (ch === '"') return this.string();
    if (this.text.startsWith("true", this.pos)) {
      this.pos += 4;
      return true;
    }
    if (this.text.startsWith("false", this.pos)) {
      this.pos += 5;
      return false;
    }
    if (this.text.startsWith("null", this.pos)) {
      this.pos += 4;
      return null;
    }
    if (ch === "-" || (ch >= "0" && ch <= "9")) {
      fail("JSON number tokens are forbidden; use canonical decimal strings", this.pos);
    }
    fail("invalid JSON value", this.pos);
  }

  object(depth) {
    const out = Object.create(null);
    const seen = new Set();
    this.pos += 1;
    this.ws();
    if (this.text[this.pos] === "}") {
      this.pos += 1;
      return out;
    }
    while (true) {
      if (this.text[this.pos] !== '"') fail("object key must be a string", this.pos);
      const key = this.string();
      if (seen.has(key)) fail(`duplicate object key ${JSON.stringify(key)}`, this.pos);
      seen.add(key);
      this.ws();
      if (this.text[this.pos] !== ":") fail("missing colon after object key", this.pos);
      this.pos += 1;
      this.ws();
      out[key] = this.value(depth);
      this.ws();
      const ch = this.text[this.pos];
      if (ch === "}") {
        this.pos += 1;
        return out;
      }
      if (ch !== ",") fail("missing comma in object", this.pos);
      this.pos += 1;
      this.ws();
    }
  }

  array(depth) {
    const out = [];
    this.pos += 1;
    this.ws();
    if (this.text[this.pos] === "]") {
      this.pos += 1;
      return out;
    }
    while (true) {
      out.push(this.value(depth));
      this.ws();
      const ch = this.text[this.pos];
      if (ch === "]") {
        this.pos += 1;
        return out;
      }
      if (ch !== ",") fail("missing comma in array", this.pos);
      this.pos += 1;
      this.ws();
    }
  }

  string() {
    if (this.text[this.pos] !== '"') fail("expected string", this.pos);
    this.pos += 1;
    let out = "";
    while (this.pos < this.text.length) {
      const ch = this.text[this.pos];
      this.pos += 1;
      if (ch === '"') {
        assertNfc(out);
        return out;
      }
      if (ch === "\\") {
        if (this.pos >= this.text.length) fail("truncated string escape", this.pos);
        const esc = this.text[this.pos];
        this.pos += 1;
        const simple = {
          '"': '"',
          "\\": "\\",
          "/": "/",
          b: "\b",
          f: "\f",
          n: "\n",
          r: "\r",
          t: "\t"
        };
        if (Object.hasOwn(simple, esc)) {
          out += simple[esc];
          continue;
        }
        if (esc !== "u") fail("invalid string escape", this.pos - 1);
        const first = this.unicodeEscape();
        if (first >= 0xd800 && first <= 0xdbff) {
          if (this.text.slice(this.pos, this.pos + 2) !== "\\u") {
            fail("high surrogate must be followed by a low-surrogate escape", this.pos);
          }
          this.pos += 2;
          const second = this.unicodeEscape();
          if (!(second >= 0xdc00 && second <= 0xdfff)) {
            fail("invalid low surrogate", this.pos - 4);
          }
          const codePoint =
            0x10000 + ((first - 0xd800) << 10) + (second - 0xdc00);
          out += String.fromCodePoint(codePoint);
        } else if (first >= 0xdc00 && first <= 0xdfff) {
          fail("unpaired low surrogate", this.pos - 4);
        } else {
          out += String.fromCharCode(first);
        }
        continue;
      }
      const code = ch.charCodeAt(0);
      if (code < 0x20) fail("unescaped control character in string", this.pos - 1);
      if (code >= 0xd800 && code <= 0xdbff) {
        const next = this.text.charCodeAt(this.pos);
        if (!(next >= 0xdc00 && next <= 0xdfff)) {
          fail("unpaired high surrogate", this.pos - 1);
        }
        out += ch + this.text[this.pos];
        this.pos += 1;
      } else if (code >= 0xdc00 && code <= 0xdfff) {
        fail("unpaired low surrogate", this.pos - 1);
      } else {
        out += ch;
      }
    }
    fail("unterminated string", this.pos);
  }

  unicodeEscape() {
    const raw = this.text.slice(this.pos, this.pos + 4);
    if (!/^[0-9A-Fa-f]{4}$/.test(raw)) fail("invalid Unicode escape", this.pos);
    this.pos += 4;
    return Number.parseInt(raw, 16);
  }
}

export function strictParseJson(raw) {
  let bytes;
  if (Buffer.isBuffer(raw) || raw instanceof Uint8Array) {
    bytes = Buffer.from(raw);
  } else if (typeof raw === "string") {
    bytes = Buffer.from(raw, "utf8");
  } else {
    fail("strictParseJson expects UTF-8 bytes or a string");
  }
  if (bytes.length > MAX_RAW_BYTES) fail(`raw JSON exceeds ${MAX_RAW_BYTES} bytes`);
  if (bytes.length >= 3 && bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf) {
    fail("UTF-8 BOM is forbidden");
  }
  let text;
  try {
    text = utf8Decoder.decode(bytes);
  } catch {
    fail("invalid UTF-8");
  }
  return new StrictJsonParser(text).parse();
}

export function utf8Compare(a, b) {
  return Buffer.compare(Buffer.from(a, "utf8"), Buffer.from(b, "utf8"));
}

export function canonicalize(value) {
  if (value === null) return "null";
  if (value === true) return "true";
  if (value === false) return "false";
  if (typeof value === "string") {
    assertNfc(value);
    return JSON.stringify(value);
  }
  if (Array.isArray(value)) {
    return `[${value.map((item) => canonicalize(item)).join(",")}]`;
  }
  if (typeof value === "object") {
    const keys = Object.keys(value);
    for (const key of keys) assertNfc(key, "object key");
    keys.sort(utf8Compare);
    return `{${keys
      .map((key) => `${JSON.stringify(key)}:${canonicalize(value[key])}`)
      .join(",")}}`;
  }
  fail(`non-protocol value type ${typeof value}`);
}

export function sha256Bytes(...parts) {
  const hash = crypto.createHash("sha256");
  for (const part of parts) {
    hash.update(Buffer.isBuffer(part) ? part : Buffer.from(part));
  }
  return hash.digest();
}

export function sha256Hex(...parts) {
  return sha256Bytes(...parts).toString("hex");
}

export function assertHex64(value, label = "hash") {
  if (typeof value !== "string" || !HEX64_RE.test(value)) {
    fail(`${label} must be lowercase 64-hex`);
  }
  return value;
}

export function parseUint(value, label = "unsigned integer") {
  if (
    typeof value !== "string" ||
    value.length > MAX_DECIMAL_DIGITS ||
    !/^(0|[1-9][0-9]*)$/.test(value)
  ) {
    fail(`${label} is not a bounded canonical unsigned decimal`);
  }
  const parsed = BigInt(value);
  if (parsed > SIGNED_MAX) fail(`${label} exceeds signed-128 maximum`);
  return parsed;
}

export function parseSint(value, label = "signed integer") {
  if (
    typeof value !== "string" ||
    value.length > MAX_DECIMAL_DIGITS + 1 ||
    !/^(0|[1-9][0-9]*|-[1-9][0-9]*)$/.test(value)
  ) {
    fail(`${label} is not a bounded canonical signed decimal`);
  }
  const parsed = BigInt(value);
  if (parsed < SIGNED_MIN || parsed > SIGNED_MAX) {
    fail(`${label} exceeds signed-128 range`);
  }
  return parsed;
}

export function unsignedMessage(message) {
  const out = Object.create(null);
  for (const [key, value] of Object.entries(message)) {
    if (key !== "certificate_digest" && key !== "proof") out[key] = value;
  }
  return out;
}

export function certificateDigest(message) {
  const type = message?.message_type;
  if (typeof type !== "string") fail("message_type is required for certificate digest");
  return sha256Hex(
    Buffer.from(`ACCUCHAIN+|v0.7|CERT|${type}|`, "ascii"),
    Buffer.from(canonicalize(unsignedMessage(message)), "utf8")
  );
}

export function configHash(body) {
  return sha256Hex(
    Buffer.from("ACCUCHAIN+|v0.7|CONFIG|", "ascii"),
    Buffer.from(canonicalize(body), "utf8")
  );
}

export function signingBytes(messageType, digestHex) {
  assertHex64(digestHex, "certificate digest");
  return Buffer.concat([
    Buffer.from(`ACCUCHAIN+|v0.7|SIGN|${messageType}|`, "ascii"),
    Buffer.from(digestHex, "hex")
  ]);
}

export function nextStateHash(previousHash, digestHex) {
  assertHex64(previousHash, "previous canonical hash");
  assertHex64(digestHex, "certificate digest");
  return sha256Hex(
    Buffer.from("ACCUCHAIN+|v0.7|STATE|", "ascii"),
    Buffer.from(previousHash, "hex"),
    Buffer.from(digestHex, "hex")
  );
}

function toBytes(value) {
  if (Buffer.isBuffer(value)) return value;
  if (value instanceof Uint8Array) return Buffer.from(value);
  if (typeof value === "string") return Buffer.from(value, "utf8");
  fail("Merkle item must be bytes or string");
}

export function merkleRoot(items) {
  if (!Array.isArray(items)) fail("Merkle items must be an array");
  if (items.length === 0) {
    return sha256Hex(Buffer.from("ACCUCHAIN+|v0.7|MERKLE-EMPTY|", "ascii"));
  }
  let level = items.map((item) =>
    sha256Bytes(
      Buffer.from("ACCUCHAIN+|v0.7|MERKLE-LEAF|", "ascii"),
      toBytes(item)
    )
  );
  while (level.length > 1) {
    if (level.length % 2 === 1) level.push(Buffer.from(level[level.length - 1]));
    const next = [];
    for (let i = 0; i < level.length; i += 2) {
      next.push(
        sha256Bytes(
          Buffer.from("ACCUCHAIN+|v0.7|MERKLE-NODE|", "ascii"),
          level[i],
          level[i + 1]
        )
      );
    }
    level = next;
  }
  return level[0].toString("hex");
}

export function merkleMembershipProof(items, index) {
  if (!Array.isArray(items) || items.length === 0) fail("membership proof requires nonempty items");
  if (!Number.isSafeInteger(index) || index < 0 || index >= items.length) {
    fail("membership proof index is outside the item array");
  }
  let level = items.map((item) =>
    sha256Bytes(
      Buffer.from("ACCUCHAIN+|v0.7|MERKLE-LEAF|", "ascii"),
      toBytes(item)
    )
  );
  let position = index;
  const siblings = [];
  while (level.length > 1) {
    const logicalCount = level.length;
    if (level.length % 2 === 1) level.push(Buffer.from(level[level.length - 1]));
    const siblingIndex = position ^ 1;
    siblings.push({
      side: siblingIndex < position ? "LEFT" : "RIGHT",
      hash: level[siblingIndex].toString("hex")
    });
    const next = [];
    for (let i = 0; i < level.length; i += 2) {
      next.push(
        sha256Bytes(
          Buffer.from("ACCUCHAIN+|v0.7|MERKLE-NODE|", "ascii"),
          level[i],
          level[i + 1]
        )
      );
    }
    position = Math.floor(position / 2);
    level = next;
    if (logicalCount === 1) break;
  }
  return { index: String(index), total: String(items.length), siblings };
}

export function verifyMerkleMembership(item, proof, expectedRoot) {
  assertHex64(expectedRoot, "expected Merkle root");
  if (proof === null || typeof proof !== "object" || Array.isArray(proof)) return false;
  let index;
  let total;
  try {
    index = parseUint(proof.index, "proof.index");
    total = parseUint(proof.total, "proof.total");
  } catch {
    return false;
  }
  if (total === 0n || index >= total || !Array.isArray(proof.siblings)) return false;
  let current = sha256Bytes(
    Buffer.from("ACCUCHAIN+|v0.7|MERKLE-LEAF|", "ascii"),
    toBytes(item)
  );
  let position = index;
  let count = total;
  let level = 0;
  while (count > 1n) {
    if (level >= proof.siblings.length) return false;
    const sibling = proof.siblings[level];
    if (
      sibling === null ||
      typeof sibling !== "object" ||
      !["LEFT", "RIGHT"].includes(sibling.side) ||
      !HEX64_RE.test(sibling.hash)
    ) {
      return false;
    }
    const expectedSide = position % 2n === 0n ? "RIGHT" : "LEFT";
    if (sibling.side !== expectedSide) return false;
    const siblingBytes = Buffer.from(sibling.hash, "hex");
    current =
      sibling.side === "LEFT"
        ? sha256Bytes(
            Buffer.from("ACCUCHAIN+|v0.7|MERKLE-NODE|", "ascii"),
            siblingBytes,
            current
          )
        : sha256Bytes(
            Buffer.from("ACCUCHAIN+|v0.7|MERKLE-NODE|", "ascii"),
            current,
            siblingBytes
          );
    position /= 2n;
    count = (count + 1n) / 2n;
    level += 1;
  }
  return level === proof.siblings.length && current.toString("hex") === expectedRoot;
}

export function verifyDigestNonMembership(queryId, proof, expectedRoot) {
  assertHex64(queryId, "non-membership query");
  assertHex64(expectedRoot, "non-membership root");
  if (proof?.empty_root === true) return expectedRoot === merkleRoot([]);
  if (proof === null || typeof proof !== "object" || Array.isArray(proof)) return false;
  const predecessor = proof.predecessor_id;
  const successor = proof.successor_id;
  if (predecessor === null && successor === null) return false;
  const query = Buffer.from(queryId, "hex");
  let predecessorIndex = null;
  let successorIndex = null;
  let total = null;
  if (predecessor !== null) {
    if (!HEX64_RE.test(predecessor) || Buffer.compare(Buffer.from(predecessor, "hex"), query) >= 0) {
      return false;
    }
    if (!verifyMerkleMembership(Buffer.from(predecessor, "hex"), proof.predecessor_proof, expectedRoot)) {
      return false;
    }
    predecessorIndex = BigInt(proof.predecessor_proof.index);
    total = BigInt(proof.predecessor_proof.total);
  } else if (proof.predecessor_proof !== null) {
    return false;
  }
  if (successor !== null) {
    if (!HEX64_RE.test(successor) || Buffer.compare(query, Buffer.from(successor, "hex")) >= 0) {
      return false;
    }
    if (!verifyMerkleMembership(Buffer.from(successor, "hex"), proof.successor_proof, expectedRoot)) {
      return false;
    }
    successorIndex = BigInt(proof.successor_proof.index);
    if (total !== null && total !== BigInt(proof.successor_proof.total)) return false;
    total = BigInt(proof.successor_proof.total);
  } else if (proof.successor_proof !== null) {
    return false;
  }
  if (predecessorIndex === null) return successorIndex === 0n;
  if (successorIndex === null) return predecessorIndex === total - 1n;
  return predecessorIndex + 1n === successorIndex;
}

export function structuredRoot(items) {
  return merkleRoot(items.map((item) => Buffer.from(canonicalize(item), "utf8")));
}

export function digestSetRoot(ids) {
  const sorted = [...ids];
  for (const id of sorted) assertHex64(id, "set work_id");
  sorted.sort((a, b) => Buffer.compare(Buffer.from(a, "hex"), Buffer.from(b, "hex")));
  if (new Set(sorted).size !== sorted.length) fail("digest set contains duplicates");
  return merkleRoot(sorted.map((id) => Buffer.from(id, "hex")));
}

export function digestListRoot(ids) {
  for (const id of ids) assertHex64(id, "digest list item");
  return merkleRoot(ids.map((id) => Buffer.from(id, "hex")));
}

export function creditRoot(credits) {
  const records = Array.isArray(credits)
    ? credits.map((entry) => ({
        identity_id: entry.identity_id,
        credit: entry.credit
      }))
    : Object.entries(credits).map(([identity_id, credit]) => ({
        identity_id,
        credit: String(credit)
      }));
  records.sort((a, b) => utf8Compare(a.identity_id, b.identity_id));
  return structuredRoot(records);
}

export function statusRoot(statuses) {
  const records = Array.isArray(statuses)
    ? statuses
    : Object.entries(statuses).map(([identity_id, status]) => ({
        identity_id,
        status
      }));
  records.sort((a, b) => utf8Compare(a.identity_id, b.identity_id));
  return structuredRoot(records);
}

export function workId(candidate) {
  const core = {
    protocol_version: candidate.protocol_version,
    epoch: candidate.epoch,
    source_attempt: candidate.source_attempt,
    identity_id: candidate.identity_id,
    submission_nonce: candidate.submission_nonce,
    entry_kind: candidate.entry_kind,
    work_amount: candidate.work_amount,
    payload_digest: candidate.payload_digest,
    binding_digest: candidate.binding_digest
  };
  return sha256Hex(
    Buffer.from("ACCUCHAIN+|v0.7|WORK-ID|", "ascii"),
    Buffer.from(canonicalize(core), "utf8")
  );
}

export function candidateDigest(candidate) {
  const core = Object.create(null);
  for (const [key, value] of Object.entries(candidate)) {
    if (key !== "candidate_digest") core[key] = value;
  }
  return sha256Hex(
    Buffer.from("ACCUCHAIN+|v0.7|CANDIDATE|", "ascii"),
    Buffer.from(canonicalize(core), "utf8")
  );
}

export function evidenceDigest(record) {
  return sha256Hex(
    Buffer.from("ACCUCHAIN+|v0.7|EVIDENCE|", "ascii"),
    Buffer.from(canonicalize(record), "utf8")
  );
}

export function identityLinkageDigest(record) {
  return sha256Hex(
    Buffer.from("ACCUCHAIN+|v0.7|IDENTITY-LINKAGE|", "ascii"),
    Buffer.from(canonicalize(record), "utf8")
  );
}

export function isStrictBase64(value, decodedLength = undefined) {
  if (typeof value !== "string" || !STRICT_BASE64_RE.test(value)) return false;
  const decoded = Buffer.from(value, "base64");
  if (decoded.toString("base64") !== value) return false;
  return decodedLength === undefined || decoded.length === decodedLength;
}

export function decodeStrictBase64(value, decodedLength = undefined, label = "base64") {
  if (!isStrictBase64(value, decodedLength)) fail(`${label} is not strict padded Base64`);
  return Buffer.from(value, "base64");
}

export function isSortedUniqueStrings(values, compare = utf8Compare) {
  if (!Array.isArray(values)) return false;
  for (let i = 1; i < values.length; i += 1) {
    if (compare(values[i - 1], values[i]) >= 0) return false;
  }
  return true;
}

export function deepCopy(value) {
  if (value === null || typeof value === "string" || typeof value === "boolean") {
    return value;
  }
  if (Array.isArray(value)) return value.map(deepCopy);
  if (typeof value === "object") {
    const out = Object.create(null);
    for (const [key, child] of Object.entries(value)) out[key] = deepCopy(child);
    return out;
  }
  fail(`cannot copy non-protocol type ${typeof value}`);
}
