const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const SPECS = path.join(PROJECT_ROOT, "roles/web-svc-menu/tests/e2e/playwright");
const BOOKS = { id: "web-app-bookwyrm", url: "http://book.example.onion" };
const SIGN_IN = { id: "web-app-keycloak", url: "http://auth.example.onion" };

/**
 * Args:
 *   shown: the address the frame ends on.
 *   script: whether the page in the frame carries the bar script.
 *   bar: whether the page in the frame shows the bar.
 *
 * Returns:
 *   The run of the frame test with BookWyrm framed by the dashboard.
 */
function run({ shown, script = true, bar = false }) {
  const bodies = [];
  const define = (name, body) => bodies.push(body);
  define.skip = (condition) => assert.equal(Boolean(condition), false);
  const expect = (actual, message) => ({
    toBe: (value) => assert.equal(actual, value, message),
    toContain: (value) => assert.ok(actual.includes(value), message),
    toHaveCount: async (count) => assert.equal(actual.count, count, message),
    toPass: () => actual(),
  });
  const frame = {
    url: () => shown,
    evaluate: async (callback) => {
      const answers = { initPlatformBar: script ? "function" : "undefined", "infinito-menu": !bar };
      const asked = Object.keys(answers).find((name) => String(callback).includes(name));
      return answers[asked];
    },
  };
  const page = {
    locator: (selector) => ({
      count: selector.includes(`[src^="${BOOKS.url}"]`) ? 1 : 0,
      elementHandle: async () => ({ contentFrame: async () => frame }),
    }),
  };
  const env = { dashboardUrl: "http://dashboard.example.onion", targets: [BOOKS, SIGN_IN], landings: [], framed: [BOOKS.id] };
  const { register } = loadInternals(
    path.join(SPECS, "test-bar-frame.js"),
    ["register"],
    { "@playwright/test": { test: define, expect }, "./personas": { gotoOnion: async () => undefined }, "./_bar": { env } },
    { URL },
  );
  register();
  return bodies[0]({ page });
}

test("the frame may end on the application or on the sign-in it sends a guest to", async () => {
  await run({ shown: `${BOOKS.url}/` });
  await run({ shown: `${SIGN_IN.url}/realms/main/login` });
});

test("a page outside the deployed roles fails the frame test", async () => {
  await assert.rejects(run({ shown: "http://elsewhere.example.org/" }), /page of a deployed role/);
});

test("a frame that shows the bar or lacks its script fails the frame test", async () => {
  await assert.rejects(run({ shown: BOOKS.url, bar: true }), /the bar stays hidden/);
  await assert.rejects(run({ shown: BOOKS.url, script: false }), /the bar script must load/);
});
