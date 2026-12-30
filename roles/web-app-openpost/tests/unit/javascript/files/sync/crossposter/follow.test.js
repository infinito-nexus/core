"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { verdict } = require("../../../../../../files/javascript/sync/crossposter/follow");
const { answered } = require("./_world");

const REJECTED = { status: "failed", error_retryable: false, error_http_status: 400, delivery: { terminal_reason: "provider_rejected" } };
const UNAVAILABLE = { status: "failed", error_retryable: false, error_http_status: 503, delivery: { recovery_action: "manual_resolution" } };
const PUBLISHED = { status: "published" };

const judged = (renditions, row = {}) => verdict({ state: "submitted", attempts: 1, ...row }, { renditions }, 3);

test("a post that is out everywhere is done, one that is on its way stays open", () => {
  assert.deepEqual(judged([PUBLISHED, PUBLISHED]), { event: "delivered", attempts: 1, error: "" });
  assert.equal(judged([PUBLISHED, { status: "scheduled" }]), null);
  assert.equal(judged([]), null);
  assert.equal(judged([{ ...UNAVAILABLE, error_retryable: true }]), null);
});

test("a rejection by the network ends the post with its reason", () => {
  assert.deepEqual(judged([REJECTED]), { event: "delivery_failed", attempts: 2, error: "provider_rejected (HTTP 400)" });
  assert.equal(judged([{ status: "failed", error_message: "rejected by X" }]).error, "rejected by X");
  assert.equal(judged([REJECTED, { status: "failed" }]).error, "provider_rejected (HTTP 400); delivery failed");
});

test("a network that was only unavailable gets the post once more, as long as tries are left", () => {
  assert.deepEqual(judged([UNAVAILABLE]), { event: "resend", attempts: 2, error: "manual_resolution (HTTP 503)" });
  assert.equal(judged([{ status: "failed", error_http_status: 429 }]).event, "resend");
  assert.equal(judged([UNAVAILABLE], { attempts: 2 }).event, "exhausted");
  assert.equal(judged([UNAVAILABLE, REJECTED]).event, "delivery_failed");
});

test("a draft an editor published is never sent a second time", () => {
  assert.equal(judged([UNAVAILABLE], { state: "drafted" }).event, "delivery_failed");
});

test("a deleted publication ends the post, any other silence of OpenPost does not", () => {
  assert.deepEqual(verdict({ state: "drafted", attempts: 1 }, answered(404), 3), { event: "deleted", attempts: 1, error: "" });
  assert.throws(() => verdict({ state: "drafted", attempts: 1 }, answered(503), 3), /answered 503/);
});
