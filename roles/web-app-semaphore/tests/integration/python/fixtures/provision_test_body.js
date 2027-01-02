const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const path = require("node:path");
const { loadInternals } = require(process.env.INTERNALS);

const { COMMIT, FQDN, HOST, HOST_KEY, SPECS, TITLE, WORKSPACE_ID } = process.env;
const RUN_LINES = JSON.parse(process.env.RUN_LINES);
const SURVEY = JSON.parse(process.env.SURVEY);
const STARTED = new Error("the body started its deploy task");
const files = {};
const secrets = {};
const bodies = {};
let survey = null;

const { ANSI, TASK_FINISHED } = loadInternals(path.join(process.env.PERSONA_UTILS, "workspace.js"), ["ANSI", "TASK_FINISHED"], {}, {});
const shared = {
  api: async (page, method, url) => (url.endsWith("/output") ? RUN_LINES.map((output) => ({ output })) : { status: "running" }),
  withStops: async (body) => body(),
};

/**
 * Args:
 *   actual: the value under test.
 *   message: the text of the assertion error.
 *
 * Returns:
 *   The matchers the bodies under test call.
 */
function expect(actual, message) {
  return {
    toBe: (wanted) => assert.equal(actual, wanted, message),
    toBeTruthy: () => assert.ok(actual, message),
    toEqual: (wanted) => assert.deepEqual(actual, wanted, message),
  };
}
expect.poll = (read, { message }) => ({
  not: { toBe: async (unwanted) => assert.notEqual(await read(), unwanted, message) },
});

async function commitWorkspaceFile(fixture, file, text) {
  files[file] = text;
  return COMMIT;
}

const test = Object.assign((title, body) => {
  bodies[title] = body;
}, { setTimeout: () => {} });
const modules = {
  "node:crypto": crypto,
  "@playwright/test": { expect, test },
  "./personas": { requireDotenvValue: (value) => value },
  "./personas/utils/workspace": {
    ANSI,
    TASK_FINISHED,
    sshEd25519PublicLine: () => HOST_KEY,
  },
};

const fixtureContext = { Buffer };
loadInternals(path.join(SPECS, "workspace-fixture.js"), [], modules, fixtureContext);
Object.assign(fixtureContext, {
  commitWorkspaceFile,
  storeVaultToken: async () => "store-token",
  vaultWrite: async (context, token, mount, secret, data) => {
    secrets[`${mount}/${secret}`] = data;
  },
});

const specContext = { Buffer };
loadInternals(
  path.join(SPECS, "test-provision.js"),
  [],
  {
    ...modules,
    "./workspace-fixture": {
      ...fixtureContext.module.exports,
      commitWorkspaceFile,
      requireWorkspaces: () => {},
      startTask: async (shared, page, projectId, templateId, answers) => {
        survey = answers;
        if (SURVEY === null) {
          throw STARTED;
        }
        return 1;
      },
      withWorkspace: (shared, browser, label, targets, body) =>
        body({ workspace: WORKSPACE_ID, staged: [], result: { templates: { deploy: { project_id: 1, template_id: 2 } } } }, () => {}),
    },
  },
  specContext,
);
const outputs = { fqdn: FQDN, host: [HOST] };
Object.assign(specContext, {
  anyProvider: () => "incus",
  expectEncryptedState: () => {},
  placement: async () => ({ provider: "incus" }),
  privateTargetAddress: () => HOST,
  provision: async () => outputs,
  runPlatform: async (shared, fixture, kind, answers, runMs, what) => ({ task: { id: 1, status: "error" }, lines: RUN_LINES, what }),
  stateBucket: async () => ({ get: async () => "sealed", put: async () => {} }),
});
if (SURVEY !== null) {
  specContext.orderLine = () => ({
    salesOrder: SURVEY.SALES_ORDER,
    line: SURVEY.LINE,
    label: SURVEY.DNS_LABEL,
    name: `${SURVEY.SALES_ORDER}-${SURVEY.LINE}`,
  });
}
specContext.module.exports.register(shared);

bodies[TITLE]({})
  .then(
    () => "passed",
    (error) => (error === STARTED ? "started" : error.message),
  )
  .then((outcome) => process.stdout.write(`${JSON.stringify({ files, outcome, secrets, survey })}\n`));
