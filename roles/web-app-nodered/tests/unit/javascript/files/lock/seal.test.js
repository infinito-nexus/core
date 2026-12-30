"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { seal, unseal } = require("../../../../../files/javascript/lock/seal");

const VALUE = { "a-b-run": { config: '{"password":"hidden ä"}' } };

test("what is sealed can be read with the same secret only, and shows nothing", () => {
  const sealed = seal("key", VALUE);
  assert.deepEqual(unseal("key", sealed), VALUE);
  assert.doesNotMatch(Buffer.from(sealed, "base64").toString("latin1"), /hidden|config/);
  assert.throws(() => unseal("other", sealed));
});

test("two seals of one value differ, so nobody sees that it stayed the same", () => {
  assert.notEqual(seal("key", VALUE), seal("key", VALUE));
});

test("a sealed text somebody changed is refused", () => {
  const bytes = Buffer.from(seal("key", VALUE), "base64");
  bytes[bytes.length - 1] ^= 1;
  assert.throws(() => unseal("key", bytes.toString("base64")));
  assert.throws(() => unseal("key", ""));
});
