const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { gotoOnion } = require("./personas");

exports.register = function (shared) {
  test("administrator: app → universal logout", async ({ page }) => {
    await shared.runAdminFlow(page, {
      adminInteraction: async (interactivePage) => {
        const link = interactivePage
          .getByRole("link", { name: /^(site administration|users|courses|reports|server)$/i })
          .first();
        if (await link.isVisible().catch(() => false)) {
          await link.click({ timeout: resolveTimeout(30_000) }).catch(() => {});
          await interactivePage.waitForLoadState("domcontentloaded", { timeout: resolveTimeout(30_000) }).catch(() => {});
          await expect(interactivePage.locator("body")).toContainText(
            /site administration|users|courses|reports|server|appearance/i,
            { timeout: resolveTimeout(30_000) },
          );
        }
      },
    });

    if (!shared.env.ssoEnabled) return;

    await gotoOnion(page, `${shared.env.moodleBaseUrl}/auth/oidc/?source=loginpage`, {
      waitUntil: "domcontentloaded",
      timeout: resolveTimeout(60_000),
    });
    await expect(
      page,
      "after the Moodle logout, starting the Moodle OIDC login must stop at Keycloak's authorization endpoint; a redirect back into Moodle means auth_oidc single_logout did not end the Keycloak session and the administrator was silently logged in again",
    ).toHaveURL(/openid-connect\/auth/i, { timeout: resolveTimeout(60_000) });
    await expect(
      page.locator("input[name='password'], input#password").first(),
      "Keycloak must ask for the password again after the Moodle logout",
    ).toBeVisible({ timeout: resolveTimeout(30_000) });
    await expect(
      page.locator(shared.USER_MENU).first(),
      "no authenticated Moodle surface may render after the Moodle logout",
    ).toBeHidden({ timeout: resolveTimeout(5_000) });
  });
};
