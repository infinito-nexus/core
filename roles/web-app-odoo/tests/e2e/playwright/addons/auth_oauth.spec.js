const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("../timeouts");
const { accountTokens, apiGetOnion, gotoOnion } = require("../personas");
const { skipUnlessAddonEnabled } = require("../addon-gating");
const { skipUnlessServiceEnabled } = require("../service-gating");
const shared = require("../_shared");

test.use({ ignoreHTTPSErrors: true });

test("addon auth_oauth: the login page offers the partner Keycloak provider", async ({ page }) => {
  skipUnlessAddonEnabled("auth_oauth");
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(120_000));

  const base = shared.baseUrl();
  expect(base, "ODOO_BASE_URL must be set").toBeTruthy();
  const issuerUrl = shared.env.oidcIssuerUrl.replace(/\/$/, "");
  expect(issuerUrl, "OIDC_ISSUER_URL must be set to address the partner Keycloak realm").toBeTruthy();

  const login = await page.request.get(`${base}/web/login`, {
    failOnStatusCode: false,
    timeout: resolveTimeout(60_000),
  });
  expect(login.status(), "Odoo must serve its login page").toBeLessThan(400);

  const body = await login.text();
  const redirectUri = encodeURIComponent(`${base}/auth_oauth/signin`);
  expect(
    body,
    `the login page must carry the ${base}/auth_oauth/signin redirect uri, which the provider link holds percent-encoded as redirect_uri=${redirectUri}; its absence means the auth_oauth module is not installed or no OAuth provider row is active, so Keycloak cannot be used to sign in`,
  ).toContain(`redirect_uri=${redirectUri}`);
  expect(
    body,
    `the provider entry must point at the partner Keycloak authorization endpoint ${issuerUrl}/protocol/openid-connect/auth, which proves the auth.oauth.provider row tasks/05_oidc.yml writes carries this deployment's issuer and client id rather than Odoo's shipped default provider`,
  ).toContain(`${issuerUrl}/protocol/openid-connect/auth`);

  const odooHost = new URL(base).hostname;
  expect(
    new URL(issuerUrl).hostname,
    `the authorization endpoint must live on the external Keycloak host, not on the Odoo host (${odooHost})`,
  ).not.toBe(odooHost);
});

test("addon auth_oauth: a Keycloak token issued to another application opens no Odoo session", async ({ page, browser }) => {
  skipUnlessAddonEnabled("auth_oauth");
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(180_000));

  const base = shared.baseUrl();
  const issuerUrl = shared.env.oidcIssuerUrl.replace(/\/$/, "");
  await page.context().clearCookies();
  await gotoOnion(page, `${base}/web/login`, { waitUntil: "domcontentloaded", timeout: resolveTimeout(60_000) });
  const link = await page
    .locator(`a[href^="${issuerUrl}/"][href*="auth_oauth%2Fsignin"]`)
    .first()
    .getAttribute("href", { timeout: resolveTimeout(60_000) });
  const signIn = new URL(link).searchParams;
  expect(signIn.get("response_type"), "Odoo must ask Keycloak for a code, never for a token").toBe("code");

  const foreign = await accountTokens(browser, issuerUrl, {
    username: shared.env.adminUsername,
    password: shared.env.adminPassword,
  });
  const callback = new URLSearchParams({ access_token: foreign.access_token, state: signIn.get("state") });
  const refused = await apiGetOnion(page.request, `${base}/auth_oauth/signin?${callback}`, {
    maxRedirects: 0,
    timeout: resolveTimeout(60_000),
  });
  expect(refused.headers()["location"], "Odoo must send a token it never asked for back to the login page").toContain(
    "/web/login?oauth_error=2",
  );

  const client = await apiGetOnion(page.request, `${base}/odoo`, { maxRedirects: 0, timeout: resolveTimeout(60_000) });
  expect(client.headers()["location"], "the refused token must leave the browser signed out").toContain("/web/login");
});
