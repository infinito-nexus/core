const { expect, test } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");

const {
  apiFetchOnion,
  decodeDotenvQuotedValue,
  gotoOnion,
  keycloakAdminAddUserToGroup,
  keycloakRemoveUserFromGroupViaRest,
  normalizeBaseUrl,
  performKeycloakLoginForm,
  requireDotenvValue,
} = require("./personas");
const { forgetSessions } = require("./personas/consent");
const { skipUnlessServiceDisabled, skipUnlessServiceEnabled } = require("./service-gating");

const oidcIssuerUrl     = normalizeBaseUrl(requireDotenvValue(process.env.OIDC_ISSUER_URL, "OIDC_ISSUER_URL"));
const jellyfinBaseUrl   = normalizeBaseUrl(process.env.JELLYFIN_BASE_URL || "");
const adminUsername     = decodeDotenvQuotedValue(process.env.ADMIN_USERNAME);
const adminNativePassword = decodeDotenvQuotedValue(process.env.ADMIN_NATIVE_PASSWORD);
const biberUsername     = decodeDotenvQuotedValue(process.env.BIBER_USERNAME);
const biberPassword     = decodeDotenvQuotedValue(process.env.BIBER_PASSWORD);
const canonicalDomain   = decodeDotenvQuotedValue(process.env.CANONICAL_DOMAIN);
const adminGroupPath    = decodeDotenvQuotedValue(process.env.JELLYFIN_ADMIN_GROUP_PATH);
const keycloakBaseUrl   = normalizeBaseUrl(requireDotenvValue(process.env.KEYCLOAK_BASE_URL, "KEYCLOAK_BASE_URL"));
const keycloakRealm     = decodeDotenvQuotedValue(process.env.KEYCLOAK_REALM_NAME);
const keycloakAdminUsername = decodeDotenvQuotedValue(process.env.KEYCLOAK_ADMIN_USERNAME);
const keycloakAdminPassword = decodeDotenvQuotedValue(process.env.KEYCLOAK_ADMIN_PASSWORD);
const ldapAdminUsername = decodeDotenvQuotedValue(process.env.LDAP_ADMIN_USERNAME);
const ldapAdminPassword = decodeDotenvQuotedValue(process.env.LDAP_ADMIN_PASSWORD);
const loginMethodSso    = process.env.LOGIN_METHOD_SSO_ENABLED === "true";
const loginMethodLdap   = process.env.LOGIN_METHOD_LDAP_ENABLED === "true";
const loginMethodNative = process.env.LOGIN_METHOD_NATIVE_ENABLED === "true";
const loginFormShown    = loginMethodLdap || loginMethodNative;
const nativeAppsOpen    = process.env.JELLYFIN_NATIVE_APPS_OPEN === "true";
const nativeAppsGroupPath = decodeDotenvQuotedValue(process.env.JELLYFIN_NATIVE_APPS_GROUP_PATH);

const CLEANUP_DEADLINE_MS = 90_000;
const HEADER = ".skinHeader";

/**
 * Args:
 *   browser: Playwright browser the Keycloak administration session runs in.
 *   groupPath: Keycloak path of the group biber joins.
 *   action: async callback that runs while biber is a member.
 * Returns: true when biber was added for the action, false when already a member.
 */
async function withBiberInGroup(browser, groupPath, action) {
  expect(groupPath, "the Keycloak group path must be set").toBeTruthy();
  expect(keycloakBaseUrl, "KEYCLOAK_BASE_URL must be set").toBeTruthy();
  expect(keycloakRealm, "KEYCLOAK_REALM_NAME must be set").toBeTruthy();
  expect(keycloakAdminUsername, "KEYCLOAK_ADMIN_USERNAME must be set").toBeTruthy();
  expect(keycloakAdminPassword, "KEYCLOAK_ADMIN_PASSWORD must be set").toBeTruthy();
  const keycloak = await browser.newContext({ ignoreHTTPSErrors: true });
  let joined = false;
  try {
    joined = await keycloakAdminAddUserToGroup(
      keycloak.request,
      keycloakBaseUrl,
      keycloakRealm,
      groupPath,
      biberUsername,
      keycloakAdminUsername,
      keycloakAdminPassword,
    );
    await action();
  } finally {
    if (joined) {
      await expect(async () => {
        await keycloakRemoveUserFromGroupViaRest(
          keycloak.request,
          keycloakBaseUrl,
          keycloakRealm,
          keycloakAdminUsername,
          keycloakAdminPassword,
          groupPath,
          biberUsername,
        );
      })
        .toPass({ timeout: resolveTimeout(CLEANUP_DEADLINE_MS) })
        .catch((err) => console.warn(`Cleanup removal of biber from ${groupPath} failed: ${err}`));
    }
    await keycloak.close().catch(() => {});
  }
  return joined;
}

async function gotoLogin(page) {
  await gotoOnion(page, `${jellyfinBaseUrl}/web/`, { waitUntil: "domcontentloaded" });
}

