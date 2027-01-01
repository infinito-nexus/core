const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const ISSUER = "https://auth.example.test/realms/main";
const FORM_ACTION = `${ISSUER}/login-actions/authenticate?session_code=one&execution=two`;
const USER = { username: "biber", password: "correct horse" };
const CONFIDENTIAL = { issuer: ISSUER, clientId: "shared", redirectUri: "https://app.example.test/", secret: "kept" };
const PUBLIC = { ...CONFIDENTIAL, clientId: "console", secret: "" };

const expectDouble = (value, message) => ({
  toBe: (wanted) => assert.equal(value, wanted, message),
  toBeTruthy: () => assert.ok(value, message),
});
const { accountTokens, authorizeCode, codeFlowTokens, htmlAttribute } = loadInternals(
  path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/personas/utils/code-flow.js"),
  ["accountTokens", "authorizeCode", "codeFlowTokens", "htmlAttribute"],
  {
    "node:crypto": crypto,
    "@playwright/test": { expect: expectDouble },
    "../../timeouts": { resolveTimeout: (ms) => ms },
    "./onion": { apiFetchOnion: (request, url, options) => request.fetch(url, options) },
  },
  { URL, URLSearchParams },
);

function answer(status, body, headers = {}) {
  return { status: () => status, headers: () => headers, text: async () => body, json: async () => body };
}

/**
 * Args:
 *   login: the client the realm knows.
 *   signedIn: whether the browser already holds a Keycloak session.
 *   redirect: changes the redirect Keycloak answers a login with; null keeps it.
 *
 * Returns:
 *   A browser double over that realm; `calls` lists every request, `open` counts the contexts nobody closed.
 */
function fakeKeycloak(login, { signedIn = false, redirect = null } = {}) {
  const calls = [];
  let asked;
  const redirectBack = () => {
    const target = new URL(asked.get("redirect_uri"));
    target.searchParams.set("code", "issued");
    target.searchParams.set("state", asked.get("state"));
    return answer(302, "", { location: String(redirect ? redirect(target) : target) });
  };
  const issue = (form) => {
    const challenge = crypto.createHash("sha256").update(form.code_verifier).digest("base64url");
    const accepted =
      form.code === "issued" &&
      form.client_id === login.clientId &&
      form.redirect_uri === login.redirectUri &&
      (form.client_secret ?? "") === login.secret &&
      challenge === asked.get("code_challenge");
    return accepted ? answer(200, { access_token: "for-biber" }) : answer(401, { error: "unauthorized_client" });
  };
  const request = {
    fetch: async (url, options) => {
      calls.push({ url, ...options });
      if (url.startsWith(`${ISSUER}/protocol/openid-connect/auth?`)) {
        asked = new URL(url).searchParams;
        const page = `<form id="login" action="${FORM_ACTION.replaceAll("&", "&amp;")}" method="post">`;
        return signedIn ? redirectBack() : answer(200, page);
      }
      if (url === FORM_ACTION) {
        const known = options.form.username === USER.username && options.form.password === USER.password;
        return known ? redirectBack() : answer(200, "Invalid username or password.");
      }
      return url === `${ISSUER}/protocol/openid-connect/token` ? issue(options.form) : answer(404, "");
    },
  };
  const browser = {
    calls,
    request,
    open: 0,
    newContext: async () => {
      browser.open += 1;
      return { request, close: async () => (browser.open -= 1) };
    },
  };
  return browser;
}

test("a login through the form ends in tokens and closes its context", async () => {
  const browser = fakeKeycloak(CONFIDENTIAL);
  assert.deepEqual(await codeFlowTokens(browser, CONFIDENTIAL, USER, "openid"), { access_token: "for-biber" });
  assert.equal(browser.open, 0);
});

test("a running Keycloak session is used without posting the password", async () => {
  const browser = fakeKeycloak(CONFIDENTIAL, { signedIn: true });
  await codeFlowTokens(browser, CONFIDENTIAL, USER, "openid");
  assert.deepEqual(
    browser.calls.map((call) => call.method),
    ["GET", "POST"],
  );
  assert.ok(browser.calls.every((call) => !call.form || !("password" in call.form)));
});

test("a public client sends no secret at all", async () => {
  const browser = fakeKeycloak(PUBLIC);
  await codeFlowTokens(browser, PUBLIC, USER, "openid");
  assert.ok(!("client_secret" in browser.calls.at(-1).form));
});

test("a refused secret fails and still closes the context", async () => {
  const browser = fakeKeycloak(CONFIDENTIAL);
  await assert.rejects(codeFlowTokens(browser, { ...CONFIDENTIAL, secret: "stale" }, USER, "openid"), /exchange for tokens/);
  assert.equal(browser.open, 0);
});

test("a wrong password never counts as a login", async () => {
  const { request } = fakeKeycloak(CONFIDENTIAL);
  await assert.rejects(authorizeCode(request, CONFIDENTIAL, { ...USER, password: "wrong" }, "openid"), /redirected back/);
});

test("a redirect with a foreign state or to a foreign address is refused", async () => {
  const foreignState = (target) => {
    target.searchParams.set("state", "planted");
    return target;
  };
  const foreignAddress = (target) => new URL(`https://elsewhere.example.test/${target.search}`);
  const refusals = [
    [foreignState, /must return its state/],
    [foreignAddress, /must reach its redirect URI/],
  ];
  for (const [redirect, message] of refusals) {
    const { request } = fakeKeycloak(CONFIDENTIAL, { redirect });
    await assert.rejects(authorizeCode(request, CONFIDENTIAL, USER, "openid"), message);
  }
});

test("account tokens come from the public console of the same realm", async () => {
  const console = { issuer: ISSUER, clientId: "account-console", redirectUri: `${ISSUER}/account/`, secret: "" };
  assert.deepEqual(await accountTokens(fakeKeycloak(console), ISSUER, USER), { access_token: "for-biber" });
});

test("an attribute is decoded once, never twice", () => {
  assert.equal(htmlAttribute("a&#x3D;1&amp;b&#61;&quot;2&quot;"), 'a=1&b="2"');
  assert.equal(htmlAttribute("&#38;quot;"), "&quot;");
  assert.equal(htmlAttribute("&amp;#61;"), "&#61;");
});
