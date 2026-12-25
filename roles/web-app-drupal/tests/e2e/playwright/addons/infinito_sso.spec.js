const { test, expect } = require("@playwright/test");
const { skipUnlessAddonEnabled } = require("../addon-gating");
const { skipUnlessServiceEnabled } = require("../service-gating");
const { gotoOnion } = require("../personas");
const { ACTION, PROVIDER_BUTTON, SIGNED_IN, base, withSession } = require("../drupal-session");

test.use({ ignoreHTTPSErrors: true });

test("addon infinito_sso: a broken-off sign-in says so by the name of Keycloak and opens no session", async ({ browser }) => {
  skipUnlessAddonEnabled("infinito_sso");
  skipUnlessServiceEnabled("sso");

  await withSession(browser, async (page) => {
    await gotoOnion(page, `${base}/user/login`);
    await page.locator(PROVIDER_BUTTON).click(ACTION);
    await expect(page.locator("input#username"), "the button must lead to Keycloak").toBeVisible(ACTION);

    const asked = new URL(page.url()).searchParams;
    const callback = new URL(asked.get("redirect_uri"));
    callback.search = new URLSearchParams({ error: "access_denied", state: asked.get("state") });
    await gotoOnion(page, callback.toString());

    await expect(page.getByText("Could not authenticate with Keycloak.")).toBeVisible(ACTION);
    await expect(page.locator(SIGNED_IN)).toHaveCount(0);
  });
});
