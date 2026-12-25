const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));
const { decodeDotenvQuotedValue } = require(path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/personas/utils/dotenv.js"));

const SPECS = path.join(PROJECT_ROOT, "roles/web-app-semaphore/tests/e2e/playwright");
const SERVICES = path.join(PROJECT_ROOT, "roles/web-app-semaphore/meta/services.yml");
const SUITES_LIST = /^ {4}suites:\n((?:(?! {0,4}[^\s#]).*\n)+)/m;
const SUITE_ENTRY = /^ {6}- (\S+)$/;
const AT_GATE = new Error("the body stopped at its suite gate");
const WITHOUT_GATE = new Error("the body reached the platform without a suite gate");
const PLATFORM = new Proxy(
  {},
  {
    get: () => {
      throw WITHOUT_GATE;
    },
  },
);

/**
 * Args:
 *   suite: the suite name of a spec file.
 *   asked: the set of suites its gates ask for.
 *
 * Returns:
 *   `undeclared`, the asked suites `services.semaphore.workspaces.suites`
 *   lacks, and `unasked`, its `<suite>` and `<suite>-<part>` entries no gate
 *   asks for.
 */
function suiteGaps(suite, asked) {
  const [, entries] = fs.readFileSync(SERVICES, "utf8").match(SUITES_LIST);
  const ofSpec = new RegExp(`^${suite}(-\\d+)?$`);
  const names = entries.trimEnd().split("\n").map((line) => {
    const entry = line.match(SUITE_ENTRY);
    assert.ok(entry, `services.semaphore.workspaces.suites holds a line that is no plain entry: ${line}`);
    return entry[1];
  });
  const declared = names.filter((name) => ofSpec.test(name));
  return {
    undeclared: [...asked].filter((name) => !declared.includes(name)),
    unasked: declared.filter((name) => !asked.has(name)),
  };
}

/**
 * Runs every test of a spec up to the skip of its real `requireWorkspaces`.
 *
 * Args:
 *   spec: the file name of the spec.
 *   partFor: maps the part a test hands its gate to the part the gate receives.
 *
 * Returns:
 *   The set of suites the gates ask for.
 */
async function askedSuites(spec, partFor) {
  const asked = new Set();
  const bodies = [];
  let gated = false;
  const playwrightTest = Object.assign((title, body) => bodies.push(body), {
    describe: Object.assign((title, body) => body(), { configure: () => {} }),
    afterAll: () => {},
    setTimeout: () => {},
    info: () => ({ file: path.join(SPECS, spec) }),
    skip: (condition) => {
      if (gated && condition) {
        throw AT_GATE;
      }
    },
  });
  const suites = {
    includes: (suite) => {
      gated = true;
      asked.add(suite);
      return false;
    },
  };
  const playwright = { test: playwrightTest, expect: () => ({}) };
  const fixture = { Buffer };
  loadInternals(
    path.join(SPECS, "workspace-fixture.js"),
    [],
    {
      "node:path": path,
      "@playwright/test": playwright,
      "./personas": { decodeDotenvQuotedValue, decodeDotenvJsonList: () => suites },
    },
    fixture,
  );
  fixture.process = { env: { SEMAPHORE_WORKSPACES_SKIP: '""' } };
  const helpers = fixture.module.exports;
  const globals = { Buffer };
  loadInternals(
    path.join(SPECS, spec),
    [],
    {
      "@playwright/test": playwright,
      "./workspace-fixture": {
        ...helpers,
        requireWorkspaces: (...parts) => helpers.requireWorkspaces(...parts.map(partFor)),
      },
    },
    globals,
  );
  globals.module.exports.register(PLATFORM);
  for (const body of bodies) {
    gated = false;
    await body({}).catch((error) => {
      if (error !== AT_GATE && error !== WITHOUT_GATE) {
        throw error;
      }
    });
  }
  return asked;
}

module.exports = { askedSuites, suiteGaps };
