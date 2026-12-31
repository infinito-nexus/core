const { createHash, randomBytes, randomUUID } = require("node:crypto");
const { expect } = require("@playwright/test");

const { resolveTimeout } = require("../../timeouts");
const { apiFetchOnion } = require("./onion");

const ACCOUNT_CLIENT = "account-console";
const CALL_MS = 30_000;
const LOGIN_FORM = /<form\b[^>]*\baction="([^"]*\/login-actions\/authenticate[^"]*)"/i;

/**
 * Args:
 *   value: an attribute value as it stands in Keycloak's HTML.
 *
 * Returns:
 *   The value with its character references decoded.
 */
function htmlAttribute(value) {
  const named = { amp: "&", quot: '"' };
  return value.replace(/&(?:#x([0-9a-f]+)|#(\d+)|(amp|quot));/gi, (_, hex, decimal, name) =>
    name ? named[name.toLowerCase()] : String.fromCharCode(hex ? parseInt(hex, 16) : Number(decimal)),
  );
}

/**
 * Args:
 *   html: a Keycloak page.
 *
 * Returns:
 *   The address its login form posts to, or an empty string.
 */
function loginFormAction(html) {
  const match = LOGIN_FORM.exec(html);
  return match ? htmlAttribute(match[1]) : "";
}

/**
 * Args:
 *   request: an APIRequestContext; a Keycloak session in its cookies is reused.
 *   login: `{ issuer, clientId, redirectUri, secret }`: the issuer URL of the realm, the client and one redirect URI it accepts; the secret of a public client is empty.
 *   user: `{ username, password }` of the user that signs in.
 *   scope: the requested scopes, separated by spaces.
 *
 * Returns:
 *   `{ response, verifier, state }`: Keycloak's last answer, whose redirect is not followed, and the PKCE verifier and state of the request.
 */
async function submitCodeLogin(request, login, user, scope) {
  const verifier = randomBytes(32).toString("base64url");
  const state = randomUUID();
  const query = new URLSearchParams({
    client_id: login.clientId,
    redirect_uri: login.redirectUri,
    response_type: "code",
    scope,
    state,
    nonce: randomUUID(),
    code_challenge: createHash("sha256").update(verifier).digest("base64url"),
    code_challenge_method: "S256",
  });
  let response = await apiFetchOnion(request, `${login.issuer}/protocol/openid-connect/auth?${query}`, {
    method: "GET",
    maxRedirects: 0,
    timeout: resolveTimeout(CALL_MS),
  });
  if (response.status() === 200) {
    const body = await response.text();
    expect(LOGIN_FORM.test(body), `the sign-in page of ${login.clientId} must show the login form`).toBe(true);
    response = await apiFetchOnion(request, loginFormAction(body), {
      method: "POST",
      form: { username: user.username, password: user.password, credentialId: "" },
      maxRedirects: 0,
      timeout: resolveTimeout(CALL_MS),
    });
  }
  return { response, verifier, state };
}

/**
 * Args:
 *   request: see submitCodeLogin.
 *   login: see submitCodeLogin.
 *   user: see submitCodeLogin.
 *   scope: see submitCodeLogin.
 *
 * Returns:
 *   `{ code, verifier }`: the authorization code and the PKCE verifier that redeems it.
 */
async function authorizeCode(request, login, user, scope) {
  const { response, verifier, state } = await submitCodeLogin(request, login, user, scope);
  expect(response.status(), `${user.username} signing in to ${login.clientId} must be redirected back`).toBe(302);
  const location = new URL(response.headers()["location"], login.issuer);
  expect(`${location.origin}${location.pathname}`, `the redirect of ${login.clientId} must reach its redirect URI`).toBe(
    login.redirectUri,
  );
  expect(location.searchParams.get("state"), `the redirect of ${login.clientId} must return its state`).toBe(state);
  const code = location.searchParams.get("code");
  expect(code, `the redirect of ${login.clientId} must carry a code`).toBeTruthy();
  return { code, verifier };
}

/**
 * Args:
 *   request: an APIRequestContext.
 *   login: see submitCodeLogin.
 *   grant: the code and verifier authorizeCode returned.
 *
 * Returns:
 *   Keycloak's token response.
 */
async function redeemCode(request, login, grant) {
  const form = {
    grant_type: "authorization_code",
    code: grant.code,
    redirect_uri: login.redirectUri,
    client_id: login.clientId,
    code_verifier: grant.verifier,
  };
  const response = await apiFetchOnion(request, `${login.issuer}/protocol/openid-connect/token`, {
    method: "POST",
    form: login.secret ? { ...form, client_secret: login.secret } : form,
    timeout: resolveTimeout(CALL_MS),
  });
  expect(response.status(), `the code of ${login.clientId} must exchange for tokens`).toBe(200);
  return response.json();
}

/**
 * Args:
 *   browser: the Playwright browser; the login gets a context and so a Keycloak session of its own.
 *   login: see submitCodeLogin.
 *   user: see submitCodeLogin.
 *   scope: see submitCodeLogin.
 *
 * Returns:
 *   Keycloak's token response.
 */
async function codeFlowTokens(browser, login, user, scope) {
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  try {
    return await redeemCode(context.request, login, await authorizeCode(context.request, login, user, scope));
  } finally {
    await context.close();
  }
}

/**
 * Args:
 *   browser: see codeFlowTokens.
 *   issuer: the issuer URL of the realm.
 *   user: see submitCodeLogin.
 *
 * Returns:
 *   A token response the Account REST API accepts, issued to the realm's own account console.
 */
function accountTokens(browser, issuer, user) {
  const login = { issuer, clientId: ACCOUNT_CLIENT, redirectUri: `${issuer}/account/`, secret: "" };
  return codeFlowTokens(browser, login, user, "openid");
}

module.exports = {
  ACCOUNT_CLIENT,
  accountTokens,
  authorizeCode,
  codeFlowTokens,
  htmlAttribute,
  loginFormAction,
  submitCodeLogin,
};
