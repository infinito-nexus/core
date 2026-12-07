const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));
const timeouts = require(path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/timeouts.js"));

const SPEC = path.join(PROJECT_ROOT, "roles/web-app-keycloak/files/playwright/test-organizations.js");
const GROUP = "keycloak organizations: workspace tasks";
const BUDGET_VARIABLE = "INFINITO_PLAYWRIGHT_GLOBAL_TIMEOUT_MS"; // nocheck: the playwright role passes this into the sidecar container, it is not a .env key
const RUN_START_VARIABLE = "INFINITO_PLAYWRIGHT_RUN_START_MS"; // nocheck: playwright.config.js sets this in the runner process, it is not a .env key
const REACHED_SETUP ="the attempt reached the group's setup";

/**
 * Loads the spec the way a fresh Playwright worker does for one attempt.
 *
 * Args:
 *   outputDir: the run's output dir every attempt shares.
 *
 * Returns:
 *   The beforeAll and afterAll hooks the workspace group registers, in order.
 */
function workspaceGroup(outputDir) {
  const hooks = { beforeAll: [], afterAll: [] };
  let group = null;
  const playwrightTest = Object.assign(() => {}, {
    describe: Object.assign(() => {}, {
      serial: (title, body) => {
        group = title;
        body();
      },
    }),
    skip: () => {},
    setTimeout: () => {},
    afterEach: () => {},
    beforeAll: (hook) => group === GROUP && hooks.beforeAll.push(hook),
    afterAll: (hook) => group === GROUP && hooks.afterAll.push(hook),
    info: () => ({ project: { outputDir } }),
  });
  const globals = {};
  loadInternals(
    SPEC,
    [],
    {
      "node:crypto": crypto,
      "node:path": path,
      "@playwright/test": { test: playwrightTest, expect: () => ({}) },
      "./timeouts": { ...timeouts, resolveTimeout: (ms) => ms },
    },
    globals,
  );
  globals.module.exports.register();
  return hooks;
}

/**
 * Runs one attempt of the group: its beforeAll hooks, then every afterAll hook.
 *
 * Args:
 *   outputDir: the run's output dir every attempt shares.
 *
 * Returns:
 *   The message the beforeAll failed with.
 */
async function attempt(outputDir) {
  const hooks = workspaceGroup(outputDir);
  const browser = {
    newContext: async () => {
      throw new Error(REACHED_SETUP);
    },
  };
  let failure = null;
  try {
    for (const hook of hooks.beforeAll) await hook({ browser });
  } catch (error) {
    failure = error.message;
  }
  for (const hook of hooks.afterAll) await hook({});
  return failure;
}

/**
 * Args:
 *   budget: the suite budget in milliseconds.
 *   body: receives a fresh output dir.
 */
async function withRun(budget, body) {
  const names = [BUDGET_VARIABLE, RUN_START_VARIABLE];
  const saved = Object.fromEntries(names.map((name) => [name, process.env[name]]));
  const outputDir = fs.mkdtempSync(path.join(os.tmpdir(), "keycloak-organizations-"));
  process.env[BUDGET_VARIABLE] = String(budget);
  process.env[RUN_START_VARIABLE] = String(Date.now());
  try {
    await body(outputDir);
  } finally {
    for (const name of names) {
      if (saved[name] === undefined) {
        delete process.env[name];
      } else {
        process.env[name] = saved[name];
      }
    }
    fs.rmSync(outputDir, { recursive: true, force: true });
  }
}

const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

test("a retry the suite budget cannot hold fails before it touches the browser, and so does the next", async () => {
  await withRun(1, async (outputDir) => {
    assert.equal(await attempt(outputDir), REACHED_SETUP);
    await pause(5);
    for (const retry of [2, 3]) {
      assert.match(await attempt(outputDir), /^the workspace tasks refuse this retry: attempt 2 /, `attempt ${retry}`);
    }
  });
});

test("a retry the suite budget can hold reaches the group's setup", async () => {
  await withRun(3_600_000, async (outputDir) => {
    assert.equal(await attempt(outputDir), REACHED_SETUP);
    assert.equal(await attempt(outputDir), REACHED_SETUP);
  });
});
