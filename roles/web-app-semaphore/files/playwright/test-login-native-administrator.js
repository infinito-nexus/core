const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { semaphoreFetch, semaphoreTokenAccount } = require("./personas/utils/workspace");

exports.register = function (shared) {
  test("administrator: native local login (break-glass) lands on authenticated surface", async ({ page }) => {
    // nocheck: playwright-sso-ldap-gate -- gates on the password login, which the native or the ldap method opens
    test.skip(!shared.env.passwordFormShown, "Semaphore's password login is off; the break-glass account signs in with a CLI-minted API token");
    test.setTimeout(resolveTimeout(60_000));
    expect(shared.env.breakglassUsername, "BREAKGLASS_USERNAME must be set").toBeTruthy();
    expect(shared.env.breakglassPassword, "BREAKGLASS_PASSWORD must be set").toBeTruthy();

    if (shared.env.loginMethodNative) {
      await shared.signInViaLocal(page, shared.env.breakglassUsername, shared.env.breakglassPassword, "administrator-native");
    } else {
      await shared.signInViaBreakglassApi(page, shared.env.breakglassUsername, shared.env.breakglassPassword, "administrator-native");
    }

    await expect(page.locator("body")).toContainText(/dashboard|project|task|new project/i, { timeout: resolveTimeout(60_000) });

    await shared.logout(page, "administrator-native");
  });

  test("administrator: the break-glass API token from the Semaphore CLI reaches the API while the password login is off", async ({ page }) => {
    // nocheck: playwright-sso-ldap-gate -- gates on the password login, which SEMAPHORE_PASSWORD_LOGIN_DISABLED closes on the SSO-only variants
    test.skip(shared.env.passwordFormShown, "Semaphore's password login is open; the break-glass account signs in with its password");
    test.setTimeout(resolveTimeout(60_000));
    expect(shared.env.breakglassUsername, "BREAKGLASS_USERNAME must be set").toBeTruthy();
    expect(shared.env.breakglassPassword, "BREAKGLASS_PASSWORD must be set").toBeTruthy();

    const refused = await semaphoreFetch(page.request, `${shared.env.semaphoreBaseUrl}/api/auth/login`, {
      method: "POST",
      data: { auth: shared.env.breakglassUsername, password: shared.env.breakglassPassword, method: "password" },
    });
    expect(refused.status(), "administrator-breakglass: Semaphore must refuse the break-glass password while the password login is off").toBe(401);

    const account = await semaphoreTokenAccount(page.request, shared.env.semaphoreBaseUrl, shared.env.breakglassToken);
    expect(account.username, "administrator-breakglass: the CLI-minted token must belong to the break-glass account").toBe(
      shared.env.breakglassUsername,
    );
    expect(account.admin, "administrator-breakglass: the break-glass account must carry the Semaphore admin flag").toBe(true);
  });
};
