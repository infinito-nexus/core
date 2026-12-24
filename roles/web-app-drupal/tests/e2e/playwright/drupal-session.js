const { expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const {
  decodeDotenvQuotedValue,
  expectNoCspViolations,
  gotoOnion,
  installCspViolationObserver,
  keycloakAdminAddUserToGroup,
  keycloakRemoveUserFromGroupViaRest,
  normalizeBaseUrl,
  performKeycloakLoginForm,
  requireDotenvValue,
} = require("./personas");

const ACTION = { timeout: resolveTimeout(30_000) };
const ACCOUNT_FORM = "form.user-form";
const PROVIDER_BUTTON = "form.openid-connect-login-form input[type='submit']";
const LOCAL_FORM = "form.user-login-form";
const SIGNED_IN = "body.user-logged-in";
const TITLE = "input[name='title[0][value]']";
const SAVE = "input[data-drupal-selector='edit-submit']";

const base = normalizeBaseUrl(process.env.APP_BASE_URL).replace(/\/$/, "");
const keycloakBaseUrl = normalizeBaseUrl(process.env.KEYCLOAK_BASE_URL);
const realm = decodeDotenvQuotedValue(process.env.KEYCLOAK_REALM_NAME);
const superAdmin = {
  username: decodeDotenvQuotedValue(process.env.SUPER_ADMIN_USERNAME),
  password: decodeDotenvQuotedValue(process.env.SUPER_ADMIN_PASSWORD),
};
const administrator = {
  username: decodeDotenvQuotedValue(process.env.ADMIN_USERNAME),
  password: decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD),
};
const biber = {
  username: decodeDotenvQuotedValue(process.env.BIBER_USERNAME),
  password: decodeDotenvQuotedValue(process.env.BIBER_PASSWORD),
};
const groupPaths = JSON.parse(requireDotenvValue(process.env.DRUPAL_RBAC_GROUPS_JSON, "DRUPAL_RBAC_GROUPS_JSON"));

/**
 * Args:
 *   browser: Playwright browser.
 *   body: async function that gets the page of a fresh browser session; the session is closed afterwards.
 * Returns:
 *   the value body resolves to.
 */
async function withSession(browser, body) {
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  try {
    const page = await context.newPage();
    await installCspViolationObserver(page);
    return await body(page);
  } finally {
    await context.close();
  }
}

/**
 * Args:
 *   page: Playwright page without a Drupal session; ends signed in.
 *   person: username and password at the provider.
 */
async function signInViaKeycloak(page, person) {
  await gotoOnion(page, `${base}/user/login`);
  await page.locator(PROVIDER_BUTTON).click(ACTION);
  await performKeycloakLoginForm(page, person.username, person.password);
  await expect
    .poll(() => page.url(), { message: `the callback must land back on ${base}`, ...ACTION })
    .toContain(base);
  await expect(page.locator(SIGNED_IN), `Drupal must open a session for ${person.username}`).toBeAttached(ACTION);
}

/**
 * Args:
 *   page: Playwright page without a Drupal session; ends on the answer of Drupal.
 *   person: username and password typed into the form of Drupal.
 */
async function submitLocalForm(page, person) {
  await gotoOnion(page, `${base}/user/login?showcore`);
  const form = page.locator(LOCAL_FORM);
  await form.locator("input[name='name']").fill(person.username, ACTION);
  await form.locator("input[name='pass']").fill(person.password, ACTION);
  await form.locator(SAVE).click(ACTION);
}

/**
 * Args:
 *   page: Playwright page without a Drupal session; ends signed in.
 *   person: username and password of a local Drupal account.
 */
async function signInLocally(page, person) {
  await submitLocalForm(page, person);
  await expect(page.locator(SIGNED_IN), `Drupal must accept ${person.username} at its own form`).toBeAttached(ACTION);
}

/**
 * Args:
 *   page: Playwright page of an administrator; ends on the account form of the person.
 *   username: account to open.
 */
async function openAccount(page, username) {
  await gotoOnion(page, `${base}/admin/people?user=${encodeURIComponent(username)}`);
  const row = page.locator("tr", { has: page.getByRole("link", { name: username, exact: true }) });
  const address = await row.getByRole("link", { name: "Edit" }).first().getAttribute("href", ACTION);
  await gotoOnion(page, new URL(address, base).toString());
  await expect(page.locator(ACCOUNT_FORM)).toBeVisible(ACTION);
}

/**
 * Args:
 *   request: Playwright request context that talks to the provider.
 *   role: editor or administrator.
 *   body: async function executed while biber is in the group of that role.
 */
async function withBiberInGroup(request, role, body) {
  const joined = await keycloakAdminAddUserToGroup(
    request,
    keycloakBaseUrl,
    realm,
    groupPaths[role],
    biber.username,
    superAdmin.username,
    superAdmin.password,
  );
  try {
    await body();
  } finally {
    if (joined) {
      await keycloakRemoveUserFromGroupViaRest(
        request,
        keycloakBaseUrl,
        realm,
        superAdmin.username,
        superAdmin.password,
        groupPaths[role],
        biber.username,
      );
    }
  }
}

/**
 * Args:
 *   page: Playwright page of a person who may write pages; ends on the published page.
 *   title: title of the page.
 *   text: body text typed into the editor.
 * Returns:
 *   string: address of the published page.
 */
async function publishPage(page, title, text) {
  await gotoOnion(page, `${base}/node/add/page`);
  await page.locator(TITLE).fill(title, ACTION);
  await page.locator(".ck-editor__editable").first().fill(text, ACTION);
  await expect(page.locator("input[name='path[0][alias]']"), "the author must be able to choose the address").toBeAttached(ACTION);
  await expectNoCspViolations(page, null, "page editor");
  await page.locator(SAVE).first().click(ACTION);
  await expect(page.getByRole("heading", { name: title }), "saving must end on the new page").toBeVisible(ACTION);
  return page.url();
}

/**
 * Args:
 *   page: Playwright page of a person who may write pages.
 *   address: address publishPage returned; only people who may edit the page read it afterwards.
 */
async function takeOffline(page, address) {
  await gotoOnion(page, `${address}/edit`);
  await page.getByRole("checkbox", { name: "Published" }).uncheck(ACTION);
  await page.locator(SAVE).first().click(ACTION);
  await expect(page.getByText("has been updated"), "Drupal must confirm the change").toBeVisible(ACTION);
}

/**
 * Args:
 *   page: Playwright page of the person who wrote the page.
 *   address: address publishPage returned.
 */
async function deletePage(page, address) {
  await gotoOnion(page, `${address}/delete`);
  await page.getByRole("button", { name: "Delete", exact: true }).click(ACTION);
  await expect(page.getByText("has been deleted"), "Drupal must confirm the deletion").toBeVisible(ACTION);
}

module.exports = {
  ACCOUNT_FORM,
  ACTION,
  LOCAL_FORM,
  PROVIDER_BUTTON,
  SAVE,
  SIGNED_IN,
  administrator,
  base,
  biber,
  deletePage,
  openAccount,
  publishPage,
  signInLocally,
  signInViaKeycloak,
  submitLocalForm,
  takeOffline,
  withBiberInGroup,
  withSession,
};