function onLoginSurface(page) {
  return /\/web\/(?:index\.html)?#\/login(?:\.html)?(?:[?/]|$)/.test(page.url());
}

async function assertAuthenticated(page, label) {
  await expect(
    page
      .locator(HEADER)
      .getByRole("button", { name: /^(menu|search)$/i })
      .first(),
    `${label}: authenticated Jellyfin chrome must be visible`,
  ).toBeVisible({ timeout: resolveTimeout(60_000) });
}

async function fillManualLogin(page, username, password) {
  const userField = page.locator("#txtManualName, input[name='username'], input[type='text']").first();
  await userField.waitFor({ state: "visible", timeout: resolveTimeout(30_000) });
  await userField.fill(username);
  const passwordField = page.locator("#txtManualPassword, input[type='password']").first();
  await expect(passwordField).toBeEditable({ timeout: resolveTimeout(30_000) });
  await passwordField.fill(password);
  await page
    .locator("button[type='submit'], .btnSubmit")
    .first()
    .click({ timeout: resolveTimeout(30_000) })
    .catch(() => page.keyboard.press("Enter"));
}

async function signInViaLocal(page, username, password, label) {
  await gotoLogin(page);
  await fillManualLogin(page, username, password);
  await assertAuthenticated(page, label);
}

async function signInViaLdap(page, username, password, label) {
  await signInViaLocal(page, username, password, label);
}

/**
 * Returns: the client header of the running worker, with a device id no other worker sends.
 */
function breakGlassClient() {
  const deviceId = `infinito-break-glass-${test.info().parallelIndex}`;
  return `MediaBrowser Client="playwright", Device="break-glass", DeviceId="${deviceId}", Version="1.0.0"`;
}

/**
 * Args:
 *   page: Playwright page whose request context asks the Jellyfin API.
 *   username: name the way a native app sends it.
 *   password: password the way a native app sends it.
 */
async function authenticateByName(page, username, password) {
  return apiFetchOnion(page.request, `${jellyfinBaseUrl}/Users/AuthenticateByName`, {
    method: "POST",
    headers: { "X-Emby-Authorization": breakGlassClient() },
    data: { Username: username, Pw: password },
  });
}

/**
 * Args:
 *   page: Playwright page whose request context asks the Jellyfin API as the local administrator.
 * Returns: the directory plugin the server lists, undefined without one, and the headers of the administrator session.
 */
async function directoryPlugin(page) {
  const login = await authenticateByName(page, adminUsername, adminNativePassword);
  expect(login.status(), "the administrator must authenticate against the Jellyfin API").toBe(200);
  const headers = { "X-Emby-Token": (await login.json()).AccessToken };
  const plugins = await apiFetchOnion(page.request, `${jellyfinBaseUrl}/Plugins`, { method: "GET", headers });
  expect(plugins.status(), "GET /Plugins must answer for the administrator").toBe(200);
  return { plugin: (await plugins.json()).find(({ Name }) => /ldap/i.test(Name)), headers };
}

/**
 * Args:
 *   page: Playwright page the API session of the local account is handed to.
 *   username: local Jellyfin account, normally the break-glass administrator.
 *   password: its local password.
 *   label: assertion label.
 */
async function signInViaBreakGlass(page, username, password, label) {
  const response = await authenticateByName(page, username, password);
  expect(response.status(), `${label}: POST /Users/AuthenticateByName must sign the local account in`).toBe(200);
  const session = await response.json();
  await gotoLogin(page);
  await expect
    .poll(
      () => page.evaluate(() => (JSON.parse(window.localStorage.getItem("jellyfin_credentials") || "{}").Servers || []).length),
      {
        timeout: resolveTimeout(30_000),
        message: `${label}: the Jellyfin web client must register its server before it takes over an API session`,
      },
    )
    .toBeGreaterThan(0);
  await expect
    .poll(() => onLoginSurface(page), {
      timeout: resolveTimeout(30_000),
      message: `${label}: the Jellyfin web client must settle on its login surface before it takes over an API session`,
    })
    .toBe(true);
  await page.evaluate(
    ({ serverId, accessToken, userId }) => {
      const credentials = JSON.parse(window.localStorage.getItem("jellyfin_credentials"));
      for (const server of credentials.Servers) {
        server.Id = serverId;
        server.AccessToken = accessToken;
        server.UserId = userId;
      }
      window.localStorage.setItem("jellyfin_credentials", JSON.stringify(credentials));
    },
    { serverId: session.ServerId, accessToken: session.AccessToken, userId: session.User.Id },
  );
  await gotoOnion(page, `${jellyfinBaseUrl}/web/index.html`, { waitUntil: "domcontentloaded" });
  await assertAuthenticated(page, label);
}

/**
 * Args:
 *   page: Playwright page that signs the local administrator in.
 *   label: assertion label.
 */
