const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));
const SPEC = path.join(PROJECT_ROOT, "roles/web-app-wazuh/files/playwright/test-app-canary.js");

const PIXELFED = {
  entity: "pixelfed",
  base_url: "https://picture.example",
  decoder: "infinito-pixelfed",
  program: "web-app-pixelfed",
  node: "",
};

const NO_FETCH = async () => undefined;

function load(names, fetch, canaryApps) {
  const titles = [];
  const skips = [];
  const playwrightTest = Object.assign((title) => titles.push(title), {
    use: () => undefined,
    skip: (condition, reason) => condition && skips.push(reason),
  });
  const expect = (actual) => ({
    toBe: (expected) => assert.equal(actual, expected),
  });
  process.env.CANARY_APPS = JSON.stringify(canaryApps);
  const internals = loadInternals(
    SPEC,
    names,
    {
      "@playwright/test": { test: playwrightTest, expect },
      "./personas": {
        apiFetchOnion: fetch,
        decodeDotenvQuotedValue: (value) => value,
        normalizeBaseUrl: (value) => value,
      },
      "./_shared": { env: { appBaseUrl: "http://wazuh.example.onion" } },
    },
    { console, setTimeout, clearTimeout },
  );
  return { ...internals, titles, skips };
}

test("a transient proxy error answers null so the poll tries again", async () => {
  const { searchAlerts } = load(
    ["searchAlerts"],
    async () => {
      throw new Error("apiRequestContext.fetch: Socks5 proxy rejected connection - Failure");
    },
    [],
  );
  assert.equal(await searchAlerts({ request: {} }, "pixelfed-pw-1"), null);
});

test("any other request error still fails the poll", async () => {
  const { searchAlerts } = load(
    ["searchAlerts"],
    async () => {
      throw new Error("apiRequestContext.fetch: Invalid URL");
    },
    [],
  );
  await assert.rejects(searchAlerts({ request: {} }, "pixelfed-pw-1"), /Invalid URL/);
});

test("the hits of a 200 answer are returned", async () => {
  const hits = [{ _source: { full_log: "pixelfed-pw-1" } }];
  const { searchAlerts } = load(
    ["searchAlerts"],
    async () => ({ status: () => 200, json: async () => ({ hits: { hits } }) }),
    [],
  );
  assert.deepEqual(await searchAlerts({ request: {} }, "pixelfed-pw-1"), hits);
});

test("only an index pattern the test created is deleted", async () => {
  const deleted = [];
  const page = { request: { delete: async (url) => deleted.push(url) && { status: () => 200 } } };
  const { removeAlertsIndexPattern } = load(["removeAlertsIndexPattern"], NO_FETCH, []);
  await removeAlertsIndexPattern(page, { id: "found", created: false });
  await removeAlertsIndexPattern(page, { id: "wazuh-alerts-*", created: true });
  assert.deepEqual(deleted, ["http://wazuh.example.onion/api/saved_objects/index-pattern/wazuh-alerts-*"]);
});

test("a failed index pattern delete warns instead of masking the test result", async () => {
  const page = {
    request: {
      delete: async () => {
        throw new Error("socket hang up");
      },
    },
  };
  const warnings = [];
  const warn = console.warn;
  console.warn = (message) => warnings.push(message);
  try {
    const { removeAlertsIndexPattern } = load(["removeAlertsIndexPattern"], NO_FETCH, []);
    await removeAlertsIndexPattern(page, { id: "wazuh-alerts-*", created: true });
  } finally {
    console.warn = warn;
  }
  assert.deepEqual(warnings, ["deleting index pattern wazuh-alerts-* failed: socket hang up"]);
});

test("every app that declares a canary gets its own dashboard test", () => {
  const webhook = { ...PIXELFED, entity: "git-webhook", program: "web-svc-git-webhook" };
  const { titles } = load([], NO_FETCH, [PIXELFED, webhook]);
  assert.deepEqual(titles.slice(1), [
    "administrator: a pixelfed request shows up as its canary alert in the dashboard",
    "administrator: a git-webhook request shows up as its canary alert in the dashboard",
  ]);
});

test("without a canary app the spec says so instead of passing silently", () => {
  const { titles } = load([], NO_FETCH, []);
  assert.deepEqual(titles, ["administrator: an app declares a Wazuh canary"]);
});

test("a missing CANARY_APPS fails the spec", () => {
  delete process.env.CANARY_APPS;
  const playwrightTest = Object.assign(() => undefined, { use: () => undefined, skip: () => undefined });
  assert.throws(
    () =>
      loadInternals(
        SPEC,
        [],
        {
          "@playwright/test": { test: playwrightTest, expect: () => undefined },
          "./personas": { decodeDotenvQuotedValue: (value) => value },
        },
        {},
      ),
    /CANARY_APPS is not set/,
  );
});
