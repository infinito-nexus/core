const test = require("node:test");
const timers = require("node:timers/promises");
const assert = require("node:assert/strict");
const path = require("node:path");
const { pollingExpect } = require("./polling-expect");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../../..");
const { DOMAIN } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/domain.js"));
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const NETWORK = path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/personas/utils/network.js");
const ONION = path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/personas/utils/onion.js");
const API = path.join(PROJECT_ROOT, "roles/web-app-peertube/tests/e2e/playwright/peertube/api.js");
const BASE_URL = `https://video.${DOMAIN}`;
const LIMIT = 50;
const ACCOUNT = { id: 7, username: "biber" };
const ROUTES = {
  "GET /api/v1/config": () => ({}),
  "GET /api/v1/oauth-clients/local": () => ({ client_id: "id", client_secret: "client-secret" }),
  "POST /api/v1/users/token": ({ form }) =>
    form.client_id === "id" && form.grant_type === "password" && form.username === "root" && { access_token: "root-token" },
  "GET /api/v1/users": ({ headers }) => headers.Authorization === "Bearer root-token" && { data: [{ id: 1, username: "root" }, ACCOUNT] },
};

process.env.PLAYWRIGHT_NETWORK_SUFFIXES = JSON.stringify({ tor: ".onion" });
const transport = loadInternals(
  ONION,
  ["apiFetchOnion", "apiGetOnion"],
  { "./network": require(NETWORK), "../../timeouts": { isOnionTarget: () => false, resolveTimeout: (value) => value } },
  { setTimeout, URL },
);

/**
 * Args:
 *   used: API requests the address already made in the running window.
 *   windowRequests: requests after which the window ends and the count starts anew.
 *
 * Returns:
 *   A PeerTube stand-in that answers the calls of `ROUTES`, 404 to any other method or path and 401 to a refused
 *   login, and whose page and responses report how much of the API rate limit is left. Its page asks for the
 *   configuration when it opens; `useUp` stands for the requests of another worker behind the same address.
 */
function peertube(used, windowRequests) {
  const app = { opened: [], answered: [] };
  const listeners = new Set();
  let count = used;
  let asked = 0;
  const left = () => Math.max(LIMIT - count, 0);
  const answer = async (url, { method = "GET", ...options } = {}) => {
    asked += 1;
    count = asked === windowRequests ? 1 : count + 1;
    const route = ROUTES[`${method} ${new URL(url).pathname}`];
    const body = route && route(options);
    const status = count > LIMIT ? 429 : route ? (body ? 200 : 401) : 404;
    return {
      ok: () => status === 200,
      status: () => status,
      headers: () => ({ "retry-after": "0", "x-ratelimit-remaining": String(left()) }),
      json: async () => body,
    };
  };
  const request = {
    fetch: answer,
    get: (url, options) => answer(url, { ...options, method: "GET" }),
    post: (url, options) => answer(url, { ...options, method: "POST" }),
  };
  app.useUp = () => {
    count = LIMIT;
  };
  app.page = {
    request,
    on: (_event, listener) => listeners.add(listener),
    off: (_event, listener) => listeners.delete(listener),
    waitForLoadState: async () => undefined,
    goto: async (url) => {
      app.opened.push({ url, left: left() });
      const response = await answer(`${BASE_URL}/api/v1/config`);
      app.answered.push(response.status());
      for (const listener of listeners) listener({ ...response, request: () => ({ method: () => "GET" }) });
      return response;
    },
  };
  return app;
}

function load() {
  return loadInternals(
    API,
    ["gotoWithinRateLimit", "openOutsideRateLimit", "passwordAccessToken", "peertubeAccountOf"],
    {
      "node:timers/promises": timers,
      "@playwright/test": { expect: pollingExpect },
      "../personas": { ...transport, gotoOnion: (page, url) => page.goto(url) },
      "../timeouts": { resolveTimeout: (value) => value },
    },
    {},
  );
}

test("a page opens only once a whole sign-in fits into the API rate limit", async () => {
  const app = peertube(LIMIT - 12, 4);
  await load().gotoWithinRateLimit(app.page, BASE_URL, "/login");
  assert.deepEqual(app.opened, [{ url: `${BASE_URL}/login`, left: LIMIT - 1 }]);
});

test("a page opens at once while the API rate limit has room", async () => {
  const app = peertube(0, LIMIT);
  await load().gotoWithinRateLimit(app.page, BASE_URL, "/login");
  assert.deepEqual(app.opened, [{ url: `${BASE_URL}/login`, left: LIMIT - 1 }]);
});

test("a PeerTube that reports no rate limit fails the step instead of opening the page", async () => {
  const app = peertube(0, LIMIT);
  app.page.request.fetch = async () => ({ status: () => 200, headers: () => ({}) });
  await assert.rejects(load().gotoWithinRateLimit(app.page, BASE_URL, "/login"), /API rate limit left before \/login opens/);
  assert.deepEqual(app.opened, []);
});

test("a page whose requests another worker used up in between opens again", async () => {
  const app = peertube(0, 3);
  const { gotoWithinRateLimit, openOutsideRateLimit } = load();
  await gotoWithinRateLimit(app.page, BASE_URL, "/login", (page, url) => {
    app.useUp();
    return openOutsideRateLimit(page, url);
  });
  assert.deepEqual(app.answered, [429, 200]);
});

test("the lookup of the API client outwaits a used-up API rate limit", async () => {
  const app = peertube(LIMIT, 2);
  assert.equal(await load().passwordAccessToken(app.page.request, BASE_URL, "root", ""), "root-token");
});

test("the request of the root token outwaits a used-up API rate limit", async () => {
  const app = peertube(LIMIT - 1, 3);
  assert.equal(await load().passwordAccessToken(app.page.request, BASE_URL, "root", ""), "root-token");
});

test("the account lookup outwaits a used-up API rate limit", async () => {
  const app = peertube(LIMIT, 2);
  assert.deepEqual(await load().peertubeAccountOf(app.page.request, BASE_URL, "root-token", ACCOUNT.username), ACCOUNT);
});
