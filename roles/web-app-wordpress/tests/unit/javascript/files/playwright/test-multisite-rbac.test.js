// covers: roles/web-app-wordpress/tests/e2e/playwright/test-multisite-rbac.js roles/test-e2e-playwright/files/personas/utils/keycloak.js tests/unit/javascript/utils/** group_vars/** default.env
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { DOMAIN } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/domain.js"));
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const GROUP = { id: "network-admin", path: "/roles/web-app-wordpress/network-administrator" };
const USER = { id: "user-1", username: "biber" };
const ENV = {
  keycloakBaseUrl: `https://auth.${DOMAIN}`,
  realmName: "main",
  biberUsername: USER.username,
  superAdminUsername: "administrator",
  superAdminPassword: "probe-secret",
};
const MEMBERSHIPS = `${ENV.keycloakBaseUrl}/admin/realms/${ENV.realmName}/users/${USER.id}/groups`;

const personas = loadInternals(
  path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/personas/utils/keycloak.js"),
  ["keycloakAdminAddUserToGroup", "keycloakRemoveUserFromGroupViaRest"],
  {
    "./onion": {
      apiGetOnion: (request, url, options) => request.get(url, options),
      apiFetchOnion: (request, url, options) => request.fetch(url, options),
    },
  },
  {},
);
const { withBiberInGroup } = loadInternals(
  path.join(PROJECT_ROOT, "roles/web-app-wordpress/tests/e2e/playwright/test-multisite-rbac.js"),
  ["withBiberInGroup"],
  { "./personas": personas },
  { console: { warn: () => {} } },
);

function response(body) {
  return { ok: () => true, status: () => 200, text: async () => JSON.stringify(body), json: async () => body };
}

/**
 * Args:
 *   lostRemovals: how many of the first group removals never reach the realm.
 *
 * Returns:
 *   A browser double whose contexts talk to one realm; `held` is the group set of its only user.
 */
function browserOverRealm(lostRemovals) {
  const held = new Set();
  let removals = 0;
  const request = {
    get: async (url) => {
      if (url.includes("/users?username=")) return response([USER]);
      if (url.includes("/group-by-path/")) return response(GROUP);
      return response([...held].map(() => GROUP));
    },
    fetch: async (url, { method }) => {
      if (method === "POST") return response({ access_token: "probe-token" });
      if (method === "PUT") {
        held.add(url.slice(MEMBERSHIPS.length + 1));
        return response(null);
      }
      assert.equal(method, "DELETE");
      removals += 1;
      if (removals <= lostRemovals) throw new Error("Proxy connection timed out");
      held.delete(url.slice(MEMBERSHIPS.length + 1));
      return response(null);
    },
  };
  return { held, newContext: async () => ({ request, close: async () => {} }) };
}

function attempt(browser, body) {
  return withBiberInGroup(browser, { env: ENV }, GROUP.path, body);
}

async function failedAttemptThatLosesItsRemoval() {
  const browser = browserOverRealm(1);
  await assert.rejects(
    attempt(browser, async () => {
      throw new Error("the login failed");
    }),
    /the login failed/,
  );
  assert.deepEqual([...browser.held], [GROUP.id]);
  return browser;
}

test("a retry that leaves the group itself does not put biber back after a lost removal", async () => {
  const browser = await failedAttemptThatLosesItsRemoval();
  await attempt(browser, async (leaveGroup) => {
    assert.deepEqual([...browser.held], [GROUP.id]);
    await leaveGroup();
    assert.deepEqual([...browser.held], []);
  });
  assert.deepEqual([...browser.held], []);
});

test("a retry that never leaves the group itself still removes the leftover of a lost removal", async () => {
  const browser = await failedAttemptThatLosesItsRemoval();
  await attempt(browser, async () => assert.deepEqual([...browser.held], [GROUP.id]));
  assert.deepEqual([...browser.held], []);
});
