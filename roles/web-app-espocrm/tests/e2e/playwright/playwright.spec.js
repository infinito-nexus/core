const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");

const {
  expectHstsWhenTls,
  ownResponseHeaders,
  gotoOnion,
  normalizeBaseUrl,
  requireDotenvValue,
  runAdminFlow,
  runBiberFlow,
  runGuestFlow,
} = require("./personas");
const { forgetSessions } = require("./personas/consent");
test.use({ ignoreHTTPSErrors: true });

const appBaseUrl = normalizeBaseUrl(process.env.APP_BASE_URL || "");
const canonicalDomain = requireDotenvValue(process.env.CANONICAL_DOMAIN, "CANONICAL_DOMAIN");

test.beforeEach(async ({ page }) => {
  expect(appBaseUrl, "APP_BASE_URL must be set").toBeTruthy();
  expect(canonicalDomain, "CANONICAL_DOMAIN must be set").toBeTruthy();
  await forgetSessions(page.context());
});

require("./test-design").register();

test("EspoCRM front page is served under canonical domain with TLS", async ({ page }) => {
  const response = await gotoOnion(page, `${appBaseUrl}/`);
  expect(response, "Expected EspoCRM response").toBeTruthy();
  expect(response.status(), "Expected EspoCRM front page status < 400").toBeLessThan(400);
  expect(
    response.url().includes(canonicalDomain),
    `Expected canonical domain "${canonicalDomain}" to back the EspoCRM URL`
  ).toBe(true);
  expectHstsWhenTls(await ownResponseHeaders(response), appBaseUrl, "EspoCRM");
});

test("EspoCRM returns HTML content under canonical domain", async ({ request }) => {
  const response = await request.get(`${appBaseUrl}/`, { timeout: resolveTimeout(30_000) });
  expect(response.status(), "Expected EspoCRM front page status < 400").toBeLessThan(400);
  const contentType = response.headers()["content-type"] || "";
  expect(
    contentType.includes("text/html"),
    `Expected HTML content-type, got "${contentType}"`
  ).toBe(true);
});

// Persona scenarios.
// Bodies live in the shared helper roles/test-e2e-playwright/files/personas
// so every role's persona flow stays consistent.

test("guest: public-landing → auth chain → never authenticated", async ({ page }) => {
  await runGuestFlow(page);
});

test("biber: app → universal logout", async ({ page }) => {
  await runBiberFlow(page);
});

test("administrator: app → universal logout", async ({ page }) => {
  test.skip(
    process.env.LOGIN_METHOD_2FA_ENFORCED === "true",
    "LOGIN_METHOD_2FA_ENFORCED=true: this round proves the enforced enrollment in test-2fa-enrollment.js, so its other local sign-ins skip",
  );
  await runAdminFlow(page, {
    adminInteraction: async (interactivePage) => {
      await gotoOnion(interactivePage, `${appBaseUrl}/#Admin`);
      await expect(
        interactivePage.locator("#main .admin-tables-container table.table-admin-panel").first(),
        "the administration panel renders only for an EspoCRM administrator",
      ).toBeVisible({ timeout: resolveTimeout(30_000) });
      await expect(interactivePage).toHaveURL(/#Admin/, {
        timeout: resolveTimeout(30_000),
      });
    },
  });
});

require("./test-seaweedfs");
require("./test-rbac");
require("./test-ldap-login");
require("./test-login-methods");
require("./test-2fa-enrollment");
require("./test-erpnext-sync");
