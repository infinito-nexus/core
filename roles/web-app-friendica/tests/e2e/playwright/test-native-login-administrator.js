const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { gotoOnion } = require("./personas");

exports.register = function (shared) {
  async function loginAndLogout(page, login) {
    await login(page, shared.env.adminUsername, shared.env.adminPassword);
    const ownLogout = page.locator(shared.OWN_LOGOUT);
    await expect(ownLogout, "a signed-in page must carry Friendica's own logout link").not.toHaveCount(0, { timeout: resolveTimeout(10_000) });
    await shared.friendicaLogout(page);
    await gotoOnion(page, `${shared.trimmedBaseUrl()}/network`, { waitUntil: "domcontentloaded" }).catch(() => {});
    await expect(ownLogout).toHaveCount(0, { timeout: resolveTimeout(10_000) });
  }

  test("administrator: friendica native login and logout", async ({ page }) => {
    shared.skipUnlessServiceEnabled("ldap");
    await loginAndLogout(page, shared.loginViaFriendica);
  });
};
