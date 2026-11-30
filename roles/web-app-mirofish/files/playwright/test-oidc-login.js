const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { decodeDotenvQuotedValue, gotoOnion, normalizeBaseUrl, performKeycloakLoginForm } = require("./personas");
const { withBiberInGroup } = require("./_rbac");

const baseUrl = normalizeBaseUrl(process.env.APP_BASE_URL || "");
const oidcIssuerUrl = normalizeBaseUrl(process.env.OIDC_ISSUER_URL || "");
const canonicalDomain = decodeDotenvQuotedValue(process.env.CANONICAL_DOMAIN || "");
const biberUsername = decodeDotenvQuotedValue(process.env.BIBER_USERNAME || "");
const biberPassword = decodeDotenvQuotedValue(process.env.BIBER_PASSWORD || "");
const userGroupPath = decodeDotenvQuotedValue(process.env.RBAC_USER_GROUP_PATH || "");

test.use({ ignoreHTTPSErrors: true });

test("guest: the canonical domain redirects an unauthenticated visitor to Keycloak", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  expect(baseUrl, "APP_BASE_URL must be set").toBeTruthy();
  expect(oidcIssuerUrl, "OIDC_ISSUER_URL must be set").toBeTruthy();
  await page.context().clearCookies();

  await gotoOnion(page, `${baseUrl}/`);
  await expect
    .poll(() => page.url(), {
      timeout: resolveTimeout(60_000),
      message: "an unauthenticated visitor must land on the Keycloak authorization endpoint",
    })
    .toContain(`${oidcIssuerUrl}/protocol/openid-connect/auth`);
});

test("mirofish-user: signs in, sees the home view and reads the simulation list through the gate", async ({ browser }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(300_000));
  expect(baseUrl, "APP_BASE_URL must be set").toBeTruthy();
  expect(canonicalDomain, "CANONICAL_DOMAIN must be set").toBeTruthy();
  expect(biberUsername, "BIBER_USERNAME must be set").toBeTruthy();
  expect(biberPassword, "BIBER_PASSWORD must be set").toBeTruthy();
  expect(userGroupPath, "RBAC_USER_GROUP_PATH must be set").toBeTruthy();

  await withBiberInGroup(browser, userGroupPath, async () => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    try {
      const page = await context.newPage();
      await gotoOnion(page, `${baseUrl}/`);
      await expect
        .poll(() => page.url(), { timeout: resolveTimeout(60_000), message: "expected the Keycloak login" })
        .toContain(`${oidcIssuerUrl}/protocol/openid-connect/auth`);
      await performKeycloakLoginForm(page, biberUsername, biberPassword);
      await expect
        .poll(() => page.url(), { timeout: resolveTimeout(90_000), message: "expected the way back to MiroFish" })
        .toContain(canonicalDomain);

      await expect(page.locator("#app"), "the MiroFish home view must mount").not.toBeEmpty({
        timeout: resolveTimeout(60_000),
      });

      const listing = await page.request.get(`${baseUrl}/api/simulation/list`, {
        timeout: resolveTimeout(30_000),
        maxRedirects: 0,
      });
      expect(listing.status(), "the simulation list must answer through the gate").toBe(200);
      const body = await listing.json();
      expect(body.success, "the backend must report a successful listing").toBe(true);
      expect(Array.isArray(body.data), "the listing must carry a data array").toBe(true);

      await gotoOnion(page, `${baseUrl}/oauth2/sign_out`, { waitUntil: "commit" }).catch(() => {});
    } finally {
      await context.close().catch(() => {});
    }
  });
});