async function signInAsLocalAdministrator(page, label) {
  const signIn = loginFormShown ? signInViaLocal : signInViaBreakGlass;
  await signIn(page, adminUsername, adminNativePassword, label);
}

async function signInViaOidc(page, username, password, label) {
  await gotoLogin(page);
  const oidcButton = page
    .locator("a, button")
    .filter({ hasText: /sign\s*in\s*with|keycloak|single\s*sign|sso|openid/i })
    .first();
  await expect(
    oidcButton,
    `${label}: the SSO provider button must render on the Jellyfin login page`,
  ).toBeVisible({ timeout: resolveTimeout(30_000) });
  await oidcButton.click({ timeout: resolveTimeout(30_000) });

  await expect
    .poll(() => page.url(), {
      timeout: resolveTimeout(60_000),
      message: `${label}: expected redirect to Keycloak (${oidcIssuerUrl}/protocol/openid-connect/auth)`,
    })
    .toContain(`${oidcIssuerUrl}/protocol/openid-connect/auth`);

  await performKeycloakLoginForm(page, username, password);
  await assertAuthenticated(page, label);
}

async function sessionToken(page, label) {
  const credentials = await page.evaluate(() => window.localStorage.getItem("jellyfin_credentials"));
  expect(credentials, `${label}: the Jellyfin web client must store its credentials after sign-in`).toBeTruthy();
  const token = JSON.parse(credentials).Servers.map((server) => server.AccessToken).find(Boolean);
  expect(token, `${label}: the stored Jellyfin credentials must carry an access token`).toBeTruthy();
  return token;
}

async function sessionUser(page, label) {
  const token = await sessionToken(page, label);
  const response = await apiFetchOnion(page.request, `${jellyfinBaseUrl}/Users/Me`, {
    method: "GET",
    headers: { "X-Emby-Token": token },
  });
  expect(response.status(), `${label}: GET /Users/Me must answer for the signed-in user`).toBe(200);
  return response.json();
}

async function sessionIsAdministrator(page, label) {
  const user = await sessionUser(page, label);
  return user.Policy.IsAdministrator === true;
}

async function logout(page, label = "session") {
  try {
    const menu = page
      .locator(HEADER)
      .getByRole("button", { name: "Menu" })
      .or(page.locator(".headerUserButton, .mainDrawerButton"))
      .first();
    if (await menu.count()) {
      await menu.click({ timeout: resolveTimeout(5_000) }).catch(() => {});
    }
    const signOut = page
      .getByRole("link", { name: /sign\s*out|log\s*out|logout|abmelden/i })
      .or(page.locator("a, button, .listItem").filter({ hasText: /sign\s*out|log\s*out|logout|abmelden/i }))
      .first();
    if (await signOut.count()) {
      await signOut.click({ timeout: resolveTimeout(5_000) }).catch(() => {});
      await page.waitForLoadState("domcontentloaded", { timeout: resolveTimeout(8_000) }).catch(() => {});
    }
  } catch {
    /* best-effort */
  }

  await forgetSessions(page.context());
  await gotoLogin(page).catch(() => {});
  await page
    .evaluate(() => {
      try {
        window.localStorage.clear();
        window.sessionStorage.clear();
      } catch {
        /* noop */
      }
    })
    .catch(() => {});
  await gotoLogin(page);
  await expect
    .poll(() => onLoginSurface(page), {
      timeout: resolveTimeout(30_000),
      message: `${label}: expected logged-out landing on the Jellyfin login surface`,
    })
    .toBe(true);
}

async function beforeEach({ page }) {
  await page.setViewportSize({ width: 1440, height: 1100 });
  expect(jellyfinBaseUrl, "JELLYFIN_BASE_URL must be set").toBeTruthy();
  expect(canonicalDomain, "CANONICAL_DOMAIN must be set").toBeTruthy();
  await forgetSessions(page.context());
}

module.exports = {
  env: {
    oidcIssuerUrl,
    jellyfinBaseUrl,
    adminUsername,
    adminNativePassword,
    biberUsername,
    biberPassword,
    canonicalDomain,
    adminGroupPath,
    keycloakBaseUrl,
    keycloakRealm,
    keycloakAdminUsername,
    keycloakAdminPassword,
    ldapAdminUsername,
    ldapAdminPassword,
    loginMethodSso,
    loginMethodLdap,
    loginMethodNative,
    loginFormShown,
    nativeAppsOpen,
    nativeAppsGroupPath,
  },
  authenticateByName,
  directoryPlugin,
  gotoLogin,
  onLoginSurface,
  assertAuthenticated,
  signInViaLocal,
  signInViaLdap,
  signInViaOidc,
  signInViaBreakGlass,
  signInAsLocalAdministrator,
  sessionToken,
  sessionUser,
  sessionIsAdministrator,
  withBiberInGroup,
  logout,
  beforeEach,
  skipUnlessServiceDisabled,
  skipUnlessServiceEnabled,
};
