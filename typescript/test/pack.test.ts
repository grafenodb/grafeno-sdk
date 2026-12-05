// Embeddings packed as base64 of little-endian 32-bit floats.

import { test } from "node:test";
import assert from "node:assert/strict";

import { packEmbedding } from "../src/index.ts";

test("embeddings pack as base64 of little-endian floats", () => {
  assert.equal(packEmbedding([1, -2.5, 0.25]), "AACAPwAAIMAAAIA+");
  assert.equal(packEmbedding(new Float32Array([1])), "AACAPw==");
  assert.equal(packEmbedding([]), "");
  const long = packEmbedding(new Float32Array(20000).fill(0.5));
  assert.equal(atob(long).length, 80000);
});
