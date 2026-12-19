/**
 * Shared timeout helper for every Playwright spec (staged next to the spec as
 * `./timeouts`; persona flows reach it via `../timeouts`). Scales a base
 * timeout by the global `TIMEOUT_FACTOR` and, when the target is a `.onion`
 * (Tor) service, by an extra multiplier — Tor circuits add per-request latency.
 */

const fs = require("node:fs");
const path = require("node:path");
const { isTorHost, isTorUrl } = require("./personas/utils/network");

function _unquoted(raw) {
  const unquoted =
    raw.length >= 2 && raw.startsWith('"') && raw.endsWith('"') ? raw.slice(1, -1) : raw;
  return unquoted.trim();
}

function _targetHost() {
  try {
    return new URL(_unquoted(process.env.APP_BASE_URL || "")).hostname;
  } catch {
    return _unquoted(process.env.CANONICAL_DOMAIN || "");
  }
}

function isOnionTarget() {
  return isTorHost(_targetHost());
}

function isSplitRealmOidc() {
  return !isOnionTarget() && isTorUrl(_unquoted(process.env.OIDC_ISSUER_URL || ""));
}

function timeoutFactor() {
  const f = Number(process.env.PLAYWRIGHT_TIMEOUT_FACTOR);
  return Number.isFinite(f) && f > 0 ? f : 1;
}

function onionTimeoutMultiplier() {
  const m = Number(process.env.PLAYWRIGHT_ONION_TIMEOUT_MULTIPLIER);
  return Number.isFinite(m) && m > 0 ? m : 5;
}

/**
 * Milliseconds held back from the suite budget so a waiter that exhausts its
 * timeout reports which predicate it was waiting on. Without it the global
 * timeout fires first and Playwright counts the in-flight test, and every
 * test behind it, as "did not run" — naming nothing.
 *
 * The cap below is measured from the waiter's own start while the global
 * timeout runs from the suite's, so this reserve must also absorb every test
 * that ran before the waiter plus the post-failure trace and report write. At
 * 60_000 a 86 s prefix already pushed the cap past the global timeout and the
 * failure went unnamed.
 */
const SUITE_RESERVE_MS = 180_000;

function suiteBudgetMs() {
  const budget = Number(process.env.INFINITO_PLAYWRIGHT_GLOBAL_TIMEOUT_MS);
  return Number.isFinite(budget) && budget > 0 ? budget : 0;
}

/**
 * Effective timeout (ms) for the current run: `base * TIMEOUT_FACTOR`, times the
 * onion multiplier when the target is a `.onion` service, capped so no single
 * waiter can outlive the suite that contains it.
 */
function resolveTimeout(baseMs) {
  const onionMult = isOnionTarget() ? onionTimeoutMultiplier() : 1;
  const scaled = Math.round(baseMs * timeoutFactor() * onionMult);
  const budget = suiteBudgetMs();
  if (budget <= SUITE_RESERVE_MS) return scaled;
  return Math.min(scaled, budget - SUITE_RESERVE_MS);
}

function runStartMs() {
  const start = Number(process.env.INFINITO_PLAYWRIGHT_RUN_START_MS);
  if (!Number.isFinite(start) || start <= 0) {
    throw new Error(
      "INFINITO_PLAYWRIGHT_RUN_START_MS is missing from the environment. playwright.config.js sets it in " +
        "the runner process and every worker inherits it, so this worker was started outside that runner."
    );
  }
  return start;
}

function readLedger(ledger) {
  return fs.existsSync(ledger) ? JSON.parse(fs.readFileSync(ledger, "utf8")) : [];
}

function writeLedger(ledger, attempts) {
  fs.mkdirSync(path.dirname(ledger), { recursive: true });
  fs.writeFileSync(ledger, JSON.stringify(attempts));
}

/**
 * Admits one attempt of a retried group only while it can still finish inside
 * the suite budget, and enters an admitted attempt in the ledger. Playwright
 * starts a retry however little of the budget is left, and the global timeout
 * then cuts it off before its afterAll cleanup runs.
 *
 * The first attempt is always admitted. A later one is refused when the time
 * since the run started, the specs before the group included, plus what the
 * previous admitted attempt took through its teardown exceeds the budget; a
 * previous attempt that recorded no end counts until now.
 *
 * Args:
 *   ledger: JSON file under the run's output dir that every attempt shares.
 *   now: the attempt's start in epoch milliseconds.
 *
 * Returns:
 *   `{ attempt }`, the index finishAttempt takes, or `{ refused }`, the reason.
 */
function admitAttempt(ledger, now) {
  const runStart = runStartMs();
  const attempts = readLedger(ledger);
  const budget = suiteBudgetMs();
  if (attempts.length > 0 && budget > 0) {
    const previous = attempts.at(-1);
    const elapsed = now - runStart;
    const cost = (previous.end ?? now) - previous.start;
    if (elapsed + cost > budget) {
      return {
        refused:
          `attempt ${attempts.length + 1} would start ${Math.round(elapsed / 1000)} s into the run, and ` +
          `the previous one took ${Math.round(cost / 1000)} s: together past the ${Math.round(budget / 1000)} s ` +
          "suite budget, so the global timeout would stop it before its afterAll cleanup",
      };
    }
  }
  attempts.push({ start: now });
  writeLedger(ledger, attempts);
  return { attempt: attempts.length - 1 };
}

/**
 * Records the end of an admitted attempt, so the next one is measured by it.
 *
 * Args:
 *   ledger: the file admitAttempt entered the attempt in.
 *   attempt: the index admitAttempt returned.
 *   now: the attempt's end in epoch milliseconds.
 */
function finishAttempt(ledger, attempt, now) {
  const attempts = readLedger(ledger);
  attempts[attempt].end = now;
  writeLedger(ledger, attempts);
}

module.exports = {
  SUITE_RESERVE_MS,
  admitAttempt,
  finishAttempt,
  isOnionTarget,
  isSplitRealmOidc,
  timeoutFactor,
  onionTimeoutMultiplier,
  suiteBudgetMs,
  resolveTimeout,
};
