"use strict";

const RETRY_AFTER = "retry-after";
const RESET_HEADERS = ["x-rate-limit-reset", "x-ratelimit-reset", "ratelimit-reset"];
const EPOCH_THRESHOLD = 1_000_000_000;
const TRANSIENT_STATUSES = new Set([408, 425, 429]);

/**
 * @param {number} attempt how often the call was tried, from 1
 * @param {{baseSeconds: number, capSeconds: number}} limits
 * @param {() => number} random a number from 0 up to 1
 * @returns {number} seconds between half of the growing window and all of it
 */
function backoff(attempt, { baseSeconds, capSeconds }, random) {
  const window = Math.min(capSeconds, baseSeconds * 2 ** Math.max(attempt - 1, 0));
  return (window * (1 + random())) / 2;
}

function secondsUntil(value, nowSeconds) {
  const text = String(value).trim();
  if (!text) {
    return NaN;
  }
  const number = Number(text);
  if (Number.isNaN(number)) {
    return Date.parse(text) / 1000 - nowSeconds;
  }
  return number > EPOCH_THRESHOLD ? number - nowSeconds : number;
}

/**
 * @param {Record<string, string>} headers of the answer, names in lower case
 * @param {number} nowSeconds
 * @returns {number} seconds the server asks to wait, 0 when it asks for nothing
 */
function serverDelay(headers, nowSeconds) {
  const asked = [RETRY_AFTER, ...RESET_HEADERS]
    .filter((name) => headers[name] !== undefined)
    .map((name) => secondsUntil(headers[name], nowSeconds))
    .find((seconds) => Number.isFinite(seconds));
  return Math.max(0, asked ?? 0);
}

/**
 * @returns {number} seconds to wait before the next try, never less than the server asked for
 */
function delay(attempt, headers, nowSeconds, limits, random = Math.random) {
  return Math.max(backoff(attempt, limits, random), serverDelay(headers, nowSeconds));
}

/**
 * @param {number|null} status of the answer, null when none came
 * @returns {boolean} whether the same call can succeed later
 */
const transient = (status) => status === null || TRANSIENT_STATUSES.has(status) || status >= 500;

module.exports = { backoff, delay, serverDelay, transient };
