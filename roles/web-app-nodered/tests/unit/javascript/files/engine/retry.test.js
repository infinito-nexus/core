"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { backoff, delay, serverDelay, transient } = require("../../../../../files/javascript/engine/retry");

const limits = { baseSeconds: 10, capSeconds: 100 };
const NOW = Date.parse("2026-12-29T12:00:00Z") / 1000;

test("the pauses grow up to the limit", () => {
  const pauses = [1, 2, 3, 4, 5, 6].map((attempt) => backoff(attempt, limits, () => 1));
  assert.deepEqual(pauses, [10, 20, 40, 80, 100, 100]);
});

test("two callers do not come back at the same moment, and none at once", () => {
  assert.equal(backoff(3, limits, () => 0), 20);
  assert.equal(backoff(3, limits, () => 0.5), 30);
});

test("the server may ask in seconds, by a date or by a point in time", () => {
  assert.equal(serverDelay({ "retry-after": "120" }, NOW), 120);
  assert.equal(serverDelay({ "retry-after": "Tue, 29 Dec 2026 12:01:30 GMT" }, NOW), 90);
  assert.equal(serverDelay({ "x-ratelimit-reset": String(NOW + 45) }, NOW), 45);
  assert.equal(serverDelay({ "retry-after": "soon", "ratelimit-reset": "7" }, NOW), 7);
  assert.equal(serverDelay({ "retry-after": "Tue, 29 Dec 2026 11:00:00 GMT" }, NOW), 0);
  assert.equal(serverDelay({}, NOW), 0);
});

test("the longer of both pauses counts, also beyond the own limit", () => {
  assert.equal(delay(1, { "retry-after": "3600" }, NOW, limits, () => 1), 3600);
  assert.equal(delay(4, { "retry-after": "1" }, NOW, limits, () => 1), 80);
});

test("a refusal is final, an overload is not", () => {
  assert.deepEqual([400, 401, 403, 404, 422].map(transient), [false, false, false, false, false]);
  assert.deepEqual([null, 408, 429, 500, 503].map(transient), [true, true, true, true, true]);
});
