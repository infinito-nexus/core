const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const Module = require("node:module");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../../..");
process.env.PLAYWRIGHT_NETWORK_SUFFIXES = JSON.stringify({ tor: ".onion" });
process.env.PLAYWRIGHT_TIMEOUT_FACTOR = "0.001";

const loadModule = Module._load;
Module._load = function (request, ...rest) {
  return request === "@playwright/test" ? { expect: () => ({}) } : loadModule.call(this, request, ...rest);
};
const {
  keycloakAdminAddUserToGroup,
  keycloakAdminCreateUser,
  keycloakAdminDeleteUser,
  keycloakAdminSetUserAttributes,
  keycloakAdminUpdateUser,
  keycloakRemoveUserFromGroupViaRest,
} = require(path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/personas/utils/keycloak.js"));
Module._load = loadModule;

const KEYCLOAK = "https://auth.example.test";
const ONION_KEYCLOAK = "http://auth.abcdefghijklmnop.onion";
const LOST = "Proxy connection timed out";
const REALM = "main";
const USER_ID = "user-1";
const GROUPS = {
  "baserow-admin": { id: "baserow-admin", name: "administrator", path: "/roles/web-app-baserow/administrator" },
  "baserow-user": { id: "baserow-user", name: "user", path: "/roles/web-app-baserow/user" },
  "prometheus-admin": { id: "prometheus-admin", name: "administrator", path: "/roles/web-app-prometheus/administrator" },
  "matomo-admin": { id: "matomo-admin", name: "administrator", path: "/roles/web-app-matomo/administrator" },
};

/**
 * Args:
 *   body: value the response's `json()` resolves to.
 *   status: HTTP status of the response.
 *
 * Returns:
 *   A Playwright APIResponse double.
 */
function response(body, status = 200) {
  return {
    ok: () => status >= 200 && status < 300,
    status: () => status,
    text: async () => JSON.stringify(body ?? ""),
    json: async () => body,
  };
}

/**
 * Args:
 *   members: ids of the groups the user holds before the call.
 *   base: base URL the realm is served under.
 *   cascade: whether a leave also drops every held group of the same name, as Keycloak 26.8.2 does for LDAP role groups.
 *   leaveStatus: HTTP status the leave answers with after its cascade.
 *   refusedJoins: ids of the groups whose join answers 403.
 *   uses: how many admin calls each token is good for before it answers 401; a token never expires without it.
 *   lost: what the transport loses of every other request, the first included: the "request" before the realm sees it, or the "answer" once the realm processed it.
 *
 * Returns:
 *   A request double over a one-user realm, its verbs going through `fetch` as in Playwright, that records every request in `sent` and every join in `joins`.
 */
function fakeKeycloak(members, { base = KEYCLOAK, cascade, leaveStatus = 204, refusedJoins = [], uses, lost }) {
  const userUrl = `${base}/admin/realms/${REALM}/users/${USER_ID}`;
  const membershipPrefix = `${userUrl}/groups`;
  const idOf = (url) => url.slice(membershipPrefix.length + 1);
  const state = {
    held: new Set(members),
    joins: [],
    sent: [],
    tokens: 0,
    user: { id: USER_ID, username: "platformadmin", attributes: { department: ["Sales"] } },
  };
  const { held, joins, sent } = state;
  let spent = 0;
  const realm = {
    POST: (url) => {
      if (!url.endsWith("/token")) return response(null, 201);
      state.tokens += 1;
      spent = 0;
      return response({ access_token: `probe-token-${state.tokens}` });
    },
    GET: (url) => {
      if (url === userUrl) return response(state.user);
      if (url.includes("/users?username=")) return response([state.user]);
      if (url.includes("/group-by-path/")) {
        const wanted = `/${url.split("/group-by-path/")[1]}`;
        return response(Object.values(GROUPS).find((group) => group.path === wanted));
      }
      if (url.startsWith(`${membershipPrefix}?`)) return response([...held].map((id) => GROUPS[id]));
      return response(null, 404);
    },
    DELETE: (url) => {
      if (url === userUrl) {
        const status = state.user ? 204 : 404;
        state.user = null;
        return response(null, status);
      }
      const target = GROUPS[idOf(url)];
      for (const id of [...held]) {
        const collateral = cascade && GROUPS[id].name === target.name && id !== target.id;
        if (collateral || (id === target.id && leaveStatus < 300)) held.delete(id);
      }
      return response(leaveStatus < 300 ? null : { error: "multiple LDAP objects" }, leaveStatus);
    },
    PUT: (url, { data }) => {
      if (url === userUrl) {
        state.user = data;
        return response(null, 204);
      }
      const id = idOf(url);
      joins.push(id);
      if (refusedJoins.includes(id)) return response({ error: "forbidden" }, 403);
      held.add(id);
      return response(null, 204);
    },
  };
  const admits = (url, headers) => {
    if (url.endsWith("/token")) return true;
    spent += 1;
    return !(spent > uses) && headers.Authorization === `Bearer probe-token-${state.tokens}`;
  };
  const fetch = async (url, { method, ...opts }) => {
    sent.push(`${method} ${url}`);
    const loses = sent.length % 2 === 1 ? lost : null;
    if (loses === "request") throw new Error(LOST);
    const answer = admits(url, opts.headers) ? realm[method](url, opts) : response({ error: "HTTP 401 Unauthorized" }, 401);
    if (loses === "answer") throw new Error(LOST);
    return answer;
  };
  const verb = (method) => (url, opts) => fetch(url, { ...opts, method });
  return Object.assign(state, { fetch, get: verb("GET"), post: verb("POST"), put: verb("PUT"), delete: verb("DELETE") });
}

/**
 * Args:
 *   request: request double from `fakeKeycloak`.
 *   groupPath: path of the group the user leaves.
 *   base: base URL the double serves its realm under.
 *
 * Returns:
 *   The promise of the helper's leave.
 */
function leave(request, groupPath, base = KEYCLOAK) {
  return keycloakRemoveUserFromGroupViaRest(request, base, REALM, "admin", "probe-secret", groupPath, "platformadmin", {});
}

test("a leave that cascades to the same-named role groups of other apps joins those groups back", async () => {
  const keycloak = fakeKeycloak(["baserow-admin", "baserow-user", "prometheus-admin", "matomo-admin"], { cascade: true });
  await leave(keycloak, GROUPS["baserow-admin"].path);
  assert.deepEqual([...keycloak.held].sort(), ["baserow-user", "matomo-admin", "prometheus-admin"]);
  assert.deepEqual(keycloak.joins.sort(), ["matomo-admin", "prometheus-admin"]);
});

test("a leave that drops only its own group joins nothing back", async () => {
  const keycloak = fakeKeycloak(["baserow-admin", "baserow-user", "prometheus-admin"], { cascade: false });
  await leave(keycloak, GROUPS["baserow-admin"].path);
  assert.deepEqual([...keycloak.held].sort(), ["baserow-user", "prometheus-admin"]);
  assert.deepEqual(keycloak.joins, []);
});

test("the left group itself is never joined back", async () => {
  const keycloak = fakeKeycloak(["baserow-admin", "prometheus-admin"], { cascade: true });
  await leave(keycloak, GROUPS["baserow-admin"].path);
  assert.equal(keycloak.held.has("baserow-admin"), false);
  assert.equal(keycloak.joins.includes("baserow-admin"), false);
});

test("a 400 leave after a partial cascade still joins the collateral back and then rejects", async () => {
  const keycloak = fakeKeycloak(["baserow-admin", "prometheus-admin", "matomo-admin"], { cascade: true, leaveStatus: 400 });
  await assert.rejects(leave(keycloak, GROUPS["baserow-admin"].path), /leave \/roles\/web-app-baserow\/administrator answered 400/);
  assert.deepEqual(keycloak.joins.sort(), ["matomo-admin", "prometheus-admin"]);
  assert.deepEqual([...keycloak.held].sort(), ["baserow-admin", "matomo-admin", "prometheus-admin"]);
});

test("a rejoin refused mid-loop still attempts every other rejoin and names only the refused group", async () => {
  const keycloak = fakeKeycloak(["baserow-admin", "prometheus-admin", "matomo-admin"], {
    cascade: true,
    refusedJoins: ["prometheus-admin"],
  });
  const rejection = await leave(keycloak, GROUPS["baserow-admin"].path).then(
    () => assert.fail("a refused rejoin must reject the leave"),
    (error) => String(error),
  );
  assert.deepEqual(keycloak.joins.sort(), ["matomo-admin", "prometheus-admin"]);
  assert.equal(keycloak.held.has("matomo-admin"), true);
  assert.match(rejection, /rejoin \/roles\/web-app-prometheus\/administrator answered 403/);
  assert.doesNotMatch(rejection, /web-app-matomo/);
});

for (const lost of ["request", "answer"]) {
  test(`a leave over Tor completes although every other ${lost} is lost, on clearnet it gives up at the first`, async () => {
    const members = ["baserow-admin", "prometheus-admin"];
    const overTor = fakeKeycloak(members, { base: ONION_KEYCLOAK, cascade: true, lost });
    await leave(overTor, GROUPS["baserow-admin"].path, ONION_KEYCLOAK);
    assert.deepEqual([...overTor.held], ["prometheus-admin"]);

    const onClearnet = fakeKeycloak(members, { cascade: true, lost });
    await assert.rejects(leave(onClearnet, GROUPS["baserow-admin"].path), new RegExp(LOST));
    assert.equal(onClearnet.sent.length, 1);
    assert.deepEqual([...onClearnet.held], members);
  });
}

test("a join over Tor is repeated when its answer is lost, and beforeJoin runs once, before the first join request only", async () => {
  const keycloak = fakeKeycloak([], { base: ONION_KEYCLOAK, lost: "answer" });
  const joinsAtCall = [];
  const join = () =>
    keycloakAdminAddUserToGroup(keycloak, ONION_KEYCLOAK, REALM, GROUPS["baserow-user"].path, "platformadmin", "admin", "probe-secret", {
      beforeJoin: () => joinsAtCall.push(keycloak.joins.length),
    });
  assert.equal(await join(), true);
  assert.equal(await join(), false);
  assert.deepEqual([...keycloak.held], ["baserow-user"]);
  assert.deepEqual(joinsAtCall, [0]);
});

test("the user helpers over Tor repeat a request whose answer is lost, only a create is sent once", async () => {
  const keycloak = fakeKeycloak([], { base: ONION_KEYCLOAK, lost: "answer" });
  const realm = [keycloak, ONION_KEYCLOAK, REALM];
  const admin = ["admin", "probe-secret"];

  const previous = await keycloakAdminSetUserAttributes(...realm, "platformadmin", { department: "Support" }, ...admin);
  assert.deepEqual(previous, { department: ["Sales"] });
  assert.deepEqual(keycloak.user.attributes, { department: ["Support"] });

  await keycloakAdminUpdateUser(...realm, USER_ID, { username: "renamed" }, ...admin);
  assert.deepEqual(keycloak.user, { id: USER_ID, username: "renamed", attributes: { department: ["Support"] } });

  await keycloakAdminDeleteUser(...realm, USER_ID, ...admin);
  assert.equal(keycloak.user, null);

  await assert.rejects(keycloakAdminCreateUser(...realm, { username: "fresh" }, ...admin), new RegExp(LOST));
  assert.equal(keycloak.sent.filter((request) => request === `POST ${ONION_KEYCLOAK}/admin/realms/${REALM}/users`).length, 1);
});

test("a leave, a join and the user helpers complete although every admin token expires after one call", async () => {
  const keycloak = fakeKeycloak(["baserow-admin", "prometheus-admin"], { cascade: true, uses: 1 });
  const realm = [keycloak, KEYCLOAK, REALM];
  const admin = ["admin", "probe-secret"];

  await leave(keycloak, GROUPS["baserow-admin"].path);
  assert.deepEqual([...keycloak.held], ["prometheus-admin"]);
  assert.equal(await keycloakAdminAddUserToGroup(...realm, GROUPS["baserow-user"].path, "platformadmin", ...admin), true);
  assert.deepEqual([...keycloak.held].sort(), ["baserow-user", "prometheus-admin"]);

  await keycloakAdminSetUserAttributes(...realm, "platformadmin", { department: "Support" }, ...admin);
  await keycloakAdminUpdateUser(...realm, USER_ID, { username: "renamed" }, ...admin);
  assert.deepEqual(keycloak.user, { id: USER_ID, username: "renamed", attributes: { department: ["Support"] } });
});

test("a leave whose fresh token is refused as well gives up after one repeat", async () => {
  const keycloak = fakeKeycloak(["baserow-admin"], { uses: 0 });
  await assert.rejects(leave(keycloak, GROUPS["baserow-admin"].path), /Keycloak user lookup failed: 401/);
  assert.equal(keycloak.tokens, 2);
  assert.deepEqual([...keycloak.held], ["baserow-admin"]);
});
