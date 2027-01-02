const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const SHARED = path.join(PROJECT_ROOT, "roles/web-app-jellyfin/tests/e2e/playwright/_shared.js");
const ADMINISTRATOR = "administrator";

/**
 * Returns:
 *   A Jellyfin stand-in. Like `SessionManager.GetAuthorizationToken`, a sign-in ends every session the same user
 *   already holds on the device id of the request.
 */
function jellyfin() {
  const sessions = [];
  let tokens = 0;
  return {
    sessions,
    holds: (token) => sessions.some((session) => session.token === token),
    apiFetchOnion: async (_request, _url, { headers, data }) => {
      const [, device] = headers["X-Emby-Authorization"].match(/DeviceId="([^"]+)"/);
      const others = sessions.filter((session) => session.user !== data.Username || session.device !== device);
      tokens += 1;
      const token = `token-${tokens}`;
      sessions.splice(0, sessions.length, ...others, { user: data.Username, device, token });
      return { json: async () => ({ AccessToken: token }) };
    },
  };
}

/**
 * Args:
 *   server: the stand-in every worker talks to.
 *   parallelIndex: the slot Playwright runs the worker in.
 *
 * Returns:
 *   A callback that signs a user in the way the helper of that worker does and resolves to the access token.
 */
function worker(server, parallelIndex) {
  const { authenticateByName } = loadInternals(
    SHARED,
    ["authenticateByName"],
    {
      "@playwright/test": { test: { info: () => ({ parallelIndex }) } },
      "./personas": {
        apiFetchOnion: server.apiFetchOnion,
        decodeDotenvQuotedValue: () => "",
        normalizeBaseUrl: () => "",
        requireDotenvValue: () => "",
      },
    },
    {},
  );
  return async (username) => (await (await authenticateByName({}, username, "password")).json()).AccessToken;
}

test("a sign-in of one worker leaves the session of another worker alone", async () => {
  const server = jellyfin();
  const token = await worker(server, 0)(ADMINISTRATOR);
  await worker(server, 1)(ADMINISTRATOR);
  assert.equal(server.holds(token), true, "the first worker must stay signed in");
});

test("a worker that signs in again replaces its session instead of adding one", async () => {
  const server = jellyfin();
  const signIn = worker(server, 0);
  await signIn(ADMINISTRATOR);
  const latest = await signIn(ADMINISTRATOR);
  assert.deepEqual(server.sessions.map(({ token }) => token), [latest]);
});
