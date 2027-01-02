const { expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { isServiceEnabled } = require("./service-gating");
const {
  confirmKeycloakLogoutIfPrompted,
  decodeDotenvQuotedValue,
  gotoOnion,
  normalizeBaseUrl,
  performKeycloakLoginForm,
} = require("./personas");
const { keycloakAdminAddUserToGroup, keycloakRemoveUserFromGroupViaRest } = require("./personas/utils/keycloak");

const env = {
  baseUrl: normalizeBaseUrl(process.env.CRYPTPAD_BASE_URL),
  sandboxUrl: normalizeBaseUrl(process.env.CRYPTPAD_SANDBOX_URL),
  legalLinks: JSON.parse(decodeDotenvQuotedValue(process.env.CRYPTPAD_LEGAL_LINKS_JSON)),
  oidcIssuerUrl: normalizeBaseUrl(process.env.OIDC_ISSUER_URL),
  administrator: {
    username: decodeDotenvQuotedValue(process.env.ADMIN_USERNAME),
    password: decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD),
  },
  biber: {
    username: decodeDotenvQuotedValue(process.env.BIBER_USERNAME),
    password: decodeDotenvQuotedValue(process.env.BIBER_PASSWORD),
  },
  userGroupPath: decodeDotenvQuotedValue(process.env.RBAC_USER_GROUP_PATH),
  keycloakBaseUrl: normalizeBaseUrl(process.env.KEYCLOAK_BASE_URL),
  realmName: decodeDotenvQuotedValue(process.env.KEYCLOAK_REALM_NAME),
  superAdminUsername: decodeDotenvQuotedValue(process.env.SUPER_ADMIN_USERNAME),
  superAdminPassword: decodeDotenvQuotedValue(process.env.SUPER_ADMIN_PASSWORD),
  keycloakAdmin: {
    adminRealm: decodeDotenvQuotedValue(process.env.KEYCLOAK_ADMIN_REALM),
    adminClientId: decodeDotenvQuotedValue(process.env.KEYCLOAK_ADMIN_CLI_CLIENT_ID),
  },
};

const BIBER_CRYPTPAD_PASSWORD = `${env.biber.username} keeps this one for CryptPad`;

function application(page) {
  return page.frameLocator("#sbox-iframe");
}

function isKeycloak(url) {
  return url.href.startsWith(`${env.oidcIssuerUrl}/protocol/openid-connect/`);
}

function isPasswordPage(url) {
  return url.pathname.startsWith("/ssoauth");
}

async function waitUntilCryptPadListens(page, selector, event) {
  await page.waitForFunction(
    ([target, type]) => {
      const element = document.querySelector(target);
      return Boolean(
        element && window.require?.defined?.("jquery") && window.require("jquery")._data(element, "events")?.[type]
      );
    },
    [selector, event],
    { timeout: resolveTimeout(60_000) }
  );
}

async function openGate(page, address, person) {
  await gotoOnion(page, address);
  await page.waitForURL(isKeycloak, { timeout: resolveTimeout(60_000) });
  await performKeycloakLoginForm(page, person.username, person.password);
}

async function visit(page, address, person) {
  await page.addLocatorHandler(application(page).getByRole("button", { name: "Not now" }), (button) =>
    button.click({ timeout: resolveTimeout(30_000) })
  );
  if (!isServiceEnabled("sso")) {
    await gotoOnion(page, address);
    return;
  }
  await openGate(page, address, person);
  await page.waitForURL((url) => url.pathname === new URL(address).pathname || isPasswordPage(url), {
    timeout: resolveTimeout(60_000),
  });
}

async function waitForDrive(page) {
  await page.waitForURL((url) => url.pathname === "/drive/", { timeout: resolveTimeout(60_000) });
  await expect(
    application(page).locator(".cp-toolbar-user-dropdown"),
    "the drive of the signed-in person opens"
  ).toBeVisible({ timeout: resolveTimeout(60_000) });
}

async function unlockBiberAccount(page) {
  await waitUntilCryptPadListens(page, "#cp-ssoauth-button", "click");
  const isNewAccount = (await page.locator("body.cp-register").count()) === 1;
  await page.locator("#password").fill(BIBER_CRYPTPAD_PASSWORD);
  if (isNewAccount) {
    await expect(
      page.getByText("administrators will not be able to recover"),
      "a new person reads about the lost password before the choice"
    ).toBeVisible();
    await page.locator("#passwordconfirm").fill(BIBER_CRYPTPAD_PASSWORD);
  }
  await page.locator("#cp-ssoauth-button").click({ timeout: resolveTimeout(30_000) });
  if (isNewAccount) {
    await page.locator(".alertify button.ok, .alertify button.primary").first().click({ timeout: resolveTimeout(30_000) });
  }
}

async function openBiberAccount(page) {
  await visit(page, `${env.baseUrl}/login/`, env.biber);
  await unlockBiberAccount(page);
  await waitForDrive(page);
}

