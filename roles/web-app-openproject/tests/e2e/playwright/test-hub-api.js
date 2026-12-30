const crypto = require("node:crypto");
const { test, expect } = require("@playwright/test");

const { apiFetchOnion, apiGetOnion, decodeDotenvJsonList, gotoOnion } = require("./personas");
const { adminUsername, base, withAdminSession } = require("./_shared");
const { resolveTimeout } = require("./timeouts");

test.use({ ignoreHTTPSErrors: true });

const [hub] = decodeDotenvJsonList(process.env.OPENPROJECT_LOOPBACK_CLIENTS_JSON, "OPENPROJECT_LOOPBACK_CLIENTS_JSON");
const clientId = hub?.key;
const redirect = hub?.value.redirect_uris[0];
const avatarTypes = {
  image: process.env.OPENPROJECT_AVATARS_LOCAL === "true",
  gravatar: process.env.OPENPROJECT_AVATARS_GRAVATAR === "true",
};

test.beforeEach(() => {
  if (!hub) {
    throw new Error("OPENPROJECT_LOOPBACK_CLIENTS_JSON lists no loopback OAuth client");
  }
});

/**
 * Args:
 *   bytes: Buffer to encode.
 * Returns:
 *   the unpadded base64url form RFC 7636 uses for the verifier and the challenge.
 */
function base64url(bytes) {
  return bytes.toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/**
 * Args:
 *   redirectUri: redirect the authorize request names.
 *   challenge: S256 code challenge.
 *   state: opaque state echoed back on the redirect.
 */
function authorizeUrl(redirectUri, challenge, state) {
  const query = new URLSearchParams({
    response_type: "code",
    client_id: clientId,
    redirect_uri: redirectUri,
    scope: "api_v3",
    state,
    code_challenge: challenge,
    code_challenge_method: "S256",
  });
  return `${base}/oauth/authorize?${query}`;
}

/**
 * Args:
 *   request: Playwright APIRequestContext.
 *   form: fields of the token request.
 */
function tokenRequest(request, form) {
  return apiFetchOnion(request, `${base}/oauth/token`, { method: "POST", form, maxRedirects: 0 });
}

test("hub api: the loopback client is public, its id alone reaches the code check", async ({ request }) => {
  const form = { grant_type: "authorization_code", code: "not-a-code", redirect_uri: redirect, code_verifier: base64url(crypto.randomBytes(32)) };
  const known = await tokenRequest(request, { ...form, client_id: clientId });
  expect(known.status(), "a known public client without a secret is authenticated and only the code fails").toBe(400);
  expect((await known.json()).error).toBe("invalid_grant");
  const unknown = await tokenRequest(request, { ...form, client_id: `${clientId}-unknown` });
  expect(unknown.status(), "negative control: an unregistered client id is refused as a client").toBe(401);
  expect((await unknown.json()).error).toBe("invalid_client");
});

test("hub api: PKCE login on the registered loopback redirect yields an api_v3 bearer, other redirects are refused", async ({ page, playwright }) => {
  test.setTimeout(resolveTimeout(120_000)); // Exception: the admin login, the OIDC round-trip and the token exchange over the onion outrun the 30 s default
  const registered = new URL(redirect);
  const taken = new Set(hub.value.redirect_uris.map((uri) => Number(new URL(uri).port)));
  let unregisteredPort = Number(registered.port) + 1;
  while (taken.has(unregisteredPort)) {
    unregisteredPort += 1;
  }
  const refused = {
    portless: `${registered.protocol}//${registered.hostname}${registered.pathname}`,
    "another port": `${registered.protocol}//${registered.hostname}:${unregisteredPort}${registered.pathname}`,
    "subdomain of localhost": `${registered.protocol}//hub.${registered.hostname}:${registered.port}${registered.pathname}`,
    "ip loopback": `${registered.protocol}//127.0.0.1:${registered.port}${registered.pathname}`,
  };
  const verifier = base64url(crypto.randomBytes(32));
  const challenge = base64url(crypto.createHash("sha256").update(verifier).digest());
  const state = base64url(crypto.randomBytes(16));
  const anonymous = await playwright.request.newContext({ ignoreHTTPSErrors: true });
  try {
    await withAdminSession(page, async (session) => {
      for (const [name, uri] of Object.entries(refused)) {
        const answer = await apiGetOnion(session.request, authorizeUrl(uri, challenge, state), { maxRedirects: 0 });
        expect(answer.status(), `negative control: ${name} redirect is refused`).toBe(400);
        expect(answer.headers().location, `negative control: ${name} redirect is never followed`).toBeUndefined();
      }
      await gotoOnion(session, authorizeUrl(redirect, challenge, state));
      const callbackRequest = session.waitForRequest((request) => request.url().startsWith(registered.origin), { timeout: resolveTimeout(30_000) });
      await session.locator("#login-form .actions input[type='submit'].-primary").click({ timeout: resolveTimeout(30_000) });
      const callback = new URL((await callbackRequest).url());
      expect(callback.searchParams.get("code"), "the consent redirects to the registered loopback with a code").toBeTruthy();
      expect(callback.origin + callback.pathname).toBe(registered.origin + registered.pathname);
      expect(callback.searchParams.get("state")).toBe(state);
      const baseOrigin = new URL(base).origin;
      if (new URL(session.url()).origin === baseOrigin) {
        await session.waitForEvent("framenavigated", {
          predicate: (frame) => frame === session.mainFrame() && new URL(frame.url()).origin !== baseOrigin,
          timeout: resolveTimeout(30_000),
        });
      }
      await gotoOnion(session, `${base}/my/account`);
      for (const [type, enabled] of Object.entries(avatarTypes)) {
        await expect(
          session.locator(`input[type='radio'][data-avatars--settings-target='type'][value='${type}']`),
          `the ${type} avatar type follows its setting (${enabled})`,
        ).toHaveCount(enabled ? 1 : 0);
      }
      const exchanged = await tokenRequest(session.request, {
        grant_type: "authorization_code",
        code: callback.searchParams.get("code"),
        redirect_uri: redirect,
        client_id: clientId,
        code_verifier: verifier,
      });
      expect(exchanged.status(), "the code and its PKCE verifier buy a token").toBe(200);
      const tokens = await exchanged.json();
      try {
        expect(tokens.scope).toBe("api_v3");
        const unauthenticated = await apiGetOnion(anonymous, `${base}/api/v3/users/me`, { maxRedirects: 0 });
        expect(unauthenticated.status(), "negative control: without the bearer the API answers no account").not.toBe(200);
        const me = await apiGetOnion(anonymous, `${base}/api/v3/users/me`, { headers: { Authorization: `Bearer ${tokens.access_token}` }, maxRedirects: 0 });
        expect(me.status(), "the REST API serves a bearer of the loopback client").toBe(200);
        expect(String((await me.json()).login).toLowerCase()).toBe(adminUsername.toLowerCase());
      } finally {
        for (const token of [tokens.access_token, tokens.refresh_token]) {
          let timer;
          const deadline = new Promise((_, reject) => {
            timer = setTimeout(() => reject(new Error("timed out")), resolveTimeout(15_000));
          });
          try {
            await Promise.race([apiFetchOnion(session.request, `${base}/oauth/revoke`, { method: "POST", form: { token, client_id: clientId } }), deadline]);
          } catch (error) {
            console.warn(`hub api: revoking a token failed: ${error.message}`);
          } finally {
            clearTimeout(timer);
          }
        }
      }
    });
  } finally {
    await anonymous.dispose();
  }
});
