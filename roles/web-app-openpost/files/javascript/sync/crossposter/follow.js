"use strict";

const TRANSIENT_STATUSES = [408, 425, 429];
const NOT_FOUND = 404;

function reason({ error_message, error_http_status, delivery }) {
  const text = error_message || delivery?.terminal_reason || delivery?.recovery_action || "delivery failed";
  return error_http_status ? `${text} (HTTP ${error_http_status})` : text;
}

/** @returns {boolean} whether the network was only unavailable, so that a new publication can succeed */
function resendable({ error_http_status: status, delivery }) {
  return delivery?.recovery_action === "manual_resolution" || TRANSIENT_STATUSES.includes(status) || status >= 500;
}

/**
 * @param {{state: string, attempts: number}} row a post that is a draft in OpenPost or on its way out
 * @param {object|Error} publication as OpenPost describes it now, or the error that came instead
 * @param {number} maxAttempts
 * @returns {{event: string, attempts: number, error: string}|null} what became of the post, null while that is open
 * @throws {Error} when OpenPost did not say
 */
function verdict({ state, attempts }, publication, maxAttempts) {
  if (publication instanceof Error) {
    if (publication.status === NOT_FOUND) {
      return { event: "deleted", attempts, error: "" };
    }
    throw publication;
  }
  const renditions = publication.renditions ?? [];
  const failed = renditions.filter(({ status, error_retryable }) => status === "failed" && !error_retryable);
  if (failed.length) {
    const spent = attempts + 1;
    const again = state === "submitted" && failed.every(resendable);
    const left = spent >= maxAttempts ? "exhausted" : "resend";
    return { event: again ? left : "delivery_failed", attempts: spent, error: failed.map(reason).join("; ") };
  }
  const published = renditions.length > 0 && renditions.every(({ status }) => status === "published");
  return published ? { event: "delivered", attempts, error: "" } : null;
}

module.exports = { verdict };