async function createDocument(page, type) {
  await gotoOnion(page, `${env.baseUrl}/${type}/`);
  await application(page).getByRole("button", { name: "Create", exact: true }).click({ timeout: resolveTimeout(60_000) });
}

async function writeText(app, page, words) {
  await app.locator(".CodeMirror").first().click({ timeout: resolveTimeout(60_000) });
  await page.keyboard.type(words);
}

async function expectText(app, words) {
  await expect(app.locator(".CodeMirror-code"), "the browser shows the words that were written").toContainText(words, {
    timeout: resolveTimeout(60_000),
  });
}

async function openLocalAdministrator(page) {
  await visit(page, `${env.baseUrl}/login/#standard-login`, env.administrator);
  await waitUntilCryptPadListens(page, "#userForm", "submit");
  await page.locator("#name").fill(env.administrator.username);
  await page.locator("#password").fill(env.administrator.password);
  await page.locator("#userForm button.login").click({ timeout: resolveTimeout(30_000) });
  await waitForDrive(page);
}

async function destroyDocument(page) {
  const dialog = page.frameLocator("#sbox-secure-iframe");
  try {
    await application(page).locator(".cp-toolar-access-button").click({ timeout: resolveTimeout(30_000) });
    await dialog.getByRole("button", { name: "Destroy", exact: true }).click({ timeout: resolveTimeout(30_000) });
    await dialog.getByRole("button", { name: "Are you sure?" }).click({ timeout: resolveTimeout(3_000) });
    await expect(dialog.getByRole("button", { name: /^(Destroy|Are you sure\?)$/ }), "the dialog closes").toHaveCount(0, {
      timeout: resolveTimeout(30_000),
    });
  } catch (error) {
    console.warn(`the document of this spec stays on the server: ${error.message}`);
  }
}

async function endPlatformSession(page) {
  await page.waitForURL(isKeycloak, { timeout: resolveTimeout(60_000) });
  await confirmKeycloakLogoutIfPrompted(page);
  await gotoOnion(page, `${env.baseUrl}/drive/`);
  await page.waitForURL(isKeycloak, { timeout: resolveTimeout(60_000) });
  await expect(page.locator("#username"), "the platform asks for the sign-in again").toBeVisible({
    timeout: resolveTimeout(30_000),
  });
}

async function leavePlatform(page) {
  if (!isServiceEnabled("sso")) {
    return;
  }
  const platformSignOut = encodeURIComponent(`${env.oidcIssuerUrl}/protocol/openid-connect/logout`);
  await gotoOnion(page, `${env.baseUrl}/oauth2/sign_out?rd=${platformSignOut}`);
  await endPlatformSession(page);
}

async function signOut(page) {
  const app = application(page);
  await app.locator(".cp-toolbar-user-dropdown").click({ timeout: resolveTimeout(30_000) });
  await app.locator(".cp-toolbar-menu-logout").click({ timeout: resolveTimeout(30_000) });
  if (isServiceEnabled("sso")) {
    await endPlatformSession(page);
    return;
  }
  await page.waitForURL((url) => url.pathname === "/", { timeout: resolveTimeout(60_000) });
  await gotoOnion(page, `${env.baseUrl}/login/`);
  await waitUntilCryptPadListens(page, "#userForm", "submit");
  await expect(page.locator("#name"), "CryptPad asks for the sign-in again").toBeVisible();
}

async function withBiberAsUser(browser, scenario) {
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  let added = false;
  try {
    added = await keycloakAdminAddUserToGroup(
      context.request,
      env.keycloakBaseUrl,
      env.realmName,
      env.userGroupPath,
      env.biber.username,
      env.superAdminUsername,
      env.superAdminPassword,
      env.keycloakAdmin
    );
    await scenario();
  } finally {
    if (added) {
      await keycloakRemoveUserFromGroupViaRest(
        context.request,
        env.keycloakBaseUrl,
        env.realmName,
        env.superAdminUsername,
        env.superAdminPassword,
        env.userGroupPath,
        env.biber.username,
        env.keycloakAdmin
      );
    }
    await context.close();
  }
}

async function copyShareLink(page, type) {
  await application(page).getByRole("button", { name: "Share", exact: true }).click({ timeout: resolveTimeout(30_000) });
  const link = page.frameLocator("#sbox-secure-iframe").locator("#cp-share-link-preview").first();
  await expect(link, "the share menu shows the link to edit").toHaveValue(new RegExp(`#/2/${type}/edit/`), {
    timeout: resolveTimeout(30_000),
  });
  const address = await link.inputValue();
  await page.keyboard.press("Escape");
  return address;
}

module.exports = {
  application,
  copyShareLink,
  createDocument,
  destroyDocument,
  env,
  expectText,
  isPasswordPage,
  leavePlatform,
  openBiberAccount,
  openGate,
  openLocalAdministrator,
  signOut,
  unlockBiberAccount,
  visit,
  waitForDrive,
  withBiberAsUser,
  writeText,
};
