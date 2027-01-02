const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const FILE = path.join(PROJECT_ROOT, "roles/web-app-openpost/tests/e2e/playwright/test-crossposter-draft.js");
const POLL_MS = 60_000;
const WORKSPACE = "workspace-1";
const TEXT = "Desk review cp-1 #crossposterreview";
const HOME = "https://microblog.example/home";

/**
 * Args:
 *   clock: `now` in milliseconds, moved on by every wait.
 *
 * Returns:
 *   Playwright's `expect` for the checks the helpers make, waiting on that clock.
 */
function expectOn(clock) {
  const expect = (value, message) => ({
    toBeTruthy: () => assert.ok(value, message),
  });
  expect.poll = (read, { timeout, message }) => {
    const until = async (holds) => {
      const end = clock.now + timeout;
      while (!holds(await read())) {
        if (clock.now >= end) throw new Error(message);
        clock.now += 1000;
      }
    };
    return {
      toBe: (wanted) => until((value) => value === wanted),
      not: { toContain: (unwanted) => until((value) => !value.includes(unwanted)) },
    };
  };
  return expect;
}

/**
 * Args:
 *   activeAt: when the review route becomes active, in milliseconds; it forwards no status posted before.
 *
 * Returns:
 *   The clock, the statuses posted on Mastodon with their time, and `run`, which fills the review set and posts TEXT.
 */
function desk(activeAt) {
  const clock = { now: 0 };
  const statuses = [];
  const page = {
    getByRole: () => ({ click: async () => undefined }),
    waitForLoadState: async () => undefined,
    waitForTimeout: async (ms) => {
      clock.now += ms;
    },
    url: () => HOME,
    evaluate: async () => "session-token",
    request: {
      post: async (url, { form }) => {
        statuses.push({ text: form.status, at: clock.now });
        return { ok: () => true, status: () => 200 };
      },
    },
  };
  const drafts = (marker) =>
    statuses
      .filter((status) => status.at >= activeAt && status.text.includes("#crossposterreview"))
      .filter((status) => clock.now >= status.at + POLL_MS && status.text.includes(marker))
      .map(() => ({ metadata: { crossposter_route: "ci-review" } }));
  const shared = {
    env: { crossposterPollSeconds: POLL_MS / 1000, mastodonBaseUrl: "https://microblog.example", oidcIssuerUrl: "https://auth.example" },
    apiRequest: async (_page, _headers, method, target) => {
      const { pathname, searchParams } = new URL(target, "https://publish.example");
      if (method !== "GET") return null;
      return pathname === "/social-sets" ? [{ id: "set-1", name: "Crossposter review" }] : drafts(searchParams.get("search"));
    },
  };
  const { routeReview, postOnMastodon } = loadInternals(
    FILE,
    ["routeReview", "postOnMastodon"],
    {
      "@playwright/test": { test: () => undefined, expect: expectOn(clock) },
      "./personas": { gotoOnion: async () => undefined, performKeycloakLoginForm: async () => undefined },
      "./timeouts": { resolveTimeout: (value) => value },
    },
    { Date: { now: () => clock.now } },
  );
  const run = async () => {
    await routeReview(page, shared, {}, { workspace: WORKSPACE, account: "account-1" });
    await postOnMastodon(page, shared, TEXT, "administrator", { headers: {}, workspace: WORKSPACE });
  };
  return { clock, statuses, run };
}

test("the status under test is posted once the route forwards statuses, however late that is", async () => {
  const activeAt = 130_000;
  const { statuses, run } = desk(activeAt);

  await run();

  const reviewed = statuses.filter((status) => status.text === TEXT);
  assert.equal(reviewed.length, 1);
  assert.ok(reviewed[0].at >= activeAt, `posted after ${reviewed[0].at} ms, the route was active after ${activeAt} ms`);
});

test("a route that never becomes active stops the test before it posts, and says so", async () => {
  const { statuses, run } = desk(Infinity);

  await assert.rejects(run(), /the review route must become active/);

  assert.deepEqual(statuses.filter((status) => status.text === TEXT), []);
});

test("Mastodon gets at most one sign per poll of the crossposter", async () => {
  const { clock, statuses, run } = desk(130_000);

  await run();

  assert.ok(statuses.length - 1 <= clock.now / POLL_MS + 1, `${statuses.length - 1} signs in ${clock.now} ms`);
});
