const { expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const {
  decodeDotenvQuotedValue,
  gotoOnion,
  normalizeBaseUrl,
  parseStrictBoolean,
  performKeycloakLoginForm,
  requireDotenvValue,
} = require("./personas");
const keycloakAdmin = require("./personas/utils/keycloak");

const env = {
  baseUrl: normalizeBaseUrl(requireDotenvValue(process.env.APP_BASE_URL, "APP_BASE_URL")),
  canonicalDomain: requireDotenvValue(process.env.CANONICAL_DOMAIN, "CANONICAL_DOMAIN"),
  issuerUrl: normalizeBaseUrl(requireDotenvValue(process.env.OIDC_ISSUER_URL, "OIDC_ISSUER_URL")),
  administratorGroup: requireDotenvValue(process.env.ETHERPAD_ADMINISTRATOR_GROUP, "ETHERPAD_ADMINISTRATOR_GROUP"),
  userGroup: requireDotenvValue(process.env.ETHERPAD_USER_GROUP, "ETHERPAD_USER_GROUP"),
  adminUsername: requireDotenvValue(process.env.ADMIN_USERNAME, "ADMIN_USERNAME"),
  adminPassword: requireDotenvValue(process.env.ADMIN_PASSWORD, "ADMIN_PASSWORD"),
  biberUsername: requireDotenvValue(process.env.BIBER_USERNAME, "BIBER_USERNAME"),
  biberPassword: requireDotenvValue(process.env.BIBER_PASSWORD, "BIBER_PASSWORD"),
  keycloakBaseUrl: normalizeBaseUrl(requireDotenvValue(process.env.KEYCLOAK_BASE_URL, "KEYCLOAK_BASE_URL")),
  realmName: requireDotenvValue(process.env.KEYCLOAK_REALM_NAME, "KEYCLOAK_REALM_NAME"),
  superAdminUsername: decodeDotenvQuotedValue(process.env.SUPER_ADMIN_USERNAME),
  superAdminPassword: decodeDotenvQuotedValue(process.env.SUPER_ADMIN_PASSWORD),
};

const keycloakOptions = {
  adminRealm: requireDotenvValue(process.env.KEYCLOAK_ADMIN_REALM, "KEYCLOAK_ADMIN_REALM"),
  adminClientId: requireDotenvValue(process.env.KEYCLOAK_ADMIN_CLI_CLIENT_ID, "KEYCLOAK_ADMIN_CLI_CLIENT_ID"),
};

function guestsEnabled() {
  return parseStrictBoolean(process.env.ETHERPAD_GUESTS_ENABLED, "ETHERPAD_GUESTS_ENABLED");
}

function newPadName(label) {
  return `${label}-${Date.now()}`;
}

async function expectKeycloak(page, path) {
  await gotoOnion(page, `${env.baseUrl}${path}`);
  await expect
    .poll(() => page.url(), {
      timeout: resolveTimeout(60_000),
      message: `Expected the gate to send an anonymous visitor of ${path} to Keycloak`,
    })
    .toContain(`${env.issuerUrl}/protocol/openid-connect/auth`);
}

async function expectSessionEnds(page) {
  await expect
    .poll(
      async () => {
        await gotoOnion(page, `${env.baseUrl}/`);
        return page.url();
      },
      {
        timeout: resolveTimeout(90_000),
        intervals: [5_000],
        message: "Expected the gate to ask for a sign-in again after the sign-out",
      },
    )
    .toContain(`${env.issuerUrl}/protocol/openid-connect/auth`);
}

async function signIn(page, username, password, path) {
  await expectKeycloak(page, "/");
  await performKeycloakLoginForm(page, username, password);
  await expect
    .poll(() => page.url(), {
      timeout: resolveTimeout(90_000),
      message: `Expected ${username} to land on the start page after the sign-in`,
    })
    .toBe(`${env.baseUrl}/`);
  await gotoOnion(page, `${env.baseUrl}${path}`);
}

function padText(page) {
  return page.frameLocator('iframe[name="ace_outer"]').frameLocator('iframe[name="ace_inner"]').locator("#innerdocbody");
}

async function writeLine(page, line) {
  await padText(page).click({ timeout: resolveTimeout(60_000) });
  await page.keyboard.press("Control+End");
  await page.keyboard.press("Enter");
  await page.keyboard.type(line);
}

async function expectLine(page, line, message) {
  await expect(padText(page).getByText(line, { exact: true }), message).toBeVisible({ timeout: resolveTimeout(60_000) });
}

async function expectAdministration(page) {
  await gotoOnion(page, `${env.baseUrl}/admin/`);
  await expect(
    page.getByText("ep_infinito_sso").first(),
    "The administration page MUST list the plugin, which only an administrator session receives",
  ).toBeVisible({ timeout: resolveTimeout(60_000) });
}

async function withBiberInGroup(browser, groupPath, fn) {
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  let added = false;
  try {
    added = await keycloakAdmin.keycloakAdminAddUserToGroup(
      context.request,
      env.keycloakBaseUrl,
      env.realmName,
      groupPath,
      env.biberUsername,
      env.superAdminUsername,
      env.superAdminPassword,
      keycloakOptions,
    );
    return await fn();
  } finally {
    if (added) {
      await keycloakAdmin
        .keycloakRemoveUserFromGroupViaRest(
          context.request,
          env.keycloakBaseUrl,
          env.realmName,
          env.superAdminUsername,
          env.superAdminPassword,
          groupPath,
          env.biberUsername,
          keycloakOptions,
        )
        .catch((error) => console.warn(`Cleanup removal of biber from ${groupPath} failed: ${error}`));
    }
    await context.close();
  }
}

module.exports = {
  env,
  expectAdministration,
  expectKeycloak,
  expectLine,
  expectSessionEnds,
  guestsEnabled,
  newPadName,
  padText,
  signIn,
  withBiberInGroup,
  writeLine,
};
