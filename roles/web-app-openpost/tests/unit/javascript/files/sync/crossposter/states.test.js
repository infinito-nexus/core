"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { idempotencyKey, transition } = require("../../../../../../files/javascript/sync/crossposter/states");

const URI = "https://microblog.example/users/press/statuses/1";
const KEYS_OF_THE_SIDECAR = {
  [URI]: "crossposter-28062b29543324b16f393c3269e9d552882b5399464a03eb146c1d17c07e882e",
  "https://m.example/\u{1F600}": "crossposter-9c04a29160dbe112d3941ccf33e0202adf0e875646c735ced4b972136ff2ba02",
};

test("a post and its account give the key the sidecar before Node-RED gave them", () => {
  Object.entries(KEYS_OF_THE_SIDECAR).forEach(([uri, key]) => assert.equal(idempotencyKey(uri, "account-1", 0), key));
});

test("another post or another account gives another key, however the two are cut", () => {
  const keys = [
    [URI, "account-1"],
    [URI, "account-2"],
    [`${URI}0`, "account-1"],
    ["ab", "c"],
    ["a", "bc"],
  ].map(([uri, target]) => idempotencyKey(uri, target, 0));
  assert.equal(new Set(keys).size, keys.length);
  keys.forEach((key) => assert.match(key, /^crossposter-[0-9a-f]{64}$/));
});

test("every new try after a failure at the network gets a key of its own for the same pair", () => {
  const first = idempotencyKey(URI, "account-1", 0);
  assert.equal(idempotencyKey(URI, "account-1", 1), `${first}-r1`);
  assert.notEqual(idempotencyKey(URI, "account-1", 1), idempotencyKey(URI, "account-1", 2));
});

test("a post moves only along the allowed ways", () => {
  const ways = {
    pending: { drafted: "drafted", submitted: "submitted", transient: "pending", permanent: "dead_lettered", exhausted: "dead_lettered" },
    drafted: { delivered: "published", delivery_failed: "failed", deleted: "discarded" },
    submitted: { delivered: "published", delivery_failed: "failed", deleted: "discarded", resend: "pending", exhausted: "dead_lettered" },
    published: {},
    failed: {},
    discarded: {},
    dead_lettered: {},
  };
  const events = ["drafted", "submitted", "transient", "permanent", "exhausted", "delivered", "delivery_failed", "deleted", "resend", "teleported"];
  for (const [state, allowed] of Object.entries(ways)) {
    for (const event of events) {
      if (allowed[event]) {
        assert.equal(transition(state, event), allowed[event], `${state} ${event}`);
      } else {
        assert.throws(() => transition(state, event), /is not allowed in state/, `${state} ${event}`);
      }
    }
  }
});
