"use strict";

const { createHash } = require("node:crypto");

const NEXT = {
  pending: {
    drafted: "drafted",
    submitted: "submitted",
    left_out: "discarded",
    transient: "pending",
    permanent: "dead_lettered",
    exhausted: "dead_lettered",
  },
  drafted: { delivered: "published", delivery_failed: "failed", deleted: "discarded" },
  submitted: { delivered: "published", delivery_failed: "failed", deleted: "discarded", resend: "pending", exhausted: "dead_lettered" },
};

/**
 * @param {string} state of a post on its way to one account
 * @param {string} event
 * @returns {string} its next state
 * @throws {RangeError} when the event cannot happen in this state
 */
function transition(state, event) {
  const next = NEXT[state]?.[event];
  if (!next) {
    throw new RangeError(`${event} is not allowed in state ${state}`);
  }
  return next;
}

/**
 * OpenPost creates one publication per key, so the key of an attempt that broke off finds what that attempt created.
 * @param {string} uri of the post at its source
 * @param {string} target id of the account in OpenPost
 * @param {number} resends
 * @returns {string}
 */
function idempotencyKey(uri, target, resends) {
  const digest = createHash("sha256")
    .update(`${Array.from(uri).length}:${uri}|${target}`)
    .digest("hex");
  return `crossposter-${digest}${resends ? `-r${resends}` : ""}`;
}

/**
 * @param {{title: string, text: string, profile: string, media: object[]}} plan of a post for one network
 * @returns {string} a mark that tells whether a publication holds the post as it is now
 */
const contentMark = ({ title, text, profile, media }) =>
  createHash("sha256")
    .update(JSON.stringify([title, text, profile, media.map(({ url, description }) => [url, description])]))
    .digest("hex");

module.exports = { contentMark, idempotencyKey, transition };
