// covers: roles/web-app-polis/files/patch/access.patch roles/web-app-polis/tests/unit/javascript/files/patch/_patched.js
const test = require("node:test");
const assert = require("node:assert/strict");
const { patched, run } = require("./_patched");

const USER = "/roles/web-app-polis/user";
const ADMINISTRATOR = "/roles/web-app-polis/administrator";
const SETTINGS = {
  POLIS_GROUPS_CLAIM: "groups",
  POLIS_USER_GROUP: USER,
  POLIS_ADMINISTRATOR_GROUP: ADMINISTRATOR,
  POLIS_PARTICIPATION: "guest",
};

/**
 * Args:
 *   settings: the environment of the server.
 *
 * Returns:
 *   The access rules.
 */
function load(settings) {
  return run(
    patched("access.patch", "server/src/auth/access.ts"),
    {
      process: { env: settings },
      failJson: (res, status, code) => ({ res, status, code }),
    },
    ["isAdministratorAccount", "isMember", "rememberAccount", "requireAdministrator", "verifiedAccountsOnly"],
  );
}

test("only the two groups of the role make an account a member", () => {
  const { isMember } = load(SETTINGS);
  assert.equal(isMember({ groups: [USER] }), true);
  assert.equal(isMember({ groups: [ADMINISTRATOR] }), true);
  for (const claims of [
    undefined,
    {},
    { groups: [] },
    { groups: USER },
    { groups: ["/roles/web-app-decidim/user"] },
    { groups: [`${USER}/nested`] },
    { roles: [USER] },
  ]) {
    assert.equal(isMember(claims), false, JSON.stringify(claims));
  }
});

test("only an administrator passes the check in front of a new conversation", () => {
  const { requireAdministrator } = load(SETTINGS);
  const ask = (oidcUser) => requireAdministrator({ p: { oidcUser } }, "answer", () => "passed");
  assert.equal(ask({ groups: [ADMINISTRATOR] }), "passed");
  for (const claims of [undefined, {}, { groups: [USER] }]) {
    assert.deepEqual(
      ask(claims),
      { res: "answer", status: 403, code: "polis_err_administrators_only" },
      JSON.stringify(claims),
    );
  }
});

test("the setting decides whether guests are turned away", () => {
  assert.equal(load(SETTINGS).verifiedAccountsOnly, false);
  assert.equal(load({ ...SETTINGS, POLIS_PARTICIPATION: "verified" }).verifiedAccountsOnly, true);
});

test("the server does not start with an unknown or a missing setting", () => {
  assert.throws(() => load({ ...SETTINGS, POLIS_PARTICIPATION: "anonymous" }), /guest or verified/);
  for (const name of Object.keys(SETTINGS)) {
    assert.throws(() => load({ ...SETTINGS, [name]: "" }), new RegExp(`${name} must be set`));
  }
});

test("an account manages conversations only while its token names the administrator group", () => {
  const { isAdministratorAccount, rememberAccount } = load(SETTINGS);
  assert.equal(isAdministratorAccount(7), false);
  rememberAccount(7, { groups: [ADMINISTRATOR] });
  assert.equal(isAdministratorAccount(7), true);
  assert.equal(isAdministratorAccount(8), false);
  assert.equal(isAdministratorAccount(undefined), false);
  rememberAccount(7, { groups: [USER] });
  assert.equal(isAdministratorAccount(7), false);
});

/**
 * Args:
 *   participation: the value of `POLIS_PARTICIPATION`.
 *   request: `{ method, token, optional, query, body }`; the token is one of the names below.
 *
 * Returns:
 *   Whether the server looks at the token or treats the request as a guest's.
 */
function acceptsToken(participation, { token, optional, ...request }) {
  const claims = { member: { groups: [USER] }, stranger: { groups: [] } };
  const { isMember, verifiedAccountsOnly } = load({ ...SETTINGS, POLIS_PARTICIPATION: participation });
  const [, source] = patched("access.patch", "server/src/auth/hybrid-jwt.ts").match(
    /(function _mayActAsGuest[\s\S]*?)\/\*\*/,
  );
  const { _acceptedAuthorization } = run(
    source,
    { isMember, verifiedAccountsOnly, _isOidcJWT: (name) => name in claims, jwt: { decode: (name) => claims[name] } },
    ["_acceptedAuthorization"],
  );
  const headers = { authorization: `Bearer ${token}` };
  return _acceptedAuthorization({ ...request, headers }, optional) !== undefined;
}

const CONVERSATION = { conversation_id: "2demo" };

test("an account outside the groups counts as a guest exactly where a guest is enough", () => {
  const read = { method: "GET", token: "stranger", optional: true, query: CONVERSATION };
  const vote = { method: "POST", token: "stranger", optional: true, body: CONVERSATION };
  assert.equal(acceptsToken("guest", read), false);
  assert.equal(acceptsToken("guest", vote), false);
  assert.equal(acceptsToken("verified", read), false);
  assert.equal(acceptsToken("verified", { ...read, query: { report_id: "r2demo" } }), false);
  assert.equal(acceptsToken("verified", vote), true);
  assert.equal(acceptsToken("guest", { ...vote, optional: false }), true);
  assert.equal(acceptsToken("guest", { ...vote, token: "member" }), true);
});

test("an account outside the groups stays refused where no conversation is named", () => {
  assert.equal(acceptsToken("guest", { method: "GET", token: "stranger", optional: true, query: {} }), true);
});

test("the token of a guest counts only while guests may take part", () => {
  const vote = { method: "POST", token: "guest", optional: true, body: CONVERSATION };
  assert.equal(acceptsToken("guest", vote), true);
  assert.equal(acceptsToken("verified", vote), false);
});
