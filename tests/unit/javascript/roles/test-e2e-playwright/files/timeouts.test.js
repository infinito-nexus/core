const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../..");
const { admitAttempt, finishAttempt } = require(path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/timeouts.js"));

const BUDGET_VARIABLE = "INFINITO_PLAYWRIGHT_GLOBAL_TIMEOUT_MS"; // nocheck: the playwright role passes this into the sidecar container, it is not a .env key
const RUN_START_VARIABLE = "INFINITO_PLAYWRIGHT_RUN_START_MS"; // nocheck: playwright.config.js sets this in the runner process, it is not a .env key
const MINUTE = 60_000;
const BUDGET = 59 * MINUTE;
const RUN_START = Date.parse("2026-12-06T19:55:00Z");

/**
 * Args:
 *   variables: the budget and run start the worker sees; null leaves one unset.
 *   body: receives a ledger path inside a fresh output dir.
 */
function withLedger(variables, body) {
  const names = [BUDGET_VARIABLE, RUN_START_VARIABLE];
  const saved = Object.fromEntries(names.map((name) => [name, process.env[name]]));
  const outputDir = fs.mkdtempSync(path.join(os.tmpdir(), "attempt-ledger-"));
  const assign = (values) => {
    for (const name of names) {
      if (values[name] === null || values[name] === undefined) {
        delete process.env[name];
      } else {
        process.env[name] = String(values[name]);
      }
    }
  };
  assign(variables);
  try {
    body(path.join(outputDir, "nested", "group.attempts.json"));
  } finally {
    assign(saved);
    fs.rmSync(outputDir, { recursive: true, force: true });
  }
}

const budgeted = (budget) => ({ [BUDGET_VARIABLE]: budget, [RUN_START_VARIABLE]: RUN_START });

test("the first attempt is admitted even when it starts past the budget", () => {
  withLedger(budgeted(1), (ledger) => {
    assert.deepEqual(admitAttempt(ledger, RUN_START + 5 * MINUTE), { attempt: 0 });
  });
});

test("a retry is admitted while the run's elapsed time plus the previous attempt fit the budget", () => {
  withLedger(budgeted(BUDGET), (ledger) => {
    finishAttempt(ledger, admitAttempt(ledger, RUN_START).attempt, RUN_START + 27 * MINUTE);
    assert.deepEqual(admitAttempt(ledger, RUN_START + 28 * MINUTE), { attempt: 1 });
  });
});

test("the specs before the group count: a retry that fits from the group's start but not from the run's is refused", () => {
  withLedger(budgeted(BUDGET), (ledger) => {
    finishAttempt(ledger, admitAttempt(ledger, RUN_START + 5 * MINUTE).attempt, RUN_START + 32 * MINUTE);
    const refusal = admitAttempt(ledger, RUN_START + 33 * MINUTE);
    assert.equal("attempt" in refusal, false);
    assert.match(refusal.refused, /attempt 2 .* 1980 s into the run, .* took 1620 s: .* 3540 s suite budget/);
  });
});

test("a refused attempt enters no cost of its own, so the next retry stays refused", () => {
  withLedger(budgeted(BUDGET), (ledger) => {
    finishAttempt(ledger, admitAttempt(ledger, RUN_START).attempt, RUN_START + 40 * MINUTE);
    assert.equal("refused" in admitAttempt(ledger, RUN_START + 41 * MINUTE), true);
    assert.equal("refused" in admitAttempt(ledger, RUN_START + 41 * MINUTE + 1_000), true);
  });
});

test("a previous attempt that recorded no end counts until now", () => {
  withLedger(budgeted(BUDGET), (ledger) => {
    admitAttempt(ledger, RUN_START);
    assert.equal("refused" in admitAttempt(ledger, RUN_START + 30 * MINUTE), true);
  });
});

test("without a suite budget no retry is refused", () => {
  withLedger(budgeted(null), (ledger) => {
    finishAttempt(ledger, admitAttempt(ledger, RUN_START).attempt, RUN_START + 500 * MINUTE);
    assert.deepEqual(admitAttempt(ledger, RUN_START + 600 * MINUTE), { attempt: 1 });
  });
});

test("a worker without the run start the runner stamps fails loudly instead of guessing one", () => {
  withLedger({ [BUDGET_VARIABLE]: BUDGET, [RUN_START_VARIABLE]: null }, (ledger) => {
    assert.throws(() => admitAttempt(ledger, RUN_START), /INFINITO_PLAYWRIGHT_RUN_START_MS is missing/);
  });
});
