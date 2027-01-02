const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");
const {
  decodeDotenvQuotedValue,
  gotoOnion,
  normalizeBaseUrl,
  performKeycloakLoginForm,
  requireDotenvValue,
} = require("./personas");
const { forgetSessions } = require("./personas/consent");

const baseUrl = normalizeBaseUrl(requireDotenvValue(process.env.BOOKWYRM_BASE_URL, "BOOKWYRM_BASE_URL"));
const oidcIssuerUrl = normalizeBaseUrl(process.env.OIDC_ISSUER_URL || "");
const adminUsername = decodeDotenvQuotedValue(process.env.ADMIN_USERNAME || "");
const adminPassword = decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD || "");

test.use({ ignoreHTTPSErrors: true });

test("OIDC: oauth2-proxy + trusted-header SSO sign the visitor into BookWyrm (variant 0)", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  expect(adminUsername).toBeTruthy();
  expect(adminPassword).toBeTruthy();
  expect(oidcIssuerUrl).toBeTruthy();
  await forgetSessions(page.context());

  const expectedAuth = `${oidcIssuerUrl}/protocol/openid-connect/auth`;
  const expectedBase = baseUrl.replace(/\/$/, "");
  await gotoOnion(page, `${expectedBase}/`);
  await expect.poll(() => page.url(), { timeout: resolveTimeout(60_000) }).toContain(expectedAuth);
  await performKeycloakLoginForm(page, adminUsername, adminPassword);
  await expect.poll(() => page.url(), { timeout: resolveTimeout(90_000) }).toContain(expectedBase);
  await expect(
    page.locator("main .tabs"),
    "Expected BookWyrm's signed-in feed home, not a gateway error page",
  ).toBeVisible({ timeout: resolveTimeout(60_000) });

  await gotoOnion(page, `${expectedBase}/preferences/profile`, { waitUntil: "domcontentloaded" });
  await expect(
    page.locator('form[name="edit-profile"]'),
    "trusted-header SSO must sign the visitor into a real BookWyrm session (auth-only edit form must render, not BookWyrm's login form)",
  ).toBeVisible({ timeout: resolveTimeout(30_000) });
});
