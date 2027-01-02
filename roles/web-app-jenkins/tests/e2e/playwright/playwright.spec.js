const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceDisabled, skipUnlessServiceEnabled } = require("./service-gating");

const { decodeDotenvQuotedValue, normalizeBaseUrl, performKeycloakLoginForm, runAdminFlow, runBiberFlow, runGuestFlow, gotoOnion } = require("./personas");
const { forgetSessions } = require("./personas/consent");
test.use({ ignoreHTTPSErrors: true });

const baseUrl = normalizeBaseUrl(process.env.JENKINS_BASE_URL || "");
const oidcIssuerUrl = normalizeBaseUrl(process.env.OIDC_ISSUER_URL || "");
const canonicalDomain = decodeDotenvQuotedValue(process.env.CANONICAL_DOMAIN || "");
const adminUsername = decodeDotenvQuotedValue(process.env.ADMIN_USERNAME);
const adminPassword = decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD);

test.beforeEach(async ({ page }) => {
  expect(baseUrl, "JENKINS_BASE_URL must be set").toBeTruthy();
  expect(canonicalDomain, "CANONICAL_DOMAIN must be set").toBeTruthy();
  await forgetSessions(page.context());
});

test("baseline: Jenkins responds on the canonical domain", async ({ page }) => {
  const r = await gotoOnion(page, `${baseUrl}/login`);
  expect(r).toBeTruthy();
  expect(r.status()).toBeLessThan(500);
});

test("OIDC: oic-auth plugin redirects unauthenticated visitors through Keycloak (variant 0)", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  expect(adminUsername).toBeTruthy(); expect(adminPassword).toBeTruthy(); expect(oidcIssuerUrl).toBeTruthy();
  const expectedAuth = `${oidcIssuerUrl}/protocol/openid-connect/auth`;
  const expectedBase = baseUrl.replace(/\/$/, "");
  await gotoOnion(page, `${expectedBase}/`);
  await expect.poll(() => page.url(), { timeout: resolveTimeout(60_000) }).toContain(expectedAuth);
  await performKeycloakLoginForm(page, adminUsername, adminPassword);
  await expect.poll(() => page.url(), { timeout: resolveTimeout(90_000) }).toContain(expectedBase);
  const landing = await gotoOnion(page, `${expectedBase}/`);
  expect(
    landing.status(),
    "the oic realm must serve the dashboard once the callback returns; 4xx or 5xx means the session never authenticated",
  ).toBeLessThan(400);
  await expect(
    page.locator("#root-action-UserAction").first(),
    "Expected the header user menu, which Jenkins renders only while a user is current; a gateway error page and an anonymous session both lack it",
  ).toBeVisible({ timeout: resolveTimeout(60_000) });
});

test("administrator: Jenkins LDAP plugin authenticates against svc-db-openldap (variant 1)", async ({ page }) => {
  skipUnlessServiceEnabled("ldap");
  skipUnlessServiceDisabled("sso");
  const expectedBase = baseUrl.replace(/\/$/, "");
  await gotoOnion(page, `${expectedBase}/login`);
  const u = page.locator("input[name='j_username']").first();
  const p = page.locator("input[name='j_password']").first();
  await expect(u).toBeVisible({ timeout: resolveTimeout(60_000) });
  await u.fill(adminUsername);
  await p.fill(adminPassword);
  await page.locator("button[name='Submit'], input[type='submit']").first().click({ timeout: resolveTimeout(30_000) });
  const landing = await gotoOnion(page, `${expectedBase}/`);
  expect(
    landing.status(),
    "the LDAP realm must serve the dashboard; 403 means the bind never authenticated",
  ).toBeLessThan(400);
  await expect(page.locator(`a[href$='/user/${adminUsername}']`).first()).toBeVisible({ timeout: resolveTimeout(60_000) });
});

require("./test-login-methods");
require("./test-mcp-guest");
require("./test-partner-plugins");
require("./test-rbac-roles");
require("./test-design");
require("./test-legal-entry");

// Persona scenarios.
// Bodies live in the shared helper roles/test-e2e-playwright/files/personas.js
// so every role's persona flow stays consistent.

test("guest: public-landing → auth chain → never authenticated", async ({ page }) => {
  await runGuestFlow(page);
});

test("biber: app → universal logout", async ({ page }) => {
  await runBiberFlow(page);
});

test("administrator: app → universal logout", async ({ page }) => {
  await runAdminFlow(page);
});
