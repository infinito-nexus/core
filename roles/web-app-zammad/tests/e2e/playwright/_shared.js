const { expect, request } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");

const {
  apiFetchOnion,
  apiGetOnion,
  decodeDotenvQuotedValue,
  gotoOnion,
  normalizeBaseUrl,
  performKeycloakLoginForm,
  runGuestFlow,
} = require("./personas");
const { forgetSessions } = require("./personas/consent");
const { isServiceEnabled, skipUnlessServiceDisabled, skipUnlessServiceEnabled } = require("./service-gating");

const oidcEnabled    = isServiceEnabled("sso");
const oidcIssuerUrl  = normalizeBaseUrl(process.env.OIDC_ISSUER_URL || "");
const zammadBaseUrl  = normalizeBaseUrl(process.env.ZAMMAD_BASE_URL || "");
const adminUsername    = decodeDotenvQuotedValue(process.env.ADMIN_USERNAME);
const adminEmail       = decodeDotenvQuotedValue(process.env.ADMIN_EMAIL);
const adminPassword    = decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD);
const adminApiUsername = decodeDotenvQuotedValue(process.env.ADMIN_API_USERNAME);
const adminApiPassword = decodeDotenvQuotedValue(process.env.ADMIN_API_PASSWORD);
const biberUsername  = decodeDotenvQuotedValue(process.env.BIBER_USERNAME);
const biberPassword  = decodeDotenvQuotedValue(process.env.BIBER_PASSWORD);
const canonicalDomain = decodeDotenvQuotedValue(process.env.CANONICAL_DOMAIN);
const loginMethods = {
  sso: process.env.LOGIN_METHOD_SSO_ENABLED === "true",
  ldap: process.env.LOGIN_METHOD_LDAP_ENABLED === "true",
  native: process.env.LOGIN_METHOD_NATIVE_ENABLED === "true",
  registration: process.env.LOGIN_METHOD_REGISTRATION_ENABLED === "true",
};
const passwordFormShown = loginMethods.native || loginMethods.ldap || !loginMethods.sso;

async function zammadLogout(page) {
  await gotoOnion(page, `${zammadBaseUrl}/#logout`, { waitUntil: "commit" }).catch(() => {});
  if (oidcIssuerUrl) {
    await gotoOnion(page, `${oidcIssuerUrl}/protocol/openid-connect/logout`, { waitUntil: "commit" }).catch(() => {});
  }
  await forgetSessions(page.context());
}

/**
 * Seed a ticket over the Basic-auth REST API.
 *
 * @param {string} subject ticket title and article subject.
 * @param {string} body article body.
 * @returns {Promise<object>} the ticket as Zammad returned it.
 */
async function seedTicketViaApi(subject, body) {
  const api = await request.newContext({
    ignoreHTTPSErrors: true,
    extraHTTPHeaders: {
      Authorization: `Basic ${Buffer.from(`${adminApiUsername}:${adminApiPassword}`).toString("base64")}`,
      "Content-Type": "application/json",
    },
  });

  const resp = await api.post(`${zammadBaseUrl}/api/v1/tickets`, {
    data: {
      title: subject,
      group: "Users",
      customer: adminApiUsername,
      article: {
        subject,
        body,
        type: "note",
        internal: false,
      },
    },
  });

  if (resp.status() >= 300) {
    throw new Error(`Seed POST /api/v1/tickets failed: ${resp.status()} ${await resp.text()}`);
  }
  const ticket = await resp.json();
  await api.dispose();
  return ticket;
}

async function signInAsApiBot(page) {
  // page.context().request shares the browser cookie jar; in-page fetch hits Keycloak cross-origin in OIDC variants.
  await forgetSessions(page.context());

  const apiRequest = page.context().request;

  const seed = await apiRequest.get(`${zammadBaseUrl}/api/v1/signshow`, {
    headers: { Accept: "application/json" },
    failOnStatusCode: true,
  });
  const csrfToken = seed.headers()["csrf-token"];
  if (!csrfToken) {
    throw new Error("could not lift the csrf token from signshow");
  }

  const signin = await apiRequest.post(`${zammadBaseUrl}/api/v1/signin`, {
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
      "X-CSRF-Token": csrfToken,
    },
    data: { username: adminApiUsername, password: adminApiPassword, fingerprint: "playwright" },
  });
  if (!signin.ok()) {
    throw new Error(`signin failed: ${signin.status()} ${await signin.text()}`);
  }

  await gotoOnion(page, `${zammadBaseUrl}/`, { waitUntil: "domcontentloaded" });
}

/**
 * Args:
 *   page: Playwright page whose cookie jar receives the Zammad session.
 *   username: login of a native Zammad account.
 *   password: its password.
 *
 * Returns:
 *   The response of `POST /api/v1/signin`.
 */
async function signInWithZammadPassword(page, username, password) {
  await forgetSessions(page.context());
  const request = page.context().request;
  const seed = await apiGetOnion(request, `${zammadBaseUrl}/api/v1/signshow`, { headers: { Accept: "application/json" } });
  const csrfToken = seed.headers()["csrf-token"];
  expect(csrfToken, "signshow must hand out a csrf token").toBeTruthy();
  return apiFetchOnion(request, `${zammadBaseUrl}/api/v1/signin`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json", "X-CSRF-Token": csrfToken },
    data: { username, password, fingerprint: "playwright-password" },
  });
}

async function signInViaZammadOidc(page, username, password, personaLabel) {
  const expectedOidcAuthUrl = `${oidcIssuerUrl}/protocol/openid-connect/auth`;

  await gotoOnion(page, `${zammadBaseUrl}/`);

  const oidcSignIn = page
    .locator("a, button")
    .filter({ hasText: /openid|sign\s*in\s+with|continue\s+with|single\s+sign[-\s]*on|infinito/i })
    .first();

  if ((await oidcSignIn.count().catch(() => 0)) > 0) {
    await oidcSignIn.click({ timeout: resolveTimeout(30_000) });
  } else {
    await gotoOnion(page, `${zammadBaseUrl}/auth/openid_connect`).catch(() => {});
  }

  await expect
    .poll(() => page.url(), {
      timeout: resolveTimeout(60_000),
      message: `${personaLabel}: expected redirect to Keycloak OIDC auth (${expectedOidcAuthUrl})`
    })
    .toContain(expectedOidcAuthUrl);

  await performKeycloakLoginForm(page, username, password);

  await expect
    .poll(() => page.url(), {
      timeout: resolveTimeout(60_000),
      message: `${personaLabel}: expected redirect back to Zammad at ${zammadBaseUrl}`
    })
    .toContain(canonicalDomain);
}

async function beforeEach({ page }) {
  await page.setViewportSize({ width: 1440, height: 1100 });

  expect(zammadBaseUrl,   "ZAMMAD_BASE_URL must be set").toBeTruthy();
  expect(canonicalDomain, "CANONICAL_DOMAIN must be set").toBeTruthy();
  await forgetSessions(page.context());
}

module.exports = {
  env: {
    oidcEnabled,
    oidcIssuerUrl,
    zammadBaseUrl,
    adminUsername,
    adminEmail,
    adminPassword,
    adminApiUsername,
    adminApiPassword,
    biberUsername,
    biberPassword,
    canonicalDomain,
    loginMethods,
    passwordFormShown,
  },
  seedTicketViaApi,
  signInViaZammadOidc,
  signInWithZammadPassword,
  signInAsApiBot,
  zammadLogout,
  beforeEach,
  skipUnlessServiceDisabled,
  skipUnlessServiceEnabled,
  runGuestFlow,
};
