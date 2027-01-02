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

const walk = (...events) => events.reduce(transition, "pending");
const refuses = (state, event) => assert.throws(() => transition(state, event), /is not allowed in state/, `${state} ${event}`);

test("a finished post never moves again", () => {
  const finished = [walk("submitted", "delivered"), walk("submitted", "delivery_failed"), walk("left_out"), walk("permanent")];
  assert.equal(new Set(finished).size, finished.length);
  for (const state of finished) {
    ["drafted", "submitted", "left_out", "transient", "permanent", "exhausted", "delivered", "delivery_failed", "deleted", "resend"].forEach((event) => refuses(state, event));
  }
});

test("a post that waits as a draft is never sent a second time", () => {
  ["submitted", "resend", "transient"].forEach((event) => refuses(walk("drafted"), event));
  assert.equal(walk("drafted", "delivered"), walk("submitted", "delivered"));
  assert.equal(walk("drafted", "delivery_failed"), walk("submitted", "delivery_failed"));
});

test("a post that broke off on its way is tried again until its tries are used up", () => {
  assert.equal(walk("transient"), "pending");
  assert.equal(walk("submitted", "resend"), "pending");
  assert.equal(walk("submitted", "resend", "exhausted"), walk("permanent"));
  assert.equal(walk("submitted", "exhausted"), walk("permanent"));
});

test("a post nobody wants any more ends the same way at every step", () => {
  assert.equal(walk("drafted", "deleted"), walk("left_out"));
  assert.equal(walk("submitted", "deleted"), walk("left_out"));
});

test("a post that was not sent cannot be delivered, and an unknown event moves nothing", () => {
  ["delivered", "delivery_failed", "deleted", "resend", "teleported"].forEach((event) => refuses("pending", event));
});
