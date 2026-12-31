const { expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const {
  assertUnauthenticatedLanding,
  decodeDotenvQuotedValue,
  gotoOnion,
  inAppLogout,
  keycloakAdminAddUserToGroup,
  keycloakRemoveUserFromGroupViaRest,
  normalizeBaseUrl,
  parseStrictBoolean,
  performKeycloakLogin,
} = require("./personas");

const env = {
  appBaseUrl: normalizeBaseUrl(process.env.APP_BASE_URL),
  canonicalDomain: decodeDotenvQuotedValue(process.env.CANONICAL_DOMAIN),
  adminUsername: decodeDotenvQuotedValue(process.env.ADMIN_USERNAME),
  adminPassword: decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD),
  adminEmail: decodeDotenvQuotedValue(process.env.ADMIN_EMAIL),
  biberUsername: decodeDotenvQuotedValue(process.env.BIBER_USERNAME),
  biberPassword: decodeDotenvQuotedValue(process.env.BIBER_PASSWORD),
  localPassword: decodeDotenvQuotedValue(process.env.LOCAL_PASSWORD),
  groups: {
    administrator: decodeDotenvQuotedValue(process.env.RBAC_ADMINISTRATOR_GROUP_PATH),
    editor: decodeDotenvQuotedValue(process.env.RBAC_EDITOR_GROUP_PATH),
    viewer: decodeDotenvQuotedValue(process.env.RBAC_VIEWER_GROUP_PATH),
  },
};

const keycloak = {
  baseUrl: normalizeBaseUrl(process.env.KEYCLOAK_BASE_URL),
  realm: decodeDotenvQuotedValue(process.env.KEYCLOAK_REALM_NAME),
  username: decodeDotenvQuotedValue(process.env.SUPER_ADMIN_USERNAME),
  password: decodeDotenvQuotedValue(process.env.SUPER_ADMIN_PASSWORD),
  options: {
    adminRealm: decodeDotenvQuotedValue(process.env.KEYCLOAK_ADMIN_REALM),
    adminClientId: decodeDotenvQuotedValue(process.env.KEYCLOAK_ADMIN_CLI_CLIENT_ID),
  },
};

const FLOWS = "/editor/flows";
const RUNS = "/runs.json";
const EDITOR = "/editor/";
const USER_MENU = "#red-ui-header-button-user";
const PLATFORM_MENU = "#infinito-menu";

const lockIsOpen = () => parseStrictBoolean(process.env.LOCK_OPEN, "LOCK_OPEN");

/**
 * Args:
 *   page: a page that shows the app, so the request carries its session.
 *   method: HTTP method.
 *   path: path on the app's own host.
 *   body: JSON body, or undefined for none.
 *
 * Returns:
 *   `{ status, json }`; json is null when the answer is no JSON.
 */
async function callApi(page, method, path, body) {
  return page.evaluate(
    async (sent) => {
      const response = await fetch(sent.path, {
        method: sent.method,
        headers: { "Content-Type": "application/json", "Node-RED-API-Version": "v2" },
        body: JSON.stringify(sent.body),
      });
      return { status: response.status, json: await response.json().catch(() => null) };
    },
    { method, path, body },
  );
}

async function signIn(page, username, password) {
  await gotoOnion(page, `${env.appBaseUrl}/`, { waitUntil: "domcontentloaded" });
  await performKeycloakLogin(page, username, password, env.canonicalDomain);
  await expect(page.getByRole("heading", { name: "Syncs", exact: true })).toBeVisible({ timeout: resolveTimeout(30_000) });
  const { status, json } = await callApi(page, "GET", RUNS);
  expect(status, `${username} must be able to read the runs`).toBe(200);
  expect(json.person.toLowerCase(), "the session must belong to the person who signed in").toBe(username.toLowerCase());
}

/**
 * Args:
 *   page: a page that shows the start page of a signed-in person; with the lock open the menu of the editor holds the sign-out, else the menu of the platform.
 */
async function showSignOut(page) {
  if (lockIsOpen()) {
    await page.getByRole("link", { name: "Open the editor", exact: true }).click();
    await page.locator(USER_MENU).click({ timeout: resolveTimeout(60_000) });
  } else {
    await page.locator(PLATFORM_MENU).getByRole("button", { name: "Show the menu", exact: true }).click({ timeout: resolveTimeout(30_000) });
  }
}

async function signOut(page) {
  await showSignOut(page);
  await inAppLogout(page);
  await assertUnauthenticatedLanding(page, env.appBaseUrl);
}

/**
 * Args:
 *   request: the request context of the test.
 *   role: role of the app biber holds during the visit.
 *   visit: what happens meanwhile.
 */
async function withBiberAs(request, role, visit) {
  const path = env.groups[role];
  const added = await keycloakAdminAddUserToGroup(
    request,
    keycloak.baseUrl,
    keycloak.realm,
    path,
    env.biberUsername,
    keycloak.username,
    keycloak.password,
    keycloak.options,
  );
  try {
    await visit();
  } finally {
    if (added) {
      await keycloakRemoveUserFromGroupViaRest(
        request,
        keycloak.baseUrl,
        keycloak.realm,
        keycloak.username,
        keycloak.password,
        path,
        env.biberUsername,
        keycloak.options,
      ).catch((error) => console.warn(`removing biber from ${path} failed: ${error}`));
    }
  }
}

/**
 * Saves the flows exactly as they are, so a permitted save changes nothing.
 *
 * Args:
 *   page: a page with a session.
 *
 * Returns:
 *   The HTTP status of the save.
 */
async function saveUnchanged(page) {
  const { status, json } = await callApi(page, "GET", FLOWS);
  expect(status, "every role may read the flows").toBe(200);
  return (await callApi(page, "POST", FLOWS, json)).status;
}

module.exports = { env, EDITOR, FLOWS, RUNS, USER_MENU, callApi, lockIsOpen, saveUnchanged, showSignOut, signIn, signOut, withBiberAs };
