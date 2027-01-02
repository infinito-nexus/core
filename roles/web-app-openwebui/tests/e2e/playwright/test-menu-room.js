const { test, expect } = require("@playwright/test");
const { expectFieldAboveOpenBar } = require("./_bar");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

exports.register = function (shared) {
  test("administrator: the open platform bar leaves the message field of a chat in reach", async ({ page }) => {
    skipUnlessServiceEnabled("menu");
    skipUnlessServiceEnabled("sso");
    test.setTimeout(resolveTimeout(240_000)); // slowest step: the sign-in and the sign-out through Keycloak

    await shared.signInViaDashboardOidc(page, shared.env.adminUsername, shared.env.adminPassword, "administrator");
    await shared.dismissAllOpenModals(page);

    const field = page.locator("#chat-input");
    await expect(field, "a signed-in administrator must see the message field").toBeVisible({
      timeout: resolveTimeout(60_000),
    });
    await expectFieldAboveOpenBar(page, field);
    await shared.expectSignInRequiredAfterLogout(page);
  });
};
