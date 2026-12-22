const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceDisabled, skipUnlessServiceEnabled } = require("./service-gating");

const { decodeDotenvQuotedValue, gotoOnion, normalizeBaseUrl, runBiberFlow, runGuestFlow } = require("./personas");
const { stsCredentials } = require("./_shared");
test.use({ ignoreHTTPSErrors: true });

async function minioConsoleFormLogin(page, baseUrl, username, password) {
  await gotoOnion(page, `${baseUrl}/login`, { waitUntil: "domcontentloaded" });

  const usernameField = page
    .locator("input[name='accessKey'], input[name='username'], input#accessKey, input#username")
    .first();
  const passwordField = page
    .locator("input[name='secretKey'], input[name='password'], input#secretKey, input#password")
    .first();
  const submitButton = page
    .locator("button[type='submit'], input[type='submit']")
    .first();

  await expect(usernameField, "expected MinIO Console login form").toBeVisible({ timeout: resolveTimeout(60_000) });
  await usernameField.fill(username);
  await passwordField.fill(password);
  await submitButton.click({ timeout: resolveTimeout(30_000) });
}

async function minioConsoleLogout(page, baseUrl) {
  await gotoOnion(page, `${baseUrl}/api/v1/logout`, { waitUntil: "commit" }).catch(() => {});
  await page.context().clearCookies();
}

const consoleBaseUrl = normalizeBaseUrl(process.env.MINIO_CONSOLE_URL || "");
const apiBaseUrl = normalizeBaseUrl(process.env.MINIO_API_URL || "");
const adminUsername = decodeDotenvQuotedValue(process.env.ADMIN_USERNAME);
const adminPassword = decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD);
const canonicalDomain = decodeDotenvQuotedValue(process.env.CANONICAL_DOMAIN);

test.beforeEach(async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1100 });

  expect(consoleBaseUrl, "MINIO_CONSOLE_URL must be set").toBeTruthy();
  expect(apiBaseUrl, "MINIO_API_URL must be set").toBeTruthy();
  expect(adminUsername, "ADMIN_USERNAME must be set").toBeTruthy();
  expect(adminPassword, "ADMIN_PASSWORD must be set").toBeTruthy();
  expect(canonicalDomain, "CANONICAL_DOMAIN must be set").toBeTruthy();

  await page.context().clearCookies();
});

test("minio console serves canonical domain over HTTPS", async ({ page }) => {
  const response = await gotoOnion(page, `${consoleBaseUrl}/`);
  expect(response, "Expected MinIO Console landing response").toBeTruthy();
  expect(response.status(), "Expected MinIO Console landing response to be successful").toBeLessThan(400);

  const documentUrl = response.url();
  expect(
    documentUrl.includes(canonicalDomain),
    `Expected canonical domain "${canonicalDomain}" (from applications lookup) to back the MinIO Console URL`
  ).toBe(true);

  await expect(
    page
      .locator("input[name='accessKey'], input[name='username'], input#accessKey, input#username")
      .first(),
    "Expected the MinIO Console login form, not a gateway error page",
  ).toBeVisible({ timeout: resolveTimeout(60_000) });
});

test("administrator: OIDC integrated login path via STS AssumeRoleWithWebIdentity", async ({ browser, request }) => {
  skipUnlessServiceEnabled("sso");
  const admin = { username: adminUsername, password: adminPassword };
  const sts = await stsCredentials(browser, request, admin, "openid profile email groups");
  expect(sts.status, "MinIO STS AssumeRoleWithWebIdentity MUST succeed").toBeLessThan(400);
  expect(sts.creds, `Expected STS XML to contain credentials, got: ${sts.body}`).not.toBeNull();
});

test("administrator: MinIO Console form login under LDAP variant", async ({ page }) => {
  skipUnlessServiceEnabled("ldap");
  skipUnlessServiceDisabled("sso");

  await minioConsoleFormLogin(page, consoleBaseUrl, adminUsername, adminPassword);

  await expect(page.locator("body")).toContainText(/object browser|buckets|access keys|monitoring/i, { timeout: resolveTimeout(60_000) });

  await minioConsoleLogout(page, consoleBaseUrl);

  await gotoOnion(page, `${consoleBaseUrl}/login`);
  await expect(
    page
      .locator("input[name='accessKey'], input[name='username'], input#accessKey, input#username")
      .first()
  ).toBeVisible({ timeout: resolveTimeout(60_000) });
});

test("login methods: with SSO on the root break-glass account signs in through the Console form", async ({ page }) => {
  skipUnlessServiceEnabled("sso");

  await minioConsoleFormLogin(page, consoleBaseUrl, adminUsername, adminPassword);

  await expect(page.locator("body")).toContainText(/object browser|buckets|access keys|monitoring/i, { timeout: resolveTimeout(60_000) });

  await minioConsoleLogout(page, consoleBaseUrl);
});

test("guest: public-landing → auth chain → never authenticated", async ({ page }) => {
  await runGuestFlow(page);
});

test("biber: app → universal logout", async ({ page }) => {
  await runBiberFlow(page);
});

require("./test-login-methods");
require("./test-rbac-roles");
