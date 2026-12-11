const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

function loadSearchAlerts(fetch) {
  const playwrightTest = Object.assign(() => undefined, { use: () => undefined, skip: () => undefined });
  const expect = (actual) => ({
    toBe: (expected) => assert.equal(actual, expected),
  });
  return loadInternals(
    path.join(PROJECT_ROOT, "roles/web-app-wazuh/files/playwright/test-pixelfed-event.js"),
    ["searchAlerts"],
    {
      "@playwright/test": { test: playwrightTest, expect },
      "./personas": {
        apiFetchOnion: fetch,
        decodeDotenvQuotedValue: (value) => value,
        normalizeBaseUrl: (value) => value,
        requireDotenvValue: (value) => value,
      },
      "./_shared": { env: { appBaseUrl: "http://wazuh.example.onion" } },
    },
    {},
  ).searchAlerts;
}

test("a transient proxy error answers null so the poll tries again", async () => {
  const searchAlerts = loadSearchAlerts(async () => {
    throw new Error("apiRequestContext.fetch: Socks5 proxy rejected connection - Failure");
  });
  assert.equal(await searchAlerts({ request: {} }, "pixelfed-pw-1"), null);
});

test("any other request error still fails the poll", async () => {
  const searchAlerts = loadSearchAlerts(async () => {
    throw new Error("apiRequestContext.fetch: Invalid URL");
  });
  await assert.rejects(searchAlerts({ request: {} }, "pixelfed-pw-1"), /Invalid URL/);
});

test("the hits of a 200 answer are returned", async () => {
  const hits = [{ _source: { full_log: "pixelfed-pw-1" } }];
  const searchAlerts = loadSearchAlerts(async () => ({
    status: () => 200,
    json: async () => ({ hits: { hits } }),
  }));
  assert.deepEqual(await searchAlerts({ request: {} }, "pixelfed-pw-1"), hits);
});
