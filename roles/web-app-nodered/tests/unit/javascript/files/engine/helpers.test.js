"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const helpers = require("../../../../../files/javascript/engine/helpers");

test("a rule can wait", async () => {
  const before = process.hrtime.bigint();
  await helpers.sleep(0.03);
  assert.ok(process.hrtime.bigint() - before >= 25_000_000n);
});

test("a rule can count its own pauses, and the server has the last word", () => {
  const limits = { baseSeconds: 10, capSeconds: 40 };
  const pause = helpers.delay(9, {}, 0, limits);
  assert.ok(pause >= 20 && pause <= 40);
  assert.equal(helpers.delay(1, { "retry-after": "500" }, 0, limits), 500);
});
