const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));
const timeouts = require(path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/timeouts.js"));
const { decodeDotenvJsonList } = require(path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/personas/utils/dotenv.js"));
const { suiteGaps } = require(path.join(PROJECT_ROOT, "roles/web-app-semaphore/tests/unit/javascript/files/playwright/suite-gates.js"));

const SPEC = path.join(PROJECT_ROOT, "roles/web-app-keycloak/tests/e2e/playwright/test-organizations.js");
const GROUPS = [
  "keycloak organizations: workspace tasks",
  "keycloak organizations: workspace members",
  "keycloak organizations: workspace invitations",
];
const BUDGET_VARIABLE = "INFINITO_PLAYWRIGHT_GLOBAL_TIMEOUT_MS";
const RUN_START_VARIABLE = "INFINITO_PLAYWRIGHT_RUN_START_MS";
const ENABLED_VARIABLE = "SEMAPHORE_WORKSPACES_ENABLED";
const SUITES_VARIABLE = "SEMAPHORE_WORKSPACES_SUITES_JSON";
const PARTNER_SUITE = "partners-keycloak";
const REACHED_SETUP ="the attempt reached the group's setup";

/**
 * Args:
 *   playwrightTest: the stand-in for Playwright's `test`.
 *   decodeSuites: the stand-in for `decodeDotenvJsonList`.
 *
 * Returns:
 *   The global object of the loaded spec.
 */
function loadSpec(playwrightTest, decodeSuites) {
  const globals = {};
  loadInternals(
    SPEC,
    [],
    {
      "node:crypto": crypto,
      "node:path": path,
      "@playwright/test": { test: playwrightTest, expect: () => ({}) },
      "./timeouts": { ...timeouts, resolveTimeout: (ms) => ms },
      "./personas": new Proxy({ decodeDotenvJsonList: decodeSuites }, { get: (own, name) => own[name] ?? (() => undefined) }),
    },
    globals,
  );
  return globals;
}

/**
 * Loads the spec the way a fresh Playwright worker does for one attempt.
 *
 * Args:
 *   title: the group to load.
 *   outputDir: the run's output dir every attempt shares.
 *
 * Returns:
 *   The beforeAll and afterAll hooks the group registers, in order, and the
 *   reasons of the skips that apply to it.
 */
function workspaceGroup(title, outputDir) {
  const hooks = { beforeAll: [], afterAll: [], skips: [] };
  let group = null;
  const playwrightTest = Object.assign(() => {}, {
    describe: Object.assign(() => {}, {
      serial: (name, body) => {
        group = name;
        body();
      },
    }),
    skip: (condition, reason) => group === title && condition && hooks.skips.push(reason),
    setTimeout: () => {},
    afterEach: () => {},
    beforeAll: (hook) => group === title && hooks.beforeAll.push(hook),
    afterAll: (hook) => group === title && hooks.afterAll.push(hook),
    info: () => ({ project: { outputDir } }),
  });
  loadSpec(playwrightTest, decodeDotenvJsonList).module.exports.register();
  return hooks;
}

/**
 * Registers every group and records the suites the group gates look up.
 *
 * Args:
 *   partFor: maps the part a group names to the part its gate receives.
 *
 * Returns:
 *   The set of suites the gates ask for.
 */
async function askedSuites(partFor) {
  const asked = new Set();
  const hook = () => {};
  const playwrightTest = Object.assign(() => {}, {
    describe: { serial: (name, body) => body() },
    skip: hook,
    beforeAll: hook,
    afterEach: hook,
    afterAll: hook,
  });
  await withEnvironment({ [ENABLED_VARIABLE]: "true" }, () => {
    const spec = loadSpec(playwrightTest, () => ({ includes: (suite) => asked.add(suite) }));
    const { workspaceGroup: register } = spec;
    spec.workspaceGroup = (title, part, ...rest) => register(title, partFor(part), ...rest);
    spec.module.exports.register();
  });
  return asked;
}

/**
 * Runs one attempt of the group: its beforeAll hooks, then every afterAll hook.
 *
 * Args:
 *   title: the group to run.
 *   outputDir: the run's output dir every attempt shares.
 *
 * Returns:
 *   The message the beforeAll failed with.
 */
async function attempt(title, outputDir) {
  const hooks = workspaceGroup(title, outputDir);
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
 *   variables: the environment variables the body runs with.
 *   body: receives a fresh output dir.
 */
async function withEnvironment(variables, body) {
  const names = Object.keys(variables);
  const saved = Object.fromEntries(names.map((name) => [name, process.env[name]]));
  const outputDir = fs.mkdtempSync(path.join(os.tmpdir(), "keycloak-organizations-"));
  Object.assign(process.env, variables);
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

/**
 * Args:
 *   budget: the suite budget in milliseconds.
 *   body: receives a fresh output dir.
 */
function withRun(budget, body) {
  return withEnvironment({ [BUDGET_VARIABLE]: String(budget), [RUN_START_VARIABLE]: String(Date.now()) }, body);
}

const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

test("a retry the suite budget cannot hold fails before it touches the browser, and so does the next", async () => {
  for (const title of GROUPS) {
    await withRun(1, async (outputDir) => {
      assert.equal(await attempt(title, outputDir), REACHED_SETUP, title);
      await pause(5);
      for (const retry of [2, 3]) {
        assert.match(
          await attempt(title, outputDir),
          /^the time budget refuses this retry: attempt 2 /,
          `${title}, attempt ${retry}`,
        );
      }
    });
  }
});

test("a retry the suite budget can hold reaches the group's setup", async () => {
  for (const title of GROUPS) {
    await withRun(3_600_000, async (outputDir) => {
      assert.equal(await attempt(title, outputDir), REACHED_SETUP, title);
      assert.equal(await attempt(title, outputDir), REACHED_SETUP, title);
    });
  }
});

test("a refused retry of one group leaves the first attempt of the others alone", async () => {
  await withRun(1, async (outputDir) => {
    const [first, ...others] = GROUPS;
    await attempt(first, outputDir);
    await pause(5);
    assert.match(await attempt(first, outputDir), /refuses this retry/);
    for (const title of others) {
      assert.equal(await attempt(title, outputDir), REACHED_SETUP, title);
    }
  });
});

test("each group runs for its own suite only", async () => {
  const suites = ["partners-keycloak", "partners-keycloak-1", "partners-keycloak-2"];
  for (const [index, suite] of suites.entries()) {
    const variables = { [ENABLED_VARIABLE]: "true", [SUITES_VARIABLE]: JSON.stringify([suite, "partners-gitea"]) };
    await withEnvironment(variables, (outputDir) => {
      const running = GROUPS.filter(
        (title) => !workspaceGroup(title, outputDir).skips.some((reason) => reason.startsWith(SUITES_VARIABLE)),
      );
      assert.deepEqual(running, [GROUPS[index]], suite);
    });
  }
});

test("every suite a group asks for is declared and the reverse", async () => {
  const asked = await askedSuites((part) => part);
  assert.deepEqual(suiteGaps(PARTNER_SUITE, asked), { undeclared: [], unasked: [] });
});

test("negative control: a group that asks for an undeclared part is reported", async () => {
  const asked = await askedSuites((part) => (part === "1" ? "99" : part));
  assert.deepEqual(suiteGaps(PARTNER_SUITE, asked), { undeclared: [`${PARTNER_SUITE}-99`], unasked: [`${PARTNER_SUITE}-1`] });
});
