const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const SPECS = path.resolve(__dirname, "../../../../e2e/playwright");
const { accountsOf } = require(path.join(SPECS, "_apps.js"));
const CONNECTED = { slug: "n8n", name: "n8n", status: "connected", accountName: "n8n:5678" };

class Skipped extends Error {}

/**
 * Args:
 *   n8nConnected: value of NOD_N8N_CONNECTED as the deploy rendered it.
 *   apps: the apps Nod lists for its owner.
 *
 * Returns:
 *   How often the test signed in; throws Skipped when it skips itself.
 */
async function runWith(n8nConnected, apps) {
  let signIns = 0;
  let body;
  const playwrightTest = Object.assign((title, run) => (body = run), {
    setTimeout: () => {},
    skip: (condition, reason) => {
      if (condition) throw new Skipped(reason);
    },
  });
  const expect = (value, message) => ({
    toBe: (wanted) => assert.equal(value, wanted, message),
    toContain: (wanted) => assert.ok(value.includes(wanted), message),
    toEqual: (wanted) => assert.deepEqual([...value], [...wanted], message),
  });
  const globals = {};
  loadInternals(
    path.join(SPECS, "test-n8n.js"),
    [],
    {
      "@playwright/test": { test: playwrightTest, expect },
      "./timeouts": { resolveTimeout: (ms) => ms },
      "./service-gating": { skipUnlessServiceEnabled: () => {} },
      "./_apps": { accountsOf },
    },
    globals,
  );
  globals.module.exports.register({
    env: { n8nConnected },
    owner: () => ({}),
    signIn: async () => (signIns += 1),
    fetchApi: async () => ({ status: () => 200, json: async () => apps }),
  });
  await body({ page: {} });
  return signIns;
}

test("n8n is looked for in Nod when the deploy connected it", async () => {
  assert.equal(await runWith("true", [CONNECTED]), 1);
  await assert.rejects(runWith("true", []), /exactly one n8n connection/);
});

test("an owner the deploy connects no n8n for is not asked for one", async () => {
  await assert.rejects(runWith("false", []), Skipped);
});

test("a deploy that does not say whether it connected n8n turns the test red", async () => {
  await assert.rejects(runWith("", []), /NOD_N8N_CONNECTED must be set/);
});
