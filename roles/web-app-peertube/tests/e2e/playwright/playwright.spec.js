const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");

const { decodeDotenvQuotedValue, normalizeBaseUrl, runGuestFlow, gotoOnion } = require("./personas");
const { forgetSessions } = require("./personas/consent");
const { gotoWithinRateLimit, openOutsideRateLimit } = require("./peertube/api");
const { AUTHENTICATED_MARKER, openKeycloakFromLogin, signInViaOidc } = require("./peertube/login");
const { skipUnlessServiceEnabled } = require("./service-gating");
require("./test-seaweedfs");
require("./test-design").register();
test.use({ ignoreHTTPSErrors: true });

async function peertubeLogout(page, peertubeBaseUrl) {
  await page
    .goto(`${peertubeBaseUrl}/logout`, { waitUntil: "commit" })
    .catch(() => {});
  await forgetSessions(page.context());
}

const oidcIssuerUrl = normalizeBaseUrl(process.env.OIDC_ISSUER_URL || "");
const peertubeBaseUrl = normalizeBaseUrl(process.env.PEERTUBE_BASE_URL || "");
const adminUsername = decodeDotenvQuotedValue(process.env.ADMIN_USERNAME);
const adminPassword = decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD);
const rootUsername = decodeDotenvQuotedValue(process.env.ADMIN_NATIVE_USERNAME);
const rootPassword = decodeDotenvQuotedValue(process.env.ADMIN_NATIVE_PASSWORD);
const biberUsername = decodeDotenvQuotedValue(process.env.BIBER_USERNAME);
const biberPassword = decodeDotenvQuotedValue(process.env.BIBER_PASSWORD);
const canonicalDomain = decodeDotenvQuotedValue(process.env.CANONICAL_DOMAIN);

test.beforeEach(async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1100 });

  expect(oidcIssuerUrl, "OIDC_ISSUER_URL must be set").toBeTruthy();
  expect(peertubeBaseUrl, "PEERTUBE_BASE_URL must be set").toBeTruthy();
  expect(adminUsername, "ADMIN_USERNAME must be set").toBeTruthy();
  expect(adminPassword, "ADMIN_PASSWORD must be set").toBeTruthy();
  expect(rootUsername, "ADMIN_NATIVE_USERNAME must be set").toBeTruthy();
  expect(rootPassword, "ADMIN_NATIVE_PASSWORD must be set").toBeTruthy();
  expect(biberUsername, "BIBER_USERNAME must be set").toBeTruthy();
  expect(biberPassword, "BIBER_PASSWORD must be set").toBeTruthy();
  expect(canonicalDomain, "CANONICAL_DOMAIN must be set").toBeTruthy();

  await forgetSessions(page.context());
});

test("peertube landing exposes canonical domain from applications lookup", async ({ page }) => {
  const response = await gotoOnion(page, `${peertubeBaseUrl}/`);
  expect(response, "Expected peertube landing response").toBeTruthy();
  expect(response.status(), "Expected peertube landing response to be successful").toBeLessThan(400);
  expect(
    response.url().includes(canonicalDomain),
    `Expected canonical domain "${canonicalDomain}" (from applications lookup) to back the peertube URL`
  ).toBe(true);
});

test("administrator: peertube OIDC login and logout", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  await signInViaOidc(page, adminUsername, adminPassword, "administrator");

  await peertubeLogout(page, peertubeBaseUrl);

  await gotoOnion(page, `${peertubeBaseUrl}/login`);
  await expect
    .poll(
      async () =>
        (await page
          .locator("input[name='username'], input#username, a, button")
          .filter({ hasText: /login|sign\s*in|anmelden/i })
          .first()
          .count()
          .catch(() => 0)) > 0 ||
        (await page.locator("input[type='password']").count().catch(() => 0)) > 0,
      {
        timeout: resolveTimeout(60_000),
        message: "Expected peertube to require a new sign-in after logout"
      }
    )
    .toBe(true);
});

test("administrator: root signs in to the break-glass form at /login?fallback=local with the administrator password", async ({ page }) => {
  await gotoWithinRateLimit(page, peertubeBaseUrl, "/login?fallback=local", openOutsideRateLimit);
  const username = page.locator("#username");
  const password = page.locator("#password");
  await expect(username).toBeEditable({ timeout: resolveTimeout(10_000) });
  await username.fill(rootUsername);
  await expect(password).toBeEditable({ timeout: resolveTimeout(10_000) });
  await password.fill(rootPassword);
  await page.locator('input[type="submit"].primary-button').click();
  await expect(
    page.locator(AUTHENTICATED_MARKER).first(),
    "root must sign in with the administrator password the role converges"
  ).toBeVisible({ timeout: resolveTimeout(10_000) });
});

test("biber: peertube OIDC login and logout", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  await signInViaOidc(page, biberUsername, biberPassword, "biber");

  await peertubeLogout(page, peertubeBaseUrl);

  await gotoOnion(page, `${peertubeBaseUrl}/login`);
  await expect
    .poll(
      async () =>
        (await page
          .locator("input[name='username'], input#username, a, button")
          .filter({ hasText: /login|sign\s*in|anmelden/i })
          .first()
          .count()
          .catch(() => 0)) > 0 ||
        (await page.locator("input[type='password']").count().catch(() => 0)) > 0,
      {
        timeout: resolveTimeout(60_000),
        message: "Expected peertube to require a new sign-in after logout"
      }
    )
    .toBe(true);
});


// Persona scenarios.
// Bodies live in the shared persona helpers under
// roles/test-e2e-playwright/files/personas/{guest,biber,admin}.js.

test("guest: public-landing → auth chain → never authenticated", async ({ page }) => {
  await runGuestFlow(page);
});

const peertubeShared = {
  env: {
    peertubeBaseUrl,
    adminUsername,
    adminPassword,
    biberUsername,
    biberPassword,
    biberFullName: decodeDotenvQuotedValue(process.env.BIBER_FULL_NAME),
    biberEmail: decodeDotenvQuotedValue(process.env.BIBER_EMAIL),
    rootUsername,
    rootPassword,
  },
  openKeycloakLogin: openKeycloakFromLogin,
  signIn: signInViaOidc,
  logout: (page) => peertubeLogout(page, peertubeBaseUrl),
};

require("./test-rbac").register(peertubeShared);
require("./test-profile").register(peertubeShared);
require("./test-login-methods").register(peertubeShared);
require("./test-replace-file").register({ ...peertubeShared.env, canonicalDomain });
require("./test-upload-accounts").register(peertubeShared);
require("./test-audio-tracks").register({
  peertubeBaseUrl,
  rootUsername,
  rootPassword,
  fork: process.env.PEERTUBE_FORK === "true",
});
