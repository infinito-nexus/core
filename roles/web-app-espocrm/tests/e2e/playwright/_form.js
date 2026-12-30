const { expect } = require("@playwright/test");

const { gotoOnion, normalizeBaseUrl, requireDotenvValue } = require("./personas");
const { forgetSessions } = require("./personas/consent");
const { awaitSession } = require("./_shared");
const { resolveTimeout } = require("./timeouts");

const appBaseUrl = normalizeBaseUrl(requireDotenvValue(process.env.APP_BASE_URL, "APP_BASE_URL"));

/**
 * Args:
 *   page: a page without an EspoCRM session.
 *   username: the directory account to submit at EspoCRM's own form.
 *   password: the directory password of that account.
 *   admission: why ldapUserLoginFilter admits the account, shown when no session appears.
 */
async function signInThroughForm(page, username, password, admission) {
  await forgetSessions(page.context());
  await gotoOnion(page, `${appBaseUrl}/`);

  const passwordField = page.locator("#field-password");
  await expect(
    passwordField,
    "with LDAP as authenticationMethod EspoCRM must render its own sign-in form",
  ).toBeEditable({ timeout: resolveTimeout(60_000) });
  await page.locator("#field-userName").fill(username);
  await passwordField.fill(password);
  await page.locator("#btn-login").click({ timeout: resolveTimeout(30_000) });

  await awaitSession(page, resolveTimeout(60_000), admission);
  await expect(page.locator("#navbar .navbar")).toBeVisible({ timeout: resolveTimeout(60_000) });
}

module.exports = { appBaseUrl, signInThroughForm };
