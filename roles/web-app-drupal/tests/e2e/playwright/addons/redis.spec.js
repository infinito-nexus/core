const { test, expect } = require("@playwright/test");
const { skipUnlessAddonEnabled } = require("../addon-gating");
const { gotoOnion } = require("../personas");
const { ACTION, administrator, base, signInLocally, withSession } = require("../drupal-session");

test.use({ ignoreHTTPSErrors: true });

test("addon redis: Drupal reports a live connection to its cache", async ({ browser }) => {
  skipUnlessAddonEnabled("redis");

  await withSession(browser, async (page) => {
    await signInLocally(page, administrator);
    await gotoOnion(page, `${base}/admin/reports/redis`);
    await expect(page.getByText("Connected, using the PhpRedis client.")).toBeVisible(ACTION);
  });
});
