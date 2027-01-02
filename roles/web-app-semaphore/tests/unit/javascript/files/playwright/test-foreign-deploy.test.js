const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const SPEC = path.join(PROJECT_ROOT, "roles/web-app-semaphore/tests/e2e/playwright/test-foreign-deploy.js");
const TOR_PROXY = { server: "socks5://127.0.0.1:9050" };
const TARGET_ADDRESS = "172.30.0.20";
const TARGET_URL = new URL("https://html.example.onion/");

/**
 * Args:
 *   value: what the spec asserts on.
 *
 * Returns:
 *   The matchers the spec calls, each passing.
 */
function fakeExpect(value) {
  return { toContain: () => value, toBeTruthy: () => value };
}
fakeExpect.any = () => Number;
fakeExpect.poll = (probe) => ({ toEqual: async () => probe() });

/**
 * Args:
 *   contexts: collects the options every context opens with once
 *     merged over the proxy the config hands every context, as Playwright's
 *     `browser.newContext` merges its `_defaultContextOptions`.
 *
 * Returns:
 *   A `chromium` whose pages answer 200 with HTML and a CSP.
 */
function fakeChromium(contexts) {
  return {
    launch: async () => ({
      newContext: async (options) => {
        contexts.push({ proxy: TOR_PROXY, ...options });
        return { newPage: async () => ({}) };
      },
      close: async () => {},
    }),
  };
}

/**
 * Args:
 *   contexts: collects the merged options of every context.
 *
 * Returns:
 *   `assertTargetAnswers` of the spec.
 */
function load(contexts) {
  const response = {
    status: () => 200,
    headers: () => ({ "content-type": "text/html", "content-security-policy": "default-src 'self'" }),
  };
  return loadInternals(
    SPEC,
    ["assertTargetAnswers"],
    {
      "@playwright/test": { test: () => {}, expect: fakeExpect, chromium: fakeChromium(contexts) },
      "./timeouts": { resolveTimeout: (ms) => ms },
      "./personas": { gotoOnion: async () => response, requireDotenvValue: (value) => value },
    },
    { URL },
  ).assertTargetAnswers;
}

/**
 * Args:
 *   proxy: the effective proxy of a context.
 *   hostname: the host the context opens.
 *
 * Returns:
 *   Whether the context reaches `hostname` without a proxy, so the resolver rule decides its address.
 */
function routesDirect(proxy, hostname) {
  if (!proxy || proxy.server === "direct://") {
    return true;
  }
  return String(proxy.bypass || "")
    .split(",")
    .map((entry) => entry.trim())
    .includes(hostname);
}

test("the shared-target probe reaches the target directly instead of through the configured Tor proxy", async () => {
  const contexts = [];
  await load(contexts)(TARGET_ADDRESS, TARGET_URL, "administrator-deploy");
  assert.equal(contexts.length, 1);
  assert.ok(routesDirect(contexts[0].proxy, TARGET_URL.hostname), `the probe context routes through ${JSON.stringify(contexts[0].proxy)}`);
});
