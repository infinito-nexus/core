const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { gotoOnion, runAdminFlow } = require("./personas");
const { env, expectSessionEnds, newPadName, padText } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test("administrator: app -> pad -> universal logout", async ({ page }) => {
  test.setTimeout(resolveTimeout(300_000));
  await runAdminFlow(page, {
    adminInteraction: async (interactivePage) => {
      await gotoOnion(interactivePage, `${env.baseUrl}/p/${newPadName("persona")}`);
      await expect(padText(interactivePage)).toBeVisible({ timeout: resolveTimeout(60_000) });
    },
  });
  await expectSessionEnds(page);
});
