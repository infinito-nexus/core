const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");

const { decodeDotenvQuotedValue, normalizeBaseUrl, performKeycloakLoginForm, runGuestFlow, gotoOnion } = require("./personas");
const { forgetSessions } = require("./personas/consent");
const { openOutsideRateLimit } = require("./peertube-api");
const { skipUnlessServiceEnabled } = require("./service-gating");
require("./test-seaweedfs");
require("./test-design").register();
test.use({ ignoreHTTPSErrors: true });

const AUTHENTICATED_MARKER = "my-header .logged-in-container, my-header my-notification-dropdown";

async function peertubeLogout(page, peertubeBaseUrl) {
  await page
    .goto(`${peertubeBaseUrl}/logout`, { waitUntil: "commit" })
    .catch(() => {});
  await forgetSessions(page.context());
}

const oidcIssuerUrl = normalizeBaseUrl(process.env.OIDC_ISSUER_URL || "");
const oidcButtonText = decodeDotenvQuotedValue(process.env.OIDC_BUTTON_TEXT || "");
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

async function openKeycloakLogin(page, personaLabel) {
  const expectedOidcAuthUrl = `${oidcIssuerUrl}/protocol/openid-connect/auth`;

  const answer = await openOutsideRateLimit(page, `${peertubeBaseUrl}/login`);

  const oidcButtonPatterns = [
    oidcButtonText ? new RegExp(oidcButtonText.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "i") : null,
    /open\s*id\s*connect/i,
    /single\s+sign[-\s]*on/i,
    /continue\s+with\s+oidc/i,
    /sign\s*in\s+with\s+oidc/i
  ].filter(Boolean);

  await expect
    .poll(
      async () => {
        if (page.url().includes(expectedOidcAuthUrl)) return page.url();
        for (const pattern of oidcButtonPatterns) {
          const candidate = page.locator("a, button").filter({ hasText: pattern }).first();
          if ((await candidate.count().catch(() => 0)) > 0) {
            await candidate
              .waitFor({ state: "visible", timeout: resolveTimeout(30_000) })
              .catch(() => {});
            await candidate.click().catch(() => {});
            break;
          }
        }
        return page.url();
      },
      {
        timeout: resolveTimeout(60_000),
        message: `${personaLabel}: no OIDC sign-in button on ${peertubeBaseUrl}/login and no redirect to Keycloak; ${answer.url()} answered ${answer.status()}`
      }
    )
    .toContain(expectedOidcAuthUrl);
}

async function signInViaDashboardOidc(page, username, password, personaLabel) {
  await openKeycloakLogin(page, personaLabel);
  await performKeycloakLoginForm(page, username, password);

  await expect
    .poll(() => page.url(), {
      timeout: resolveTimeout(60_000),
      message: `${personaLabel}: expected redirect back to peertube at ${peertubeBaseUrl}`
    })
    .toContain(peertubeBaseUrl);

  const authenticatedMarker = page.locator(AUTHENTICATED_MARKER).first();

  await expect
    .poll(
      async () => {
        if (await authenticatedMarker.isVisible().catch(() => false)) return "marker";
        const url = page.url();
        if (url.includes("/login") || url.includes("/protocol/openid-connect/auth")) return "login";
        return "pending";
      },
      {
        timeout: resolveTimeout(60_000),
        message: `${personaLabel}: expected visible authenticated peertube UI marker after OIDC login`
      }
    )
    .toBe("marker");
}

test("administrator: peertube OIDC login and logout", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  await signInViaDashboardOidc(page, adminUsername, adminPassword, "administrator");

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
  await openOutsideRateLimit(page, `${peertubeBaseUrl}/login?fallback=local`);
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
  await signInViaDashboardOidc(page, biberUsername, biberPassword, "biber");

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
  openKeycloakLogin,
  signIn: signInViaDashboardOidc,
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
