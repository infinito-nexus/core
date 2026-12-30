const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { gotoOnion } = require("./personas");
const { forgetSessions } = require("./personas/consent");

exports.register = function (shared) {
  test("biber: the regular sign-in form authenticates against svc-db-openldap", async ({ page }) => {
    shared.skipUnlessServiceEnabled("ldap");
    shared.skipUnlessServiceDisabled("sso");
    expect(shared.env.biberUsername, "BIBER_USERNAME must be set").toBeTruthy();
    expect(shared.env.biberPassword, "BIBER_PASSWORD must be set").toBeTruthy();

    await forgetSessions(page.context());
    await gotoOnion(page, `${shared.env.zammadBaseUrl}/#login`, { waitUntil: "domcontentloaded" });

    const usernameInput = page.locator('input[name="username"]');
    const passwordInput = page.locator('input[name="password"]');
    await usernameInput.waitFor({ state: "visible", timeout: resolveTimeout(60_000) });

    await usernameInput.fill(shared.env.biberUsername);
    await passwordInput.fill(shared.env.biberPassword);
    await page.locator('button[type="submit"]').first().click({ timeout: resolveTimeout(30_000) });

    // Body text briefly carries login strings during the redirect; the form-input detachment is the stable signal.
    await expect(usernameInput).toBeHidden({ timeout: resolveTimeout(60_000) });
    await expect.poll(() => page.url(), { timeout: resolveTimeout(60_000) }).not.toMatch(/#login/);

    await shared.zammadLogout(page);
  });
};
